<div align="center">

<img src="assets/logo.jpg" width="200" alt="VictorModem logo"/>

# VictorModem

**An ESP32-S3 + cellular modem second phone line, controlled from your phone.**

<p>
  <img src="https://img.shields.io/badge/platform-ESP32%20%26%20Pi%20%26%20Android-00E5FF?style=flat-square&labelColor=0B0F1A" alt="Platform"/>
  <a href="https://victorious-framework.pages.dev"><img src="https://img.shields.io/badge/Victorious-Framework-FF2BD6?style=flat-square&labelColor=0B0F1A" alt="Victorious Framework"/></a>
</p>

<p><a href="https://victorious-framework.pages.dev">Victorious Framework</a></p>

</div>

---

> **Status: early scaffold, hardware design.** There is no Android release and no CI. Firmware, hub and app code exist, but treat hardware behaviour as unverified unless a doc in this repository says it was tested. Companion app package id: `com.victorious.victormodem`; the hardware itself has no Android package.

## Install and build

- **Hub tests:** `cd hub && pip install -e .[test] && pytest`
- **Firmware:** PlatformIO environments listed below (`pio run -e <env>`).
- **Android app:** `cd android && ./gradlew assembleDebug`. No release APK has been published.

Victorious's second phone line in a box: an **ESP32-S3** drives a **cellular modem** (SIMCom SIM7600, SIMCom A7670, or Quectel EC25) with **its own SIM**. Your phone connects over **BLE** or **Wi-Fi** to place and answer calls, send and receive SMS, and use the modem's data connection.

Two first-class builds share **one phone protocol** (BLE GATT + Wi-Fi HTTP/WebSocket JSON, see *Protocol*), so the Android app doesn't change between them:

| Build | Hardware | PlatformIO env | Who speaks AT |
|---|---|---|---|
| **5G** | Raspberry Pi 5 + Waveshare PCIe to 5G HAT+ (M.2 Key B) + SIMCom SIM8262A-M2, with an ESP32-S3 as the BLE/Wi-Fi bridge | `esp32s3_bridge5g` + `hub/` (Python daemon on the Pi) | Pi hub over USB `/dev/ttyUSB*` |
| **4G** | LilyGO T-SIM7600G-H (SIM7600G-H, Verizon-certified VoLTE) | `tsim7600_4g` (runs on the board's own ESP32) or `esp32s3_direct4g` (separate ESP32-S3 wired to the modem UART) | ESP32 directly |

Brand: neon ring, cyan `#00F0FF` to magenta `#FF00E5`, on near-black `#0A0A12`.

## Legal use only
Use it only with a SIM and service plan you own. The firmware does not and will not change or spoof the IMEI, carrier-unlock the modem, clone SIMs, or intercept anyone else's traffic. Follow local rules for call recording and automated SMS.

## Wiring (4G direct build)

| ESP32-S3 (DevKitC-1) | Modem | Notes |
|---|---|---|
| GPIO17 (TX) | RXD | Check the logic level. SIM7600/EC25 UART is 1.8 V on many bare modules, so use a level shifter (e.g. TXS0108E). Breakout boards often already shift to 3.3 V |
| GPIO18 (RX) | TXD | Same as above |
| GPIO4 | PWRKEY | Through an NPN/N-MOSFET (HIGH on the GPIO pulls PWRKEY low for about 600 ms). Many boards also have a PWRKEY jumper or auto-on |
| GPIO5 | RESET (optional) | Open-drain via transistor |
| GPIO6 | RI (optional) | Ring indicator, for waking from sleep |
| GND | GND | Common ground is required |

**Power:** the modem needs **3.8–4.2 V (VBAT) at 2 A peak**, because GSM/LTE TX bursts are large. Use a 1S Li-ion cell or a buck converter rated 3 A, plus at least 1000 µF of low-ESR bulk capacitance close to the module. **Do not power the modem from the ESP32's 3.3 V pin or from USB alone.** Brown-outs show up as random resets or `+CPIN: NOT READY`. Connect an LTE antenna (main, plus diversity if available) before powering on.

Pins are set in `include/config.h`.

## 5G architecture (Pi 5 hub)
```mermaid
flowchart LR
  Phone["Moto G Play (Android app)"] -- "BLE GATT JSON" --> ESP["ESP32-S3<br/>env esp32s3_bridge5g"]
  Phone -- "Wi-Fi WS :81 / HTTP :80" --> ESP
  Phone -. "optional: LAN REST/WS :8080 (Bearer token)" .-> HUB
  ESP -- "UART 921600, 3.3 V<br/>NDJSON (GPIO14/15)" --> HUB["Pi 5: victormodem-hub<br/>FastAPI + AT engine"]
  HUB -- "USB AT /dev/ttyUSBx<br/>ATD/ATA/CHUP, CMGS/CMGL, +CMTI" --> MOD["SIM8262A-M2<br/>(5G HAT+, M.2 Key B)"]
  MM["ModemManager / QMI<br/>or RNDIS"] -- data --> MOD
  HUB -- "mmcli simple-connect" --> MM
  MOD -- "PCM/I2S audio (needs codec bridge)" -.-> AUD["I2S codec -> Pi or ESP32 (TODO)"]
  MOD --- SIM["Visible / Total Wireless SIM (Verizon)"]
```
The ESP32 in bridge mode re-numbers each request id, forwards it to the hub unchanged (the **hub checks the token**), maps the response back to the BLE/WS client that asked, and broadcasts hub events (`ring`, `incoming_call`, `sms`, `call_ended`, ...). It pings the hub every 5 s and answers `hub offline` if the hub hasn't replied for 15 s.

UART wiring (both sides are 3.3 V, so no level shifter): ESP GPIO17 TX -> Pi **GPIO15 RXD (pin 10)**, ESP GPIO18 RX <- Pi **GPIO14 TXD (pin 8)**, GND <-> GND (pin 6). Don't connect the 5 V rails. On the Pi, add `dtparam=uart0=on` to `/boot/firmware/config.txt` and disable the serial console (`raspi-config` > Interface > Serial: login shell **No**, hardware **Yes**). The port is `/dev/ttyAMA0`.

### Hub (`hub/`)
Python 3.11+, FastAPI, pyserial. Config is at `/etc/victormodem/config.toml` (see `hub/deploy/config.toml.example`). The hub **refuses to start** without a token, with the published example token, or with a token shorter than 16 characters; `install.sh` writes a random one on first install. State (SMS log `sms.jsonl`) at `/var/lib/victormodem`, systemd unit `hub/deploy/victormodem-hub.service`, installer `hub/deploy/install.sh`.
- AT engine: one command in flight, URC dispatch (RING, +CLIP, +CMTI, NO CARRIER, VOICE CALL), `> ` prompt for CMGS, timeouts with recovery. `at_port = "auto"` probes `/dev/ttyUSB*` for a port that answers `AT`.
- REST (header `Authorization: Bearer <token>`): `GET /api/status`, `POST /api/call/dial|answer|hangup`, `GET /api/calls`, `POST /api/sms`, `GET /api/sms[?filter=]`, `GET|DELETE /api/sms/{i}`, `POST /api/data/up|down`, `POST /api` (generic JSON protocol). WebSocket: `/ws?token=...` (requests + pushed events). `GET /healthz` needs no auth.
- Data: `data_backend = "modemmanager"` (`mmcli --simple-connect`, QMI/MBIM) or `"rndis"` (`AT$QCRMCALL`).
- SMS: `sms_mode = "text"` (default, 160 plain characters) or `"pdu"` (emoji, any language, long texts split into up to 10 parts; not yet tried on a modem).
- Tests: `cd hub && pip install -e .[test] && pytest`. These use a scripted fake SIM8262A (`tests/fake_modem.py`).
- If ModemManager is running, it may also probe the AT port. Pin the hub's port with a udev rule plus `ID_MM_PORT_IGNORE=1` on that one tty (keep the QMI/cdc-wdm port for MM).

## 4G architecture (direct)
```
 Phone (Android app / any BLE or WS client)
     │ BLE GATT (JSON lines)      │ Wi-Fi AP 192.168.4.1: HTTP :80 /api, WebSocket :81
     ▼                            ▼
 ┌───────────── api.cpp: JSON protocol router + token auth ─────────────┐
 │ services.cpp: voice (ATD/ATA/ATH|CHUP) · SMS (CMGF=1, CMGS/CMGR/CMGL)│
 │               data (CGDCONT, NETOPEN/CIPOPEN or QIACT/QIOPEN) · status│
 ├──────────────── modem.cpp: UART AT driver ───────────────────────────┤
 │ FIFO command queue (one command in flight, per-command timeout,      │
 │ "> " prompt + payload + Ctrl-Z) · URC parser (RING, +CLIP, +CMTI,    │
 │ NO CARRIER…) → events · auto-detect via ATI (SIM7600 / A7670 / EC25) │
 └──────────────────────────────────────────────────────────────────────┘
     │ UART1 115200 8N1 + PWRKEY
     ▼
  Cellular modem + SIM + antenna
```
Model differences: hangup uses `AT+CHUP` on SIMCom and `ATH` on EC25. TCP uses `NETOPEN/CIPOPEN/CIPSEND` on SIMCom and `QICSGP/QIACT/QIOPEN/QISEND` on Quectel.

## Protocol (v0)
The same UTF-8 JSON is used on every transport. On BLE, each message ends with `\n` and can arrive in several notify chunks.

- BLE service `7a1c0001-5e5f-4d1b-9c3a-56c7f0a0b001`. RX (write) is `…0002…`, TX (notify) is `…0003…`.
- WebSocket `ws://192.168.4.1:81/`. HTTP `POST /api` returns `202`, and the result is pushed over WebSocket.

Request: `{"id":1,"token":"…","cmd":"dial","number":"+15551234567"}`

| cmd | params |
|---|---|
| `dial` | `number` |
| `answer` / `hangup` | none |
| `sms_send` | `number`, `text` (1–160 GSM chars; up to `sms_max` with emoji and any language on a hub in PDU mode) |
| `sms_read` | `index` |
| `sms_list` | `filter` (`ALL`, `REC UNREAD`, …) |
| `data_up` / `data_down` | `apn` (optional) |
| `http_get` | `host`, `port`, `path` (demonstrates the modem's TCP stack) |
| `status` | returns model, CSQ, CREG, COPS, and `sms_max` (longest text `sms_send` accepts: 160, or 1530 on a hub in PDU mode) |

Response: `{"type":"response","id":1,"result":{"ok":true,...}}`

Events: `{"type":"event","event":"incoming_call","data":{"number":"+1555…"}}`. Event names: `ring`, `incoming_call`, `call_ended`, `sms_received` (index), `sms` (auto-fetched body), `urc` (raw line).

## Build
```
pip install platformio
pio run                                   # builds all three envs
pio run -e esp32s3_bridge5g -t upload     # 5G bridge ESP32-S3
pio run -e tsim7600_4g -t upload          # 4G on LilyGO T-SIM7600G-H
pio run -e esp32s3_direct4g -t upload     # 4G, S3 wired to a SIM7600 module
```
`tsim7600_4g` uses the LilyGO pin map (TX27/RX26/PWRKEY4/RI33/FLIGHT25). Check it against your board revision.
Before use, provision the box over USB (see *Fleet USB provisioning*): until an `api_token` is set, the firmware answers every command with `not provisioned` and pushes no events, the Wi-Fi access point stays off until both `api_token` and `ap_pass` are set and the board is rebooted, and BLE stays off until both `api_token` and `ble_pin` are set and the board is rebooted. The `WIFI_AP_PASS` and `API_TOKEN` values in `include/config.h` are public placeholders and never unlock the box. Set `DEFAULT_APN` (or provision `apn`) for your carrier.

## Roadmap
1. **Audio path.** Today, call audio goes to the modem's own analog/PCM audio pins (handset or speaker). Next is the modem PCM/I2S feeding the ESP32-S3 I2S, then streaming to the phone (BLE has too little bandwidth for good audio, so use Wi-Fi with Opus or G.711 over WS/RTP). The alternative is a Bluetooth Classic HFP module, since the S3 has no BR/EDR.
2. **PPPoS.** Move to ESP-IDF `esp_modem` with CMUX so data (PPP) and AT control share the UART. Then the ESP32 can route phone traffic over LTE (Wi-Fi AP + NAPT).
3. SMS: PDU mode, UCS2/emoji, concatenated messages, a store on NVS/SD, and delivery reports. (Started: the hub has a PDU codec, `hub/victormodem_hub/sms_pdu.py`, with GSM 7-bit, UCS2, split and reassembly, tested offline. The hub can use it now: set `sms_mode = "pdu"` in its config for emoji, any language and texts up to 10 parts, sent part by part and joined again on receive. Text mode stays the default until PDU mode is tried on a real modem.)
4. Security: an optional WPA3 AP. (Done: per-device token in NVS, and BLE pairing with a provisioned passkey over LE Secure Connections.)
5. Reliability: modem watchdog and re-init, network registration events, low-power mode with RI wake, OTA updates.
6. **Companion Android app** (Kotlin + Jetpack Compose, neon-ring theme): BLE/WS client, dialer, in-call screen, SMS threads, notifications via a foreground service, signal and data dashboard, and later audio streaming and Android `ConnectionService` integration.

## BOM (prices as of Oct 2026; **(unverified)** = not checked against a live listing)

**5G build**
| Part | Price | Source |
|---|---|---|
| Waveshare PCIe to 5G HAT+ with SIM8262A-M2 (antennas included) | $349.99 | https://www.amazon.com/dp/B0D4DRD5H2 |
| Raspberry Pi 5, 4 GB (8 GB is about $80) | ~$60 **(unverified)** | raspberrypi.com resellers |
| Official Raspberry Pi 27 W USB-C PSU | ~$12 **(unverified)** | |
| Official Pi 5 Active Cooler | ~$5 **(unverified)** | |
| microSD 32 GB A2 (NVMe boot isn't an option because the HAT uses the Pi 5 PCIe port) | ~$10 **(unverified)** | |
| ESP32-S3-DevKitC-1 (BLE/Wi-Fi bridge) | ~$15 **(unverified)** | |
| 5 V/5 A buck or 5 V 5 A supply for the HAT's separate input (see Power) | ~$15 **(unverified)** | |
| I2S/PCM codec bridge for call audio (e.g. WM8960 HAT or MAX98357+INMP441 on ESP32) | ~$10–25 **(unverified)** | |
| Visible / Total Wireless physical SIM | plan | |
| **Total** | **~$480–500** | |

**4G build**
| Part | Price | Source |
|---|---|---|
| LilyGO T-SIM7600G-H (ESP32 + SIM7600G-H, Verizon VoLTE) | $63 | https://www.amazon.com/dp/B0C6PPR3V1 |
| 18650 cell (board has a holder/charger) or 5 V 2 A+ USB supply | ~$8 **(unverified)** | |
| LTE antenna (often included) / GPS antenna | included / ~$5 **(unverified)** | |
| **Total** | **~$70–80** | |

## Power (5G)
- Pi 5 needs the **27 W (5 V 5 A)** PSU. Otherwise it caps USB current and warns about undervoltage.
- The SIM8262A draws **2–3 A bursts** at its 3.3–4.2 V rail during 5G/LTE TX. Power the 5G HAT+ from its **own 5 V regulator/supply** (rated ≥3 A continuous, ideally 5 A) rather than leeching from the Pi's 5 V through the header or PCIe FFC. Share GND only. Keep bulk capacitance near the module, use short, thick leads, and expect brownout symptoms (`+CPIN: NOT READY`, USB re-enumeration) if the supply sags.
- Power the ESP32-S3 from its USB port or from the Pi's 3.3 V (pin 1, <500 mA total budget), not both at once.

## Thermals (5G)
SIM8262A modules get hot under sustained 5G data (heat-pad the module to the HAT's heatsink/case). Use the Pi 5 Active Cooler, a ventilated case, and spacing between the Pi SoC and the HAT. Monitor with `vcgencmd measure_temp` and `AT+CPMUTEMP`. Expect throttling in closed enclosures, and keep it out of direct sun or a hot car.

## Open risks
1. **Verizon voice certification.** The SIM8262A-M2 is not (as far as we can find) on Verizon's approved/certified device list for VoLTE voice. Data may work, but **calls may be refused or VoLTE may not provision**. The 4G build (SIM7600G-H, Verizon-certified) is the safe voice path.
2. **Call audio is PCM/I2S only** on the SIM8262A-M2 (no analog). Calls connect, but you'll hear nothing until a codec bridge exists: PCM into a Pi I2S codec (WM8960-class) or into the ESP32-S3 I2S, then streamed to the phone over Wi-Fi (Opus/G.711). The M.2 PCM pins must also be routed out on the HAT. Verify against the Waveshare schematic.
3. **Visible / Total Wireless may refuse the device IMEI** (non-phone/module IMEI not in their compatibility database, or an IMEI unlock check). We will **not** change or spoof the IMEI. If activation fails, ask the carrier, or use a plan that supports IoT/hotspot modules.
4. Untested on hardware: SIM8262A USB port layout (which ttyUSB is AT), `AT$QCRMCALL` RNDIS usage, and `AT+C5GREG` availability depend on firmware. The hub probes and fails soft.
5. SMS is GSM 7-bit text mode only (no UCS2/emoji or concatenation yet), and the bridge's BLE notify throughput is limited (~180 B chunks).
6. Security: one shared token, Wi-Fi AP with WPA2 PSK, and a plain-HTTP hub API. BLE requires pairing with the provisioned 6-digit `ble_pin` passkey (LE Secure Connections, MITM-protected, bonded) before a phone can send commands or receive events. Put the hub on a trusted LAN or behind TLS. An unprovisioned box and a hub without a real token refuse to work rather than fall back to the published defaults.

## Fleet USB provisioning (contract v1)

> **Status: build-verified only, untested on hardware.**

JSON lines over the USB serial port at 115200 baud (native USB CDC on the ESP32-S3 envs, UART0 / the CH9102 bridge on `tsim7600_4g`). Each object is one line ending in `\n`. Firmware log/debug lines never start with `{`, and modem events are printed as `event: {...}`. Hosts should ignore any line that doesn't start with `{`.

Commands are accepted **for the first 10 s after boot**, or **at any time while the device is unprovisioned** (no `api_token` in NVS). While unprovisioned, the phone protocol (BLE and Wi-Fi) refuses every command and sends no events; the Wi-Fi AP starts only after `api_token` and `ap_pass` are both provisioned and the board reboots, and BLE starts only after `api_token` and `ble_pin` are both provisioned and the board reboots. Values live in Preferences/NVS namespace `fleet` and override the `include/config.h` defaults at runtime.

| cmd | request | reply |
|---|---|---|
| hello | `{"v":1,"cmd":"hello"}` | `{"v":1,"ok":true,"project":"victormodem","fw":"0.2.0","env":"<pio env>","chip":"esp32s3\|esp32","keys":[...]}` |
| get | `{"v":1,"cmd":"get"}` | `{"v":1,"ok":true,"provisioned":bool,"cfg":{...}}`. Secrets come back as `"***"` |
| provision | `{"v":1,"cmd":"provision","cfg":{...}}` | `{"v":1,"ok":true}` or `{"v":1,"ok":false,"err":"..."}`. The whole cfg is validated before anything is written, and unknown keys are rejected. Takes effect after `reboot` |
| reboot | `{"v":1,"cmd":"reboot"}` | `{"v":1,"ok":true}`, then restarts |
| factory_reset | `{"v":1,"cmd":"factory_reset"}` | `{"v":1,"ok":true}`. Clears the `fleet` namespace (reboot to apply) |

| key | type | limits | secret | envs |
|---|---|---|---|---|
| ap_ssid | string | 1–32 | | all |
| ap_pass | string | 8–63 | yes | all |
| api_token | string | 16–128 | yes | all |
| ble_pin | integer | 0–999999 | yes | all. 6-digit BLE pairing passkey; the phone asks for it on first connect |
| apn | string | 0–63 | | direct4g, tsim7600_4g |
| apn_user | string | 0–63 | | direct4g, tsim7600_4g |
| apn_pass | string | 0–63 | yes | direct4g, tsim7600_4g |
| hub_baud | integer | 9600–3000000 | | bridge5g |

Host tool: `tools/vm_provision.py /dev/ttyACM0 provision api_token=... ap_pass=... ble_pin=123456` (needs pyserial). Protocol tests (no pyserial): `python3 -m unittest tests/test_provision.py`. The firmware version is set by `fw_flags` in `platformio.ini`, and the env name comes from `$PIOENV`.

## Android companion app (`android/`)

Kotlin + Jetpack Compose, minSdk 26 / targetSdk 35. It's built for the Moto G Play 2025/2026. It connects over BLE GATT (service `7a1c0001-…`, RX write `…0002…`, TX notify `…0003…`, newline-reassembled), the ESP32 WebSocket `ws://192.168.4.1:81/`, or the Pi hub `ws://<hub>:8080/ws?token=…`. Screens: Connect (token entry), Dialer, SMS, Status. It posts notifications for incoming calls and SMS.

Build: `cd android && ./gradlew assembleDebug` → `app/build/outputs/apk/debug/app-debug.apk`.

---

## Victorious fleet

VictorModem is part of the [Victorious Framework](https://victorious-framework.pages.dev), a family of Android and PC tools by Victorious. **Every app works standalone; fleet integrations are optional** and never required.

Related: [VictorLaunch](https://github.com/Victorious93/victorlaunch) (fleet launcher and theme provider), [droidcommand-AI](https://github.com/Victorious93/droidcommand-AI) (fleet controller), [victorious-fleet](https://github.com/Victorious93/victorious-fleet) (index of all fleet apps). The full roster lives in [victorious-fleet](https://github.com/Victorious93/victorious-fleet), and live status is in [fleet-manifest](https://github.com/Victorious93/fleet-manifest).

## Contributing

Issues and pull requests are welcome. Keep changes focused, match the existing code style, never commit secrets or release keys, and keep any fleet integration optional so the app still works on its own. Open a PR against the default branch and wait for CI to pass.

## License

This repository does not include a LICENSE file yet, so no license is granted beyond what the author states elsewhere. Please open an issue before reusing the code.

## Security checks

`.github/workflows/security-scan.yml` scans for committed secrets (gitleaks, full git history) and known-vulnerable dependencies (osv-scanner, plus direct Gradle dependencies) on every pull request, on pushes to `main` and weekly. It is report-only: findings show as warnings and in the run summary, with secret values redacted, and never block a merge.
