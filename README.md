# tuya-usb-power

Codex skill for securely controlling **one** Tuya Cloud Wi-Fi switch used as a USB power cut-off (for example, after firmware flashing).

The skill wraps `scripts/tuya_power.py` so agents and humans do not need to hand-write Tuya OpenAPI calls.

## Features

- Interactive first-time setup with hidden secret input
- Access Secret stored in the OS credential store (macOS Keychain / Windows Credential Manager)
- Local config outside the skill directory
- Commands: `setup`, `status`, `on`, `off`, `cycle`, `config`, `reset`
- Redacted JSON/text output for logs and agent responses
- Built-in unit tests for setup, cycle recovery, and redaction

## Requirements

- macOS or Windows
- Python 3.9+
- Network access to Tuya Cloud
- A Tuya Cloud project with:
  - Access ID / Client ID
  - Access Secret / Client Secret
  - Device ID of the power switch

Linux is intentionally unsupported by the current path/keyring layout.

## Security model

| Data | Storage | In git? |
| --- | --- | --- |
| Access Secret | OS keyring only | No |
| Access ID / Device ID | Local `config.json` (`0600` on macOS/Unix) | No |
| Tokens | In-memory via `tuya-connector-python` | No |
| Skill source | This repository | Yes |

Important rules:

1. Never paste Access Secret, tokens, or `localKey` into chat, issues, or PRs.
2. Do not store secrets in environment variables for this skill.
3. If a secret appears in chat or logs, rotate it before continuing.
4. Treat vague requests like "test it" as `status` only; `off` / `cycle` require an explicit request.

See [SECURITY.md](SECURITY.md) for incident handling and reporting.

## Install

Clone or copy this skill into your Codex skills directory, for example:

```bash
# personal Codex skills location
git clone <your-repo-url> ~/.codex/skills/tuya-usb-power
```

Dependencies are installed automatically into a per-user virtualenv on first run.

Manual install (optional):

```bash
python3 -m pip install -r scripts/requirements.txt
```

## Setup

Run setup in a real interactive terminal (needed for hidden secret input):

```bash
cd ~/.codex/skills/tuya-usb-power
python3 scripts/tuya_power.py setup
```

Setup will prompt for:

1. Data center / region
2. Access ID
3. Access Secret (hidden)
4. Device ID

It authenticates, verifies the device is online, selects the Boolean power switch function, then saves config + secret.

### Where data is stored

**macOS**

- Config: `~/Library/Application Support/Codex/tuya-usb-power/config.json`
- Runtime venv: `~/Library/Caches/Codex/tuya-usb-power/venv`
- Secret: Keychain service `codex.tuya-usb-power`

**Windows**

- Config: `%APPDATA%\Codex\tuya-usb-power\config.json`
- Runtime venv: `%LOCALAPPDATA%\Codex\tuya-usb-power\venv`
- Secret: Credential Manager service `codex.tuya-usb-power`

## Usage

Prefer JSON output when calling from an agent:

```bash
python3 scripts/tuya_power.py status --json
python3 scripts/tuya_power.py on --json
python3 scripts/tuya_power.py off --json
python3 scripts/tuya_power.py cycle --delay 2 --json
python3 scripts/tuya_power.py config --json
python3 scripts/tuya_power.py reset
```

### Commands

| Command | Purpose |
| --- | --- |
| `setup` | Interactive configuration |
| `status` | Online check + current power state |
| `on` | Turn power on |
| `off` | Turn power off |
| `cycle` | Power-cycle (off → wait → on, with recovery retries) |
| `config` | Show redacted saved configuration |
| `reset` | Delete local config and stored secret |

`cycle --delay` accepts `1`–`30` seconds. Default is `2`.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Success |
| `2` | Missing or invalid configuration |
| `3` | Authentication or credential-store failure |
| `4` | Device offline |
| `5` | Command or state-verification failure |

## Agent guidance

This repo includes `SKILL.md` for Codex-compatible agents. Key policy:

- Use the script; do not invent raw Tuya API requests.
- Never ask the user to paste secrets into chat.
- Only run `off` / `cycle` when the user explicitly requests power-off, reboot, or power-cycle.
- Report redacted script output, not raw API payloads.

## Development

Run unit tests:

```bash
python3 scripts/test_tuya_power.py
```

Tests use fakes only. They do not call Tuya Cloud and do not read your local config or keyring.

## Open-source checklist

Before publishing or accepting contributions:

1. Confirm the repository contains only skill source files (no local `config.json`).
2. Search for accidental secrets:
   ```bash
   rg -n -i 'access_secret|client_secret|local_key|token|password' .
   ```
3. Keep real device IDs and Access IDs out of issues, PR descriptions, and screenshots.
4. Rotate any credential that may have leaked.

## GitHub repository setup

Suggested repository metadata when creating the public repo:

- **Name:** `tuya-usb-power`
- **Description:** Secure Codex skill to power-cycle USB devices through a Tuya Cloud Wi-Fi switch
- **Topics:** `codex`, `codex-skill`, `tuya`, `iot`, `usb`, `power-control`, `home-automation`, `python`, `security`
- **Visibility:** Public
- **Initialize with README / license:** No (this repo already includes them)

Push example:

```bash
cd ~/.codex/skills/tuya-usb-power
git remote add origin git@github.com:<you>/tuya-usb-power.git
git push -u origin main
```

## License

[MIT](LICENSE)
