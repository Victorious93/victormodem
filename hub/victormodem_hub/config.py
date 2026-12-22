from __future__ import annotations
import os, tomllib
from dataclasses import dataclass, field

DEFAULT_PATH = "/etc/victormodem/config.toml"
MIN_TOKEN_LEN = 16
# Tokens that are published in this repository and must never be accepted.
KNOWN_TOKENS = frozenset({"change-this-token", "generate-with: openssl rand -hex 24"})

class ConfigError(ValueError):
    """The configuration is unsafe to run with."""

@dataclass
class Config:
    token: str = ""                  # no default: the hub refuses to start without a real token
    at_port: str = "auto"            # "auto" = probe /dev/ttyUSB* for an AT responder
    at_baud: int = 115200
    esp_uart: str = "/dev/ttyAMA0"   # Pi 5 GPIO14/15 (enable_uart=1, dtoverlay=uart0)
    esp_baud: int = 921600
    esp_enabled: bool = True
    apn: str = "vzwinternet"         # Visible/Total Wireless on Verizon; check your plan
    data_backend: str = "modemmanager"  # modemmanager | rndis | none
    sms_mode: str = "text"           # text (AT+CMGF=1, 160 plain chars) | pdu (AT+CMGF=0: emoji, any language, long texts)
    state_dir: str = "/var/lib/victormodem"
    host: str = "0.0.0.0"
    port: int = 8080
    extra: dict = field(default_factory=dict)

def load(path: str | None = None) -> Config:
    path = path or os.environ.get("VICTORMODEM_CONFIG", DEFAULT_PATH)
    if not os.path.exists(path):
        return Config()
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    known = {k: raw.pop(k) for k in list(raw) if k in Config.__dataclass_fields__}
    return Config(**known, extra=raw)

def validate(cfg: Config) -> None:
    """Refuse a missing, short or published token, so a fresh hub never answers to a known secret."""
    t = cfg.token or ""
    if not t:
        raise ConfigError(f"no token set: add token = \"...\" to {DEFAULT_PATH} (e.g. openssl rand -hex 24)")
    if t in KNOWN_TOKENS:
        raise ConfigError("token is the published example value: replace it (e.g. openssl rand -hex 24)")
    if len(t) < MIN_TOKEN_LEN:
        raise ConfigError(f"token is shorter than {MIN_TOKEN_LEN} characters")
    if cfg.sms_mode not in ("text", "pdu"):
        raise ConfigError('sms_mode must be "text" or "pdu"')
