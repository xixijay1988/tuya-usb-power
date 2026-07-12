import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import tuya_power as tp


class FakeKeyring:
    def __init__(self, available=True):
        self.available = available
        self.values = {}

    def set_password(self, service, account, password):
        if not self.available:
            raise RuntimeError("no backend")
        self.values[(service, account)] = password

    def get_password(self, service, account):
        if not self.available:
            raise RuntimeError("no backend")
        return self.values.get((service, account))

    def delete_password(self, service, account):
        if not self.available:
            raise RuntimeError("no backend")
        self.values.pop((service, account), None)


class FakeApi:
    def __init__(self, responses=None, states=None, post_results=None):
        self.responses = responses or {}
        self.states = list(states or [])
        self.post_results = list(post_results or [])
        self.posts = []

    def connect(self):
        return self.responses.get("connect", {"success": True, "result": {}})

    def get(self, path):
        if path.endswith("/status") and self.states:
            state = self.states.pop(0)
            return {
                "success": True,
                "result": [{"code": "switch_1", "value": state}],
            }
        return self.responses[path]

    def post(self, path, body):
        self.posts.append((path, body))
        if self.post_results:
            return self.post_results.pop(0)
        return {"success": True, "result": True}


class TuyaPowerTests(unittest.TestCase):
    def test_platform_paths_are_user_scoped(self):
        mac = tp.platform_paths("Darwin", Path("/Users/test"), {})
        win = tp.platform_paths(
            "Windows",
            Path("C:/Users/test"),
            {"APPDATA": "C:/Users/test/AppData/Roaming", "LOCALAPPDATA": "C:/Users/test/AppData/Local"},
        )
        self.assertEqual(
            mac.config,
            Path("/Users/test/Library/Application Support/Codex/tuya-usb-power/config.json"),
        )
        self.assertEqual(
            mac.venv,
            Path("/Users/test/Library/Caches/Codex/tuya-usb-power/venv"),
        )
        self.assertEqual(
            win.config,
            Path("C:/Users/test/AppData/Roaming/Codex/tuya-usb-power/config.json"),
        )
        self.assertEqual(
            win.venv,
            Path("C:/Users/test/AppData/Local/Codex/tuya-usb-power/venv"),
        )

    def test_redaction_removes_credentials_and_tokens_recursively(self):
        value = {
            "access_id": "abcdefghijklmnop",
            "client_id": "clientidvalue123",
            "device_id": "1234567890abcdef",
            "uid": "user-identifier-99",
            "access_token": "token",
            "client_secret": "super-secret",
            "Access-Secret": "also-secret",
            "localKey": "camel-local",
            "accessToken": "camel-token",
            "result": {"local_key": "key", "name": "switch"},
            "nested": [{"refresh_token": "refresh", "label": "ok"}],
        }
        redacted = tp.redact(value)
        self.assertEqual(redacted["access_id"], "************mnop")
        self.assertEqual(redacted["client_id"], "************e123")
        self.assertEqual(redacted["device_id"], "************cdef")
        self.assertEqual(redacted["uid"], "**************r-99")
        self.assertEqual(redacted["access_token"], "***REDACTED***")
        self.assertEqual(redacted["client_secret"], "***REDACTED***")
        self.assertEqual(redacted["Access-Secret"], "***REDACTED***")
        self.assertEqual(redacted["localKey"], "***REDACTED***")
        self.assertEqual(redacted["accessToken"], "***REDACTED***")
        self.assertEqual(redacted["result"]["local_key"], "***REDACTED***")
        self.assertEqual(redacted["result"]["name"], "switch")
        self.assertEqual(redacted["nested"][0]["refresh_token"], "***REDACTED***")
        self.assertEqual(redacted["nested"][0]["label"], "ok")

    def test_select_switch_code_prefers_known_single_switch(self):
        functions = [
            {"code": "switch_backlight", "type": "Boolean"},
            {"code": "switch_1", "type": "Boolean"},
        ]
        self.assertEqual(tp.select_switch_code(functions), "switch_1")

    def test_select_switch_code_prompts_when_multiple_power_switches_exist(self):
        functions = [
            {"code": "switch_1", "type": "Boolean"},
            {"code": "switch_2", "type": "Boolean"},
        ]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(tp.select_switch_code(functions, input_fn=lambda _: "2"), "switch_2")

    def test_json_flag_is_accepted_after_command(self):
        args = tp._parser().parse_args(["status", "--json"])
        self.assertTrue(args.json_output)

    def test_setup_does_not_persist_invalid_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.json"
            keyring = FakeKeyring()
            api = FakeApi(responses={"connect": {"success": False, "code": 1010, "msg": "token invalid"}})
            with self.assertRaises(tp.AuthenticationError):
                tp.configure(
                    region="cn",
                    access_id="access-id",
                    access_secret="secret",
                    device_id="device-id",
                    config_path=config_path,
                    keyring_backend=keyring,
                    api_factory=lambda *_: api,
                    confirm_fn=lambda _: True,
                )
            self.assertFalse(config_path.exists())
            self.assertEqual(keyring.values, {})

    def test_setup_verifies_device_before_saving(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.json"
            keyring = FakeKeyring()
            device_id = "device-id"
            api = FakeApi(
                responses={
                    f"/v1.0/iot-03/devices/{device_id}": {
                        "success": True,
                        "result": {"name": "USB board", "online": True, "category": "kg"},
                    },
                    f"/v1.0/iot-03/devices/{device_id}/functions": {
                        "success": True,
                        "result": {"functions": [{"code": "switch_1", "type": "Boolean"}]},
                    },
                }
            )
            config = tp.configure(
                region="cn",
                access_id="access-id",
                access_secret="secret",
                device_id=device_id,
                config_path=config_path,
                keyring_backend=keyring,
                api_factory=lambda *_: api,
                confirm_fn=lambda _: True,
            )
            self.assertEqual(config["switch_code"], "switch_1")
            self.assertEqual(json.loads(config_path.read_text())["device_name"], "USB board")
            self.assertEqual(keyring.values[(tp.KEYRING_SERVICE, "access-id")], "secret")

    def test_off_is_idempotent(self):
        api = FakeApi(states=[False])
        controller = tp.PowerController(api, tp.sample_config(), sleep_fn=lambda _: None)
        result = controller.set_power(False)
        self.assertFalse(result["changed"])
        self.assertEqual(api.posts, [])

    def test_cycle_turns_off_then_on_and_verifies_final_state(self):
        api = FakeApi(states=[True, False, True])
        controller = tp.PowerController(api, tp.sample_config(), sleep_fn=lambda _: None)
        result = controller.cycle(delay=2)
        self.assertTrue(result["after"])
        self.assertEqual([post[1]["commands"][0]["value"] for post in api.posts], [False, True])

    def test_cycle_retries_power_on(self):
        api = FakeApi(
            states=[True, False, True],
            post_results=[
                {"success": True, "result": True},
                {"success": False, "code": 500, "msg": "temporary"},
                {"success": False, "code": 500, "msg": "temporary"},
                {"success": False, "code": 500, "msg": "temporary"},
                {"success": True, "result": True},
            ],
        )
        controller = tp.PowerController(api, tp.sample_config(), sleep_fn=lambda _: None)
        result = controller.cycle(delay=2)
        self.assertTrue(result["after"])
        self.assertEqual(len(api.posts), 5)

    def test_cycle_reports_recovery_failure(self):
        api = FakeApi(
            states=[True, False],
            post_results=[
                {"success": True, "result": True},
                {"success": False, "code": 500, "msg": "failed"},
                {"success": False, "code": 500, "msg": "failed"},
                {"success": False, "code": 500, "msg": "failed"},
                {"success": False, "code": 500, "msg": "failed"},
            ],
        )
        controller = tp.PowerController(api, tp.sample_config(), sleep_fn=lambda _: None)
        with self.assertRaisesRegex(tp.ControlError, "run the on command"):
            controller.cycle(delay=2)

    def test_reset_deletes_config_and_secret(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.json"
            config_path.write_text(json.dumps(tp.sample_config()))
            keyring = FakeKeyring()
            keyring.set_password(tp.KEYRING_SERVICE, "access-id", "secret")
            tp.reset_configuration(config_path, keyring, confirm_fn=lambda _: True)
            self.assertFalse(config_path.exists())
            self.assertEqual(keyring.values, {})

    def test_keyring_failure_never_falls_back_to_plaintext(self):
        with self.assertRaises(tp.CredentialError):
            tp.store_secret(FakeKeyring(available=False), "access-id", "secret")


if __name__ == "__main__":
    unittest.main()
