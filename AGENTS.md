# Agent guidance

Rules for any coding agent working in this repo.

## Open tasks

Concrete work an agent can pick up. Re-check the default branch, open pull requests, and these sources before starting, because another agent may already be on the item.

- Audio path. Today, call audio goes to the modem's own analog/PCM audio pins (handset or speaker). Next is the modem PCM/I2S feeding the ESP32-S3 I2S, then streaming to the phone (BLE has too little bandwidth for good audio, so use Wi-Fi with Opus or G.711 o... (from `README.md`)
- PPPoS. Move to ESP-IDF `esp_modem` with CMUX so data (PPP) and AT control share the UART. Then the ESP32 can route phone traffic over LTE (Wi-Fi AP + NAPT). (from `README.md`)
- SMS: PDU mode, UCS2/emoji, concatenated messages, a store on NVS/SD, and delivery reports. (Started: the hub has a PDU codec, `hub/victormodem_hub/sms_pdu.py`, with GSM 7-bit, UCS2, split and reassembly, tested offline. The hub can use it now: set `sms_mode... (from `README.md`)
- Reliability: modem watchdog and re-init, network registration events, low-power mode with RI wake, OTA updates. (from `README.md`)
- Companion Android app (Kotlin + Jetpack Compose, neon-ring theme): BLE/WS client, dialer, in-call screen, SMS threads, notifications via a foreground service, signal and data dashboard, and later audio streaming and Android `ConnectionService` integration. (from `README.md`)

## Fleet rules for coding agents

- Attribute every file, commit, pull request, issue, and release note to Victorious <Victorious93@users.noreply.github.com>. Do not put a personal name in any repository file or public artifact.
- Use the dark neon theme: background `#0B0F1A`, cyan `#00E5FF`, magenta `#FF2BD6`. Do not use white backgrounds. Keep user-facing text in English.
- Work on a branch and open a pull request. Squash-merge only when every CI check is green and the pull request is mergeable, not a draft, and has no conflicts. If the repository has no CI checks, a docs-only pull request may merge.
- Whenever a feature is added, new code is added, or a pull request is merged, update this repo's README to mirror the change, and record the change for the Fleet Guide handbook.
- Keep fleet apps standalone. Cross-app integration stays optional.
- Never commit secrets.

## Report-back format

- What changed
- Files touched
- Pull request link
- CI result actually observed
- Merged, or still open and why
- What was tested, and what was not tested
- Claims labeled [Certain], [Likely], or [Guessing]
