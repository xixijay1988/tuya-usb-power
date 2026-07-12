# Security Policy

## Do not commit secrets

Never commit or paste any of the following:

- Tuya Access Secret / Client Secret
- Access tokens or refresh tokens
- Device `localKey`
- Full contents of local `config.json`
- Keychain / Credential Manager exports
- Screenshots or terminal logs that show unredacted credentials

This repository is the skill source only. User credentials are stored outside the repo:

| Platform | Configuration | Secret storage |
| --- | --- | --- |
| macOS | `~/Library/Application Support/Codex/tuya-usb-power/config.json` | Keychain service `codex.tuya-usb-power` |
| Windows | `%APPDATA%\Codex\tuya-usb-power\config.json` | Windows Credential Manager service `codex.tuya-usb-power` |

`config.json` may contain identifiers such as `access_id` and `device_id`. Those are not passwords, but they still identify your cloud project and device. Treat them as sensitive operational data.

## Design guarantees

- Access Secret is never accepted as a CLI argument.
- Access Secret is never written to `config.json`.
- If the system credential store is unavailable, the tool fails instead of falling back to plaintext storage.
- CLI JSON/text output redacts secrets and masks identifiers.
- Invalid setup credentials are not persisted.

## If a secret was exposed

1. Rotate the Tuya Access Secret / Client Secret in the Tuya developer console immediately.
2. Run `python scripts/tuya_power.py reset` to remove the local config and stored credential.
3. Run `python scripts/tuya_power.py setup` with the new secret.
4. Review any chat history, issue comments, CI logs, or screenshots where the secret may have appeared.

## Reporting a vulnerability

If you find a vulnerability in this skill, please open a private GitHub Security Advisory (or email the maintainer if one is listed on the repository) before filing a public issue. Include:

- A clear description of the issue
- Reproduction steps
- Impact assessment (for example: credential disclosure, unintended power control, path traversal)

Do not include real Access Secrets, tokens, or production device IDs in the report. Use placeholders.
