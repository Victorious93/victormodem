"""Hub in PDU mode (sms_mode = "pdu") against the scripted fake modem."""
import asyncio, json, pathlib, sys
import pytest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from victormodem_hub import sms_pdu as P
from victormodem_hub.at import AtEngine
from victormodem_hub.config import Config, ConfigError, validate
from victormodem_hub.service import Hub
from fake_modem import FakeModem
from test_sms_pdu import deliver_from_submit

TOKEN = "t0k-0123456789abcdef"
KNOWN = "07917283010010F5040BC87238880900F10000993092516195800AE8329BFD4697D9EC37"  # "hellohello"


class PduModem(FakeModem):
    def __init__(self):
        super().__init__()
        self.pdus = {5: (1, KNOWN)}
        self.fail_at_part = None
        self._parts = 0

    async def write(self, data: bytes) -> None:
        if self._sms_target is not None and data.endswith(b"\x1a"):
            self.sent.append("PDU:" + data[:-1].decode()); self._sms_target = None
            self._parts += 1
            if self.fail_at_part == self._parts: self._out("+CMS ERROR: 500")
            else: self._out(f"+CMGS: {40 + self._parts}", "OK")
            return
        await super().write(data)

    def _handle(self, c: str) -> None:
        if c.startswith("AT+CMGR="):
            self.sent.append(c); i = int(c.split("=")[1])
            if i in self.pdus:
                stat, pdu = self.pdus[i]; self._out(f"+CMGR: {stat},,{len(pdu) // 2 - 8}", pdu, "OK")
            else: self._out("+CMS ERROR: invalid memory index")
        elif c.startswith("AT+CMGL="):
            self.sent.append(c)
            self._out("+CMGL: 5,1,,22", KNOWN, "+CMGL: 6,3,,20", "0011000B915155214365F70000AA0548656C6C6F", "OK")
        else:
            super()._handle(c)


@pytest.fixture
def cfg(tmp_path):
    return Config(token=TOKEN, state_dir=str(tmp_path), data_backend="rndis", esp_enabled=False, sms_mode="pdu")


async def mk(cfg):
    fm = PduModem(); at = AtEngine(fm); hub = Hub(at, cfg); at.start()
    await hub.init_modem(); events = []; hub.listeners.append(events.append)
    return fm, at, hub, events


def run(coro): return asyncio.run(coro)


def test_pdu_mode_init_skips_text_mode(cfg):
    async def t():
        fm, at, hub, _ = await mk(cfg)
        assert "AT+CMGF=0" in fm.sent and "AT+CMGF=1" not in fm.sent and 'AT+CSCS="GSM"' not in fm.sent
        await at.stop()
    run(t())


def test_send_emoji_and_long_text(cfg):
    async def t():
        fm, at, hub, _ = await mk(cfg)
        hub._ref = 7
        r = await hub.sms_send("+15551234567", "On my way 👋")
        assert r == {"ok": True, "parts": 1, "refs": [41], "ref": 41}
        [part] = P.split_and_encode("+15551234567", "On my way 👋", 7)
        assert f"AT+CMGS={part.tpdu_len}" in fm.sent and "PDU:" + part.hex in fm.sent
        r = await hub.sms_send("+15551234567", "B" * 400)
        assert r["ok"] and r["parts"] == 3 and r["refs"] == [42, 43, 44]
        assert hub._ref == 9
        assert not (await hub.sms_send("+1555;ATZ", "x"))["ok"]
        assert not (await hub.sms_send("+15551234567", ""))["ok"]
        await at.stop()
    run(t())


def test_send_stops_at_the_first_failed_part(cfg):
    async def t():
        fm, at, hub, _ = await mk(cfg)
        fm.fail_at_part = 2
        r = await hub.sms_send("+15551234567", "C" * 400)
        assert not r["ok"] and r["parts"] == 3 and r["sent"] == 1 and r["refs"] == [41]
        assert sum(1 for s in fm.sent if s.startswith("PDU:")) == 2
        await at.stop()
    run(t())


def test_read_and_list_decode_pdus(cfg):
    async def t():
        fm, at, hub, _ = await mk(cfg)
        r = await hub.sms_read(5)
        assert r["ok"] and r["text"] == "hellohello" and r["from"] == "27838890001" and r["status"] == "REC READ"
        assert r["time"] == "99/03/29,15:16:59+08"
        lst = await hub.sms_list("ALL")
        assert "AT+CMGL=4" in fm.sent
        assert [m["index"] for m in lst["messages"]] == [5, 6]
        assert lst["messages"][0]["text"] == "hellohello"
        assert lst["messages"][1]["status"] == "STO SENT" and "pdu" in lst["messages"][1]  # a SUBMIT keeps its hex
        assert not (await hub.sms_list("bogus"))["ok"]
        await at.stop()
    run(t())


def test_incoming_long_text_is_joined_before_the_event(cfg, tmp_path):
    async def t():
        fm, at, hub, ev = await mk(cfg)
        parts = P.split_and_encode("+15550000000", "D" * 300, 99)
        fm.pdus = {10: (0, deliver_from_submit(parts[1])), 11: (0, deliver_from_submit(parts[0]))}
        fm.urc('+CMTI: "SM",10'); await asyncio.sleep(0.2)
        assert not [e for e in ev if e["event"] == "sms"]
        fm.urc('+CMTI: "SM",11'); await asyncio.sleep(0.2)
        [sms] = [e["data"] for e in ev if e["event"] == "sms"]
        assert sms["text"] == "D" * 300 and sms["parts"] == 2 and sms["from"] == "+15551234567"
        saved = [json.loads(l) for l in (tmp_path / "sms.jsonl").read_text().splitlines()]
        assert len(saved) == 1 and saved[0]["text"] == "D" * 300
        await at.stop()
    run(t())


def test_config_rejects_unknown_sms_mode():
    with pytest.raises(ConfigError):
        validate(Config(token=TOKEN, sms_mode="binary"))


def test_status_reports_the_longest_text(cfg, tmp_path):
    async def t():
        fm, at, hub, _ = await mk(cfg)
        assert (await hub.status())["sms_max"] == 1530
        text_cfg = Config(token=TOKEN, state_dir=str(tmp_path / "t"), data_backend="rndis", esp_enabled=False)
        fm2 = FakeModem(); at2 = AtEngine(fm2); hub2 = Hub(at2, text_cfg); at2.start()
        assert (await hub2.status())["sms_max"] == 160
        await at.stop(); await at2.stop()
    run(t())
