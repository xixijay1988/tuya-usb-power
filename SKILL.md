---
name: tuya-usb-power
description: Use when a user wants to configure, inspect, turn on, turn off, or power-cycle a USB-powered device through a Tuya Cloud Wi-Fi switch on macOS or Windows, including after firmware flashing.
---

# Tuya USB Power

Control one configured Tuya Cloud switch through `scripts/tuya_power.py`. Use the script instead of composing Tuya API requests manually.

## Safety Rules

- Never ask the user to paste an Access Secret, token, or local key into chat.
- If a secret has appeared in chat, require the user to rotate it before setup.
- Run `off` or `cycle` only when the current request explicitly asks to turn off, disconnect power, reboot, or power-cycle. Treat vague requests such as "test it" or "check whether it works" as `status` only.
- Do not guess a device ID, region, endpoint, or switch function.
- Do not fall back to plaintext credential storage when the system keyring is unavailable.

## First Use

Require Python 3.9+ and network access to Tuya Cloud. Run setup in an interactive terminal:

```bash
python scripts/tuya_power.py setup
```

Setup prompts for the data center, Access ID, hidden Access Secret, and Device ID. It verifies the online device and switch function before saving. The Secret is stored in macOS Keychain or Windows Credential Manager; `localKey` is not needed.

If setup cannot receive hidden terminal input, tell the user to run the same command in a local terminal. Do not accept the Secret through chat or a command-line argument.

## Operations

Run commands from this Skill directory. Prefer JSON output for reliable interpretation:

```bash
python scripts/tuya_power.py status --json
python scripts/tuya_power.py on --json
python scripts/tuya_power.py off --json
python scripts/tuya_power.py cycle --delay 2 --json
python scripts/tuya_power.py config --json
python scripts/tuya_power.py reset
```

Use a cycle delay from 1 to 30 seconds. Default to 2 seconds unless the user specifies another value or the board requires longer discharge time.

After `cycle`, report whether power returned to `true`. If recovery fails, immediately surface the failure and run `on` only when retrying recovery is still within the user's explicit power-cycle request.

## Exit Codes

- `0`: success
- `2`: missing or invalid configuration
- `3`: authentication or credential-store failure
- `4`: device offline
- `5`: command or state-verification failure

Do not expose raw API responses containing tokens. Report the script's already-redacted result and the actionable error.
