"""SMS PDU codec tests (roadmap item 3). Pure; no modem needed."""
import pytest

from victormodem_hub import sms_pdu as P

TS = bytes.fromhex("99309251619580")  # 99/03/29,15:16:59, zone +08 quarter hours = UTC+2 (classic example)


def deliver_from_submit(part: P.SubmitPart, sender: str = "+15551234567") -> str:
    """Turns one of our SUBMIT PDUs into the DELIVER a recipient would get, to test both directions."""
    tpdu = bytes.fromhex(part.hex[2:])
    first, pos = tpdu[0], 2
    alen = tpdu[pos]
    pos += 2 + (alen + 1) // 2
    pid, dcs, udl = tpdu[pos], tpdu[pos + 1], tpdu[pos + 2]
    ud = tpdu[pos + 3:]
    dfirst = 0x04 | (first & 0x40)
    return "00" + (bytes([dfirst]) + P._encode_address(sender) + bytes([pid, dcs]) + TS + bytes([udl]) + ud).hex()


def test_known_submit_vector():
    [part] = P.split_and_encode("+27838890001", "hellohello", 0)
    assert part.hex == "0001000B917238880900F100000AE8329BFD4697D9EC37"
    assert part.tpdu_len == 22


def test_known_deliver_vector():
    d = P.decode_deliver("07917283010010F5040BC87238880900F10000993092516195800AE8329BFD4697D9EC37")
    assert d.text == "hellohello"
    assert d.sender == "27838890001"
    assert d.smsc == "+27381000015"
    assert d.timestamp == "99/03/29,15:16:59+08"
    assert d.concat is None


def test_gsm7_extension_chars_round_trip():
    text = "Price: 5€ [ok] {x} ~|^\\"
    [part] = P.split_and_encode("+15550000000", text, 1)
    assert P.decode_deliver(deliver_from_submit(part)).text == text


def test_ucs2_emoji_round_trip():
    text = "Hi 👋 Привет"
    [part] = P.split_and_encode("+15550000000", text, 1)
    assert part.hex[2:].startswith("01000B91")
    assert P.decode_deliver(deliver_from_submit(part)).text == text


def test_long_gsm7_splits_into_153_septet_parts_and_reassembles():
    text = "A" * 400
    parts = P.split_and_encode("+15550000000", text, 42)
    assert len(parts) == 3
    r = P.Reassembler()
    out = None
    for part in reversed(parts):          # arrive out of order
        out = r.add(P.decode_deliver(deliver_from_submit(part)))
    assert out == {"sender": "+15551234567", "text": text, "timestamp": "99/03/29,15:16:59+08", "parts": 3}
    assert r.pending() == 0


def test_long_ucs2_keeps_surrogate_pairs_whole():
    text = "😀" * 40                      # 80 UTF-16 units -> 2 parts of at most 67
    parts = P.split_and_encode("+15550000000", text, 7)
    assert len(parts) == 2
    texts = [P.decode_deliver(deliver_from_submit(p)).text for p in parts]
    assert "".join(texts) == text
    assert all("\ufffd" not in t for t in texts)


def test_escape_never_split_from_its_character():
    text = "x" * 152 + "€" + "y" * 20       # the € escape sits on the part boundary
    parts = P.split_and_encode("+15550000000", text, 3)
    joined = "".join(P.decode_deliver(deliver_from_submit(p)).text for p in parts)
    assert joined == text


def test_partial_message_waits_then_expires():
    now = [0.0]
    r = P.Reassembler(ttl=60, clock=lambda: now[0])
    parts = P.split_and_encode("+15550000000", "B" * 200, 9)
    assert r.add(P.decode_deliver(deliver_from_submit(parts[0]))) is None
    assert r.pending() == 1
    now[0] = 61
    assert r.pending() == 0


def test_rejects_bad_input():
    with pytest.raises(P.PduError):
        P.split_and_encode("555-1234", "hi", 0)
    with pytest.raises(P.PduError):
        P.split_and_encode("+15550000000", "", 0)
    with pytest.raises(P.PduError):
        P.split_and_encode("+15550000000", "Z" * 2000, 0)   # more than 10 parts
    with pytest.raises(P.PduError):
        P.decode_deliver("zz")
    with pytest.raises(P.PduError):
        P.decode_deliver("0004")
    with pytest.raises(P.PduError):
        P.decode_deliver("0001000B917238880900F100000AE8329BFD4697D9EC37")  # a SUBMIT, not a DELIVER


def test_status_report_flag():
    [part] = P.split_and_encode("+15550000000", "hi", 0, request_report=True)
    assert int(part.hex[2:4], 16) & 0x20
