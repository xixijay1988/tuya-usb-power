#!/usr/bin/env python3

import argparse
import getpass
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
import venv
from dataclasses import dataclass
from pathlib import Path


KEYRING_SERVICE = "codex.tuya-usb-power"
CONFIG_VERSION = 1
DEFAULT_DELAY = 2
RUNTIME_MARKER = "TUYA_USB_POWER_RUNTIME"

EXIT_OK = 0
EXIT_NOT_CONFIGURED = 2
EXIT_AUTH = 3
EXIT_OFFLINE = 4
EXIT_CONTROL = 5

REGIONS = {
    "cn": ("China", "https://openapi.tuyacn.com"),
    "us": ("Western America", "https://openapi.tuyaus.com"),
    "us-e": ("Eastern America", "https://openapi-ueaz.tuyaus.com"),
    "eu": ("Central Europe", "https://openapi.tuyaeu.com"),
    "eu-w": ("Western Europe", "https://openapi-weaz.tuyaeu.com"),
    "in": ("India", "https://openapi.tuyain.com"),
    "sg": ("Singapore", "https://openapi-sg.iotbing.com"),
}


class TuyaPowerError(Exception):
    exit_code = EXIT_CONTROL


class NotConfiguredError(TuyaPowerError):
    exit_code = EXIT_NOT_CONFIGURED


class AuthenticationError(TuyaPowerError):
    exit_code = EXIT_AUTH


class DeviceOfflineError(TuyaPowerError):
    exit_code = EXIT_OFFLINE


class ControlError(TuyaPowerError):
    exit_code = EXIT_CONTROL


class CredentialError(TuyaPowerError):
    exit_code = EXIT_AUTH


class ConfigurationError(TuyaPowerError):
    exit_code = EXIT_NOT_CONFIGURED


@dataclass(frozen=True)
class PlatformPaths:
    config: Path
    venv: Path


def platform_paths(system=None, home=None, environ=None):
    system = system or platform.system()
    home = Path(home or Path.home())
    environ = dict(os.environ if environ is None else environ)

    if system == "Darwin":
        config_root = home / "Library" / "Application Support"
        cache_root = home / "Library" / "Caches"
    elif system == "Windows":
        config_root = Path(environ.get("APPDATA", home / "AppData" / "Roaming"))
        cache_root = Path(environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
    else:
        raise ConfigurationError("tuya-usb-power supports macOS and Windows only")

    relative = Path("Codex") / "tuya-usb-power"
    return PlatformPaths(
        config=config_root / relative / "config.json",
        venv=cache_root / relative / "venv",
    )


def _mask_identifier(value):
    text = str(value)
    if len(text) <= 4:
        return "****"
    return "*" * (len(text) - 4) + text[-4:]


SECRET_KEYS = {
    "access_secret",
    "client_secret",
    "secret",
    "access_token",
    "refresh_token",
    "local_key",
    "password",
    "token",
    "authorization",
}

IDENTIFIER_KEYS = {
    "access_id",
    "client_id",
    "device_id",
    "id",
    "uid",
    "owner_id",
}


def _normalize_key(key):
    text = str(key or "")
    # accessToken / localKey -> access_token / local_key
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", text)
    return text.lower().replace("-", "_")


def redact(value, key=None):
    normalized = _normalize_key(key)
    if normalized in SECRET_KEYS or normalized.endswith("_secret") or normalized.endswith("_token"):
        return "***REDACTED***"
    if normalized in IDENTIFIER_KEYS or normalized.endswith("_id"):
        return _mask_identifier(value)
    if isinstance(value, dict):
        return {item_key: redact(item_value, item_key) for item_key, item_value in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def _response_error(response):
    return f"code={response.get('code')} msg={response.get('msg')}"


def require_success(response, label="Tuya API request"):
    if response.get("success"):
        return response.get("result")
    code = str(response.get("code", ""))
    message = str(response.get("msg", ""))
    if code in {"1010", "1011", "1012", "1013", "1106"} or "token" in message.lower():
        raise AuthenticationError(f"{label} failed: {_response_error(response)}")
    if "offline" in message.lower():
        raise DeviceOfflineError(f"{label} failed: {_response_error(response)}")
    raise ControlError(f"{label} failed: {_response_error(response)}")


def select_switch_code(functions, input_fn=None):
    candidates = [
        item["code"]
        for item in functions
        if item.get("type") == "Boolean"
        and str(item.get("code", "")).startswith("switch")
        and item.get("code") != "switch_backlight"
    ]
    if not candidates:
        raise ConfigurationError("device exposes no Boolean power switch function")
    if len(candidates) == 1:
        return candidates[0]

    if input_fn is None:
        raise ConfigurationError(f"multiple switch functions found: {', '.join(candidates)}")
    print("Multiple power switch functions were found:")
    for index, code in enumerate(candidates, start=1):
        print(f"  {index}. {code}")
    while True:
        answer = input_fn("Select the primary power switch: ").strip()
        if answer.isdigit() and 1 <= int(answer) <= len(candidates):
            return candidates[int(answer) - 1]
        print("Enter a number from the list.")


def store_secret(keyring_backend, access_id, secret):
    try:
        keyring_backend.set_password(KEYRING_SERVICE, access_id, secret)
    except Exception as exc:
        raise CredentialError("system credential store is unavailable; no plaintext fallback was used") from exc


def load_secret(keyring_backend, access_id):
    try:
        secret = keyring_backend.get_password(KEYRING_SERVICE, access_id)
    except Exception as exc:
        raise CredentialError("system credential store is unavailable") from exc
    if not secret:
        raise NotConfiguredError("Access Secret is missing; run setup again")
    return secret


def save_config(config_path, config):
    config_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = config_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if os.name != "nt":
        temporary.chmod(0o600)
    temporary.replace(config_path)


def load_config(config_path):
    if not config_path.exists():
        raise NotConfiguredError("not configured; run setup")
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigurationError("configuration is unreadable; run setup again") from exc
    required = {"version", "region", "endpoint", "access_id", "device_id", "device_name", "switch_code"}
    if config.get("version") != CONFIG_VERSION or not required.issubset(config):
        raise ConfigurationError("configuration is invalid or unsupported; run setup again")
    return config


def sample_config():
    return {
        "version": CONFIG_VERSION,
        "region": "cn",
        "endpoint": REGIONS["cn"][1],
        "access_id": "access-id",
        "device_id": "device-id",
        "device_name": "USB power",
        "switch_code": "switch_1",
        "cycle_delay_seconds": DEFAULT_DELAY,
    }


def configure(
    *,
    region,
    access_id,
    access_secret,
    device_id,
    config_path,
    keyring_backend,
    api_factory,
    confirm_fn,
    input_fn=input,
):
    if region not in REGIONS:
        raise ConfigurationError(f"unknown region: {region}")
    endpoint = REGIONS[region][1]
    api = api_factory(endpoint, access_id, access_secret)
    require_success(api.connect(), "authentication")

    base = f"/v1.0/iot-03/devices/{device_id}"
    details = require_success(api.get(base), "device details")
    if not details.get("online"):
        raise DeviceOfflineError("device is offline; configuration was not saved")
    function_result = require_success(api.get(f"{base}/functions"), "device functions")
    switch_code = select_switch_code(function_result.get("functions", []), input_fn=input_fn)

    summary = (
        f"Save device '{details.get('name', device_id)}' "
        f"({details.get('category', 'unknown')}) using function '{switch_code}'?"
    )
    if not confirm_fn(summary):
        raise ConfigurationError("setup cancelled; configuration was not saved")

    config = {
        "version": CONFIG_VERSION,
        "region": region,
        "endpoint": endpoint,
        "access_id": access_id,
        "device_id": device_id,
        "device_name": details.get("name") or "Tuya USB power",
        "category": details.get("category"),
        "switch_code": switch_code,
        "cycle_delay_seconds": DEFAULT_DELAY,
    }
    store_secret(keyring_backend, access_id, access_secret)
    try:
        save_config(config_path, config)
    except Exception:
        try:
            keyring_backend.delete_password(KEYRING_SERVICE, access_id)
        except Exception:
            pass
        raise
    return config


def reset_configuration(config_path, keyring_backend, confirm_fn):
    config = load_config(config_path)
    if not confirm_fn("Delete the saved Tuya USB power configuration and credential?"):
        return False
    try:
        keyring_backend.delete_password(KEYRING_SERVICE, config["access_id"])
    except Exception as exc:
        raise CredentialError("could not delete the saved credential") from exc
    config_path.unlink(missing_ok=True)
    return True


class PowerController:
    def __init__(self, api, config, sleep_fn=time.sleep):
        self.api = api
        self.config = config
        self.sleep = sleep_fn
        self.base = f"/v1.0/iot-03/devices/{config['device_id']}"

    def get_switch_state(self):
        statuses = require_success(self.api.get(f"{self.base}/status"), "device status")
        for item in statuses:
            if item.get("code") == self.config["switch_code"]:
                value = item.get("value")
                if isinstance(value, bool):
                    return value
                raise ControlError("switch status is not Boolean")
        raise ControlError(f"switch status '{self.config['switch_code']}' was not returned")

    def status(self):
        return {
            "ok": True,
            "action": "status",
            "device": self.config["device_name"],
            "online": True,
            "power": self.get_switch_state(),
        }

    def _post_power(self, value):
        return self.api.post(
            f"{self.base}/commands",
            {"commands": [{"code": self.config["switch_code"], "value": value}]},
        )

    def _wait_for(self, expected, timeout=10):
        for attempt in range(timeout + 1):
            if self.get_switch_state() is expected:
                return
            if attempt < timeout:
                self.sleep(1)
        raise ControlError(f"device did not reach power={str(expected).lower()} within {timeout} seconds")

    def set_power(self, value):
        before = self.get_switch_state()
        if before is value:
            return {"ok": True, "action": "on" if value else "off", "changed": False, "power": value}
        require_success(self._post_power(value), "power command")
        self._wait_for(value)
        return {"ok": True, "action": "on" if value else "off", "changed": True, "power": value}

    def cycle(self, delay=DEFAULT_DELAY):
        if not 1 <= delay <= 30:
            raise ConfigurationError("cycle delay must be between 1 and 30 seconds")
        before = self.get_switch_state()
        if before:
            require_success(self._post_power(False), "power off")
            self._wait_for(False)
        self.sleep(delay)

        last_response = None
        for attempt, retry_delay in enumerate((0, 1, 2, 4)):
            if retry_delay:
                self.sleep(retry_delay)
            last_response = self._post_power(True)
            if last_response.get("success"):
                try:
                    self._wait_for(True)
                    return {
                        "ok": True,
                        "action": "cycle",
                        "before": before,
                        "after": True,
                        "delay_seconds": delay,
                        "power_on_attempts": attempt + 1,
                    }
                except ControlError:
                    pass
        detail = _response_error(last_response or {})
        raise ControlError(
            f"power-on recovery failed after 4 attempts ({detail}); run the on command immediately"
        )


class TuyaApiFactory:
    def __call__(self, endpoint, access_id, access_secret):
        from tuya_connector import TuyaOpenAPI

        return TuyaOpenAPI(endpoint, access_id, access_secret)


def _confirm(prompt):
    return input(f"{prompt} [y/N] ").strip().lower() in {"y", "yes"}


def _select_region():
    codes = list(REGIONS)
    print("Select the Tuya data center:")
    for index, code in enumerate(codes, start=1):
        print(f"  {index}. {REGIONS[code][0]} ({code})")
    while True:
        answer = input("Region number: ").strip()
        if answer.isdigit() and 1 <= int(answer) <= len(codes):
            return codes[int(answer) - 1]
        print("Enter a number from the list.")


def interactive_setup(paths, keyring_backend):
    if not sys.stdin.isatty():
        raise CredentialError("setup requires an interactive terminal for hidden secret input")
    region = _select_region()
    access_id = input("Access ID / Client ID: ").strip()
    access_secret = getpass.getpass("Access Secret / Client Secret: ")
    device_id = input("Device ID: ").strip()
    if not all((access_id, access_secret, device_id)):
        raise ConfigurationError("Access ID, Access Secret, and Device ID are required")
    return configure(
        region=region,
        access_id=access_id,
        access_secret=access_secret,
        device_id=device_id,
        config_path=paths.config,
        keyring_backend=keyring_backend,
        api_factory=TuyaApiFactory(),
        confirm_fn=_confirm,
    )


def _runtime_python(venv_path):
    if platform.system() == "Windows":
        return venv_path / "Scripts" / "python.exe"
    return venv_path / "bin" / "python"


def ensure_runtime(paths):
    if os.environ.get(RUNTIME_MARKER) == "1":
        return
    if sys.version_info < (3, 9):
        raise ConfigurationError("Python 3.9 or newer is required")

    requirements = Path(__file__).with_name("requirements.txt")
    digest = hashlib.sha256(requirements.read_bytes()).hexdigest()
    stamp = paths.venv / ".requirements.sha256"
    runtime_python = _runtime_python(paths.venv)
    if not runtime_python.exists():
        paths.venv.parent.mkdir(parents=True, exist_ok=True)
        venv.EnvBuilder(with_pip=True).create(paths.venv)
    if not stamp.exists() or stamp.read_text(encoding="utf-8").strip() != digest:
        subprocess.check_call(
            [str(runtime_python), "-m", "pip", "install", "--disable-pip-version-check", "-r", str(requirements)]
        )
        stamp.write_text(digest + "\n", encoding="utf-8")

    environment = dict(os.environ)
    environment[RUNTIME_MARKER] = "1"
    os.execve(str(runtime_python), [str(runtime_python), str(Path(__file__).resolve()), *sys.argv[1:]], environment)


def _parser():
    parser = argparse.ArgumentParser(description="Control one Tuya Cloud USB power switch")
    parser.add_argument("--json", action="store_true", dest="json_output")
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_command(name):
        command = subparsers.add_parser(name)
        command.add_argument(
            "--json",
            action="store_true",
            dest="json_output",
            default=argparse.SUPPRESS,
        )
        return command

    add_command("setup")
    add_command("status")
    add_command("on")
    add_command("off")
    cycle = add_command("cycle")
    cycle.add_argument("--delay", type=int, default=None)
    add_command("config")
    add_command("reset")
    return parser


def _connect(config, keyring_backend):
    secret = load_secret(keyring_backend, config["access_id"])
    api = TuyaApiFactory()(config["endpoint"], config["access_id"], secret)
    require_success(api.connect(), "authentication")
    details = require_success(api.get(f"/v1.0/iot-03/devices/{config['device_id']}"), "device details")
    if not details.get("online"):
        raise DeviceOfflineError("device is offline")
    return PowerController(api, config)


def _print_result(result, json_output=False):
    safe = redact(result)
    if json_output:
        print(json.dumps(safe, ensure_ascii=False))
    else:
        print(json.dumps(safe, ensure_ascii=False, indent=2))


def run_cli(argv=None):
    from keyring import get_keyring

    args = _parser().parse_args(argv)
    paths = platform_paths()
    keyring_backend = get_keyring()

    if args.command == "setup":
        result = interactive_setup(paths, keyring_backend)
        _print_result({"ok": True, "action": "setup", "config": result}, args.json_output)
        return EXIT_OK
    if args.command == "reset":
        deleted = reset_configuration(paths.config, keyring_backend, _confirm)
        _print_result({"ok": True, "action": "reset", "deleted": deleted}, args.json_output)
        return EXIT_OK

    config = load_config(paths.config)
    if args.command == "config":
        _print_result({"ok": True, "config": config}, args.json_output)
        return EXIT_OK
    controller = _connect(config, keyring_backend)
    if args.command == "status":
        result = controller.status()
    elif args.command == "on":
        result = controller.set_power(True)
    elif args.command == "off":
        result = controller.set_power(False)
    else:
        delay = args.delay if args.delay is not None else config.get("cycle_delay_seconds", DEFAULT_DELAY)
        result = controller.cycle(delay)
    _print_result(result, args.json_output)
    return EXIT_OK


def main():
    try:
        paths = platform_paths()
        ensure_runtime(paths)
        return run_cli()
    except TuyaPowerError as exc:
        print(json.dumps({"ok": False, "error": str(exc), "exit_code": exc.exit_code}), file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print(json.dumps({"ok": False, "error": "cancelled", "exit_code": EXIT_CONTROL}), file=sys.stderr)
        return EXIT_CONTROL


if __name__ == "__main__":
    raise SystemExit(main())
