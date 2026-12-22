"""SMS PDU codec for the hub (README roadmap item 3).

Pure Python, no modem I/O. Covers what text mode cannot do well:

* GSM 7-bit (with the extension table) and UCS2, so emoji and non-Latin text survive;
* concatenated messages (8-bit and 16-bit reference UDH), both splitting on send and reassembly on receive;
* SMS-SUBMIT encoding for ``AT+CMGS=<len>`` in PDU mode and SMS-DELIVER decoding for ``+CMGR``/``+CMGL``/``+CMT``.

The hub uses it when ``sms_mode = "pdu"`` is set in its config. The default stays text mode (``AT+CMGF=1``) until
PDU mode has been tried against a real modem. Nothing here sends anything.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
import time

# 3GPP TS 23.038 default alphabet, index = septet value.
GSM7_BASIC = (
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞ\x1bÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
assert len(GSM7_BASIC) == 128
GSM7_EXT = {"\f": 0x0A, "^": 0x14, "{": 0x28, "}": 0x29, "\\": 0x2F, "[": 0x3C, "~": 0x3D, "]": 0x3E, "|": 0x40, "€": 0x65}
_BASIC_INDEX = {c: i for i, c in enumerate(GSM7_BASIC) if c != "\x1b"}
_EXT_REVERSE = {v: k for k, v in GSM7_EXT.items()}

MAX_PARTS = 10           # refuse to build or accept messages longer than this
_NUMBER_RE = re.compile(r"^\+?[0-9]{1,20}$")


class PduError(ValueError):
    """The PDU or the input cannot be encoded or decoded."""


# ---------------------------------------------------------------- alphabet

def gsm7_septets(text: str) -> list[int] | None:
    """Septets for ``text``, or None if any character needs UCS2."""
    out: list[int] = []
    for ch in text:
        if ch in _BASIC_INDEX:
            out.append(_BASIC_INDEX[ch])
        elif ch in GSM7_EXT:
            out += [0x1B, GSM7_EXT[ch]]
        else:
            return None
    return out


def _septets_to_text(septets: list[int]) -> str:
    out, esc = [], False
    for s in septets:
        if esc:
            out.append(_EXT_REVERSE.get(s, " "))
            esc = False
        elif s == 0x1B:
            esc = True
        else:
            out.append(GSM7_BASIC[s])
    return "".join(out)


def _pack(septets: list[int], fill_bits: int = 0) -> bytes:
    """Packs septets LSB-first, after ``fill_bits`` zero bits (used to align after a UDH)."""
    acc, nbits, out = 0, fill_bits, bytearray()
    for s in septets:
        acc |= (s & 0x7F) << nbits
        nbits += 7
        while nbits >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            nbits -= 8
    if nbits:
        out.append(acc & 0xFF)
    return bytes(out)


def _unpack(data: bytes, count: int, fill_bits: int = 0) -> list[int]:
    acc, nbits, out, it = 0, 0, [], iter(data)
    skip = fill_bits
    for b in it:
        acc |= b << nbits
        nbits += 8
        if skip:
            acc >>= skip
            nbits -= skip
            skip = 0
        while nbits >= 7 and len(out) < count:
            out.append(acc & 0x7F)
            acc >>= 7
            nbits -= 7
    if len(out) < count:
        raise PduError("user data shorter than its length")
    return out


# ---------------------------------------------------------------- addresses

def _encode_address(number: str) -> bytes:
    n = number.strip()
    if not _NUMBER_RE.match(n):
        raise PduError("number must be digits, optionally starting with +")
    intl = n.startswith("+")
    digits = n.lstrip("+")
    toa = 0x91 if intl else 0x81
    padded = digits + ("F" if len(digits) % 2 else "")
    swapped = bytes(int(padded[i + 1] + padded[i], 16) for i in range(0, len(padded), 2))
    return bytes([len(digits), toa]) + swapped


def _decode_semi_octets(data: bytes, ndigits: int) -> str:
    s = "".join(f"{b & 0x0F:X}{b >> 4:X}" for b in data)
    return s[:ndigits].replace("F", "")


def _decode_address(buf: bytes, pos: int) -> tuple[str, int]:
    ndigits, toa = buf[pos], buf[pos + 1]
    nbytes = (ndigits + 1) // 2
    raw = buf[pos + 2: pos + 2 + nbytes]
    if len(raw) < nbytes:
        raise PduError("address runs past the end")
    if (toa & 0x70) == 0x50:  # alphanumeric sender, packed GSM 7-bit
        text = _septets_to_text(_unpack(raw, (ndigits * 4) // 7))
        return text, pos + 2 + nbytes
    num = _decode_semi_octets(raw, ndigits)
    return ("+" + num if (toa & 0x70) == 0x10 else num), pos + 2 + nbytes


# ---------------------------------------------------------------- submit

@dataclass(frozen=True)
class SubmitPart:
    """One PDU to send: ``AT+CMGS=<tpdu_len>`` then ``hex`` and Ctrl-Z."""
    hex: str
    tpdu_len: int


def split_and_encode(number: str, text: str, reference: int, *, request_report: bool = False) -> list[SubmitPart]:
    """SMS-SUBMIT PDUs for ``text``. One part if it fits, otherwise concatenated parts sharing ``reference``."""
    if not text:
        raise PduError("text is empty")
    if not 0 <= reference <= 255:
        raise PduError("reference must fit in one byte")
    septets = gsm7_septets(text)
    if septets is not None:
        chunks = _split_gsm7(septets, 160, 153)
        dcs = 0x00
    else:
        units = _utf16_units(text)
        chunks = _split_ucs2(units, 70, 67)
        dcs = 0x08
    if len(chunks) > MAX_PARTS:
        raise PduError(f"message needs {len(chunks)} parts; the limit is {MAX_PARTS}")
    total = len(chunks)
    parts = []
    for i, chunk in enumerate(chunks, start=1):
        udh = bytes([0x05, 0x00, 0x03, reference, total, i]) if total > 1 else b""
        first = 0x01 | (0x40 if udh else 0) | (0x20 if request_report else 0)  # SUBMIT, UDHI, SRR
        if dcs == 0x00:
            fill = (7 - (len(udh) * 8) % 7) % 7 if udh else 0
            ud = udh + _pack(chunk, fill)
            udl = len(chunk) + ((len(udh) * 8 + fill) // 7 if udh else 0)
        else:
            body = b"".join(u.to_bytes(2, "big") for u in chunk)
            ud = udh + body
            udl = len(ud)
        tpdu = bytes([first, 0x00]) + _encode_address(number) + bytes([0x00, dcs, udl]) + ud
        parts.append(SubmitPart(hex="00" + tpdu.hex().upper(), tpdu_len=len(tpdu)))
    return parts


def _split_gsm7(septets: list[int], single: int, multi: int) -> list[list[int]]:
    if len(septets) <= single:
        return [septets]
    out, cur = [], []
    for i, s in enumerate(septets):
        # never split an escape from the character it escapes
        need = 2 if s == 0x1B else 1
        if s != 0x1B and i > 0 and septets[i - 1] == 0x1B:
            cur.append(s)
            continue
        if len(cur) + need > multi:
            out.append(cur)
            cur = []
        cur.append(s)
    if cur:
        out.append(cur)
    return out


def _utf16_units(text: str) -> list[int]:
    raw = text.encode("utf-16-be")
    return [int.from_bytes(raw[i:i + 2], "big") for i in range(0, len(raw), 2)]


def _split_ucs2(units: list[int], single: int, multi: int) -> list[list[int]]:
    if len(units) <= single:
        return [units]
    out, cur = [], []
    for u in units:
        # keep a surrogate pair (emoji) in one part
        if 0xDC00 <= u <= 0xDFFF and cur:
            cur.append(u)
            continue
        if len(cur) + (2 if 0xD800 <= u <= 0xDBFF else 1) > multi:
            out.append(cur)
            cur = []
        cur.append(u)
    if cur:
        out.append(cur)
    return out


# ---------------------------------------------------------------- deliver

@dataclass(frozen=True)
class Concat:
    reference: int
    total: int
    seq: int


@dataclass(frozen=True)
class Delivered:
    sender: str
    text: str
    timestamp: str          # "YY/MM/DD,HH:MM:SS+ZZ" as text mode shows it; ZZ counts quarter hours
    concat: Concat | None
    smsc: str


def decode_deliver(hex_pdu: str) -> Delivered:
    """Decodes an SMS-DELIVER PDU as given by ``+CMGR``/``+CMGL``/``+CMT`` in PDU mode (SMSC prefix included)."""
    try:
        buf = bytes.fromhex(hex_pdu.strip())
    except ValueError as e:
        raise PduError("PDU is not hex") from e
    try:
        return _decode(buf)
    except IndexError as e:
        raise PduError("PDU ends too early") from e


def _decode(buf: bytes) -> Delivered:
    smsc_len = buf[0]
    smsc = ""
    if smsc_len:
        toa = buf[1]
        smsc = _decode_semi_octets(buf[2:1 + smsc_len], (smsc_len - 1) * 2)
        if (toa & 0x70) == 0x10:
            smsc = "+" + smsc
    pos = 1 + smsc_len
    first = buf[pos]
    if first & 0x03 != 0x00:
        raise PduError("not an SMS-DELIVER PDU")
    udhi = bool(first & 0x40)
    sender, pos = _decode_address(buf, pos + 1)
    pos += 1  # PID
    dcs = buf[pos]
    pos += 1
    ts = buf[pos:pos + 7]
    if len(ts) < 7:
        raise PduError("timestamp runs past the end")
    pos += 7
    udl = buf[pos]
    ud = buf[pos + 1:]
    alphabet = _alphabet(dcs)
    concat = None
    udh_len = 0
    if udhi:
        udh_len = ud[0] + 1
        concat = _parse_udh(ud[1:udh_len])
    if alphabet == "gsm7":
        fill = (7 - (udh_len * 8) % 7) % 7 if udhi else 0
        header_septets = (udh_len * 8 + fill) // 7 if udhi else 0
        septets = _unpack(ud[udh_len:], udl - header_septets, fill)
        text = _septets_to_text(septets)
    elif alphabet == "ucs2":
        body = ud[udh_len:udl]
        text = body.decode("utf-16-be", errors="replace")
    else:
        text = ud[udh_len:udl].hex().upper()
    return Delivered(sender=sender, text=text, timestamp=_timestamp(ts), concat=concat, smsc=smsc)


def _alphabet(dcs: int) -> str:
    group = dcs >> 4
    if group in (0x0, 0x1, 0x2, 0x3):        # general data coding
        if dcs & 0x20:
            raise PduError("compressed SMS is not supported")
        return {0: "gsm7", 1: "8bit", 2: "ucs2"}.get((dcs >> 2) & 0x03, "gsm7")
    if group == 0xF:
        return "8bit" if dcs & 0x04 else "gsm7"
    if group in (0xC, 0xD):
        return "gsm7"
    if group == 0xE:
        return "ucs2"
    return "gsm7"


def _parse_udh(h: bytes) -> Concat | None:
    i = 0
    found = None
    while i + 1 < len(h):
        iei, ln = h[i], h[i + 1]
        data = h[i + 2:i + 2 + ln]
        if iei == 0x00 and ln == 3:
            found = Concat(data[0], data[1], data[2])
        elif iei == 0x08 and ln == 4:
            found = Concat((data[0] << 8) | data[1], data[2], data[3])
        i += 2 + ln
    if found and not (1 <= found.seq <= found.total <= 255):
        return None
    return found


def _timestamp(ts: bytes) -> str:
    d = [((b & 0x0F) * 10) + (b >> 4) for b in ts[:6]]
    tz_raw = ts[6]
    tz = ((tz_raw & 0x07) * 10) + (tz_raw >> 4)
    sign = "-" if tz_raw & 0x08 else "+"
    return f"{d[0]:02d}/{d[1]:02d}/{d[2]:02d},{d[3]:02d}:{d[4]:02d}:{d[5]:02d}{sign}{tz:02d}"


# ---------------------------------------------------------------- reassembly

@dataclass
class _Pending:
    parts: dict[int, str] = field(default_factory=dict)
    total: int = 0
    first_seen: float = 0.0
    timestamp: str = ""


class Reassembler:
    """Joins concatenated parts by (sender, reference). Incomplete messages are dropped after ``ttl`` seconds."""

    def __init__(self, ttl: float = 24 * 3600, clock=time.monotonic):
        self.ttl, self.clock = ttl, clock
        self._pending: dict[tuple[str, int, int], _Pending] = {}

    def add(self, msg: Delivered) -> dict | None:
        """Returns ``{"sender", "text", "timestamp", "parts"}`` once complete, else None."""
        self._expire()
        if msg.concat is None:
            return {"sender": msg.sender, "text": msg.text, "timestamp": msg.timestamp, "parts": 1}
        c = msg.concat
        if c.total > MAX_PARTS:
            return {"sender": msg.sender, "text": msg.text, "timestamp": msg.timestamp, "parts": 1, "partial": True}
        key = (msg.sender, c.reference, c.total)
        p = self._pending.setdefault(key, _Pending(total=c.total, first_seen=self.clock(), timestamp=msg.timestamp))
        p.parts[c.seq] = msg.text
        if len(p.parts) < p.total:
            return None
        del self._pending[key]
        text = "".join(p.parts[i] for i in range(1, p.total + 1))
        return {"sender": msg.sender, "text": text, "timestamp": p.timestamp, "parts": p.total}

    def pending(self) -> int:
        self._expire()
        return len(self._pending)

    def _expire(self) -> None:
        now = self.clock()
        for k in [k for k, p in self._pending.items() if now - p.first_seen > self.ttl]:
            del self._pending[k]
