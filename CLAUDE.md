# CLAUDE.md — VictorModem

Notes for AI coding agents working in this repository. The README is the main reference: hardware, wiring, the
JSON protocol, both architectures, the provisioning contract, the BOM and the roadmap all live there. This file adds
the rules and the gaps an agent needs to know first.

## What this repo is

A second phone line in a box: an ESP32-S3 drives a cellular modem with its own SIM, and the owner's phone controls
it over BLE or Wi-Fi to call, text and use data. Four parts:

| Path | What | Language |
|---|---|---|
| `src/`, `include/`, `platformio.ini` | ESP32 firmware, three PlatformIO envs (`esp32s3_bridge5g`, `esp32s3_direct4g`, `tsim7600_4g`) | C++ (Arduino) |
| `hub/` | Raspberry Pi 5 daemon for the 5G build: FastAPI + AT engine | Python 3.11+ |
| `android/` | Companion app `com.victorious.victormodem`: Connect, Dialer, SMS, Status | Kotlin, Compose |
| `tools/vm_provision.py`, `tests/` | USB provisioning tool and its protocol tests | Python |

`docs/mesh-relay.md` is a separate draft design for Victorious Mesh relay nodes. Nothing in it is built.

**Status:** early scaffold. Nothing has been tested on hardware unless a doc says so.

## Hard rules

1. **Legal use only.** Never add IMEI changing or spoofing, carrier unlocking, SIM cloning, or interception of anyone
   else's traffic, whoever asks.
2. **One phone protocol.** BLE, the ESP32 WebSocket and the hub all speak the same JSON (README, Protocol v0). A
   protocol change must update the firmware, the hub and the Android app together.
3. **Every command needs the token.** Do not add a command or endpoint that skips the token check. `GET /healthz`
   on the hub is the only unauthenticated route; keep it free of state.
4. **Money and messages.** `dial` and `sms_send` cost the SIM owner money and speak in their name. Do not add
   automatic dialling, bulk SMS or auto-replies.
5. **Hardware safety.** Keep the README's power warnings (modem needs 3.8–4.2 V at 2 A peaks, separate 5 V supply
   for the 5G HAT, antenna on before power).
6. This repo is **public**. Never commit a real token, Wi-Fi password, APN password, phone number or SIM detail.
7. No releases, tags, firmware uploads to a device, or deploys without the owner's say-so.

## Build and test

```sh
pio run                                   # all three firmware envs
cd hub && pip install -e '.[test]' && pytest   # hub tests against a scripted fake SIM8262A
python3 -m unittest tests/test_provision.py    # provisioning protocol (run from the repo root)
cd android && ./gradlew assembleDebug     # companion app
```

## Known gaps (found 2026-12-12)

Draft PR #7 fixes the first item, the token compare, the missing CI and a build that no longer compiled
(unpinned PlatformIO platform). Update this list when it merges.

- **Default credentials work until a device is provisioned.** `include/config.h` compiles in `WIFI_AP_PASS
  "changeme123"` and `API_TOKEN "change-this-token"`, and `cfg_api_token()` falls back to them when NVS has no
  token. Because the repo is public, anyone in Wi-Fi or BLE range of an unprovisioned box can join its access point
  and place calls or send texts. The hub does the same: with no `config.toml` it listens on `0.0.0.0:8080` with the
  default token. A safer default is to refuse every command until provisioned (or generate a random token on first
  boot and show it only over USB), and to have the hub refuse to start with the default token.
- **BLE has no pairing.** The token crosses the BLE link in clear text. README roadmap item 4 (LE Secure Connections
  passkey, per-device token) covers this.
- **No CI.** Nothing builds the firmware, runs the hub tests or builds the APK on a PR. A workflow running the four
  commands above would catch breakage.
- **No licence file.** The README asks people to open an issue before reusing the code.
- The hub's JSON path (`service.py`) compares the token with `!=`, while the REST and WebSocket paths use
  `hmac.compare_digest`. Use the constant-time compare everywhere.

---
*Victorious Framework*
