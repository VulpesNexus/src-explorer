"""Verify every byte of a raw 2,352-byte CD-ROM data sector.

ECMA-130, second edition, sections 14 and 15 specify sync, header, and the
EDC/ECC fields. The reflected EDC polynomial is 0xD8018001 (the reflection
of 0x8001801B). Mode 2 Form 2 has EDC but no P/Q parity. A readable ISO
filesystem alone does not establish any of these checks.
"""
import collections
import os
import struct


SECTOR = 2352
SYNC = b"\x00" + b"\xff" * 10 + b"\x00"


def _tables():
    forward = [0] * 256
    backward = [0] * 256
    edc = [0] * 256
    for i in range(256):
        doubled = (i << 1) ^ (0x11D if i & 0x80 else 0)
        forward[i] = doubled
        backward[i ^ doubled] = i
        value = i
        for _ in range(8):
            value = (value >> 1) ^ (0xD8018001 if value & 1 else 0)
        edc[i] = value
    return forward, backward, edc


_FORWARD, _BACKWARD, _EDC = _tables()


def edc(data):
    """CD-ROM CRC-32, initialized to zero and emitted little endian."""
    value = 0
    for byte in data:
        value = (value >> 8) ^ _EDC[(value ^ byte) & 0xFF]
    return struct.pack("<I", value)


def _parity(source, major_count, minor_count, major_mult, minor_inc):
    """One Reed-Solomon P or Q pass over the interleaved GF(2^8) symbols."""
    size = major_count * minor_count
    if len(source) < size:
        raise ValueError("ECC source is short")
    parity = bytearray(2 * major_count)
    for major in range(major_count):
        index = (major >> 1) * major_mult + (major & 1)
        a = b = 0
        for _ in range(minor_count):
            symbol = source[index]
            index += minor_inc
            if index >= size:
                index -= size
            a ^= symbol
            b ^= symbol
            a = _FORWARD[a]
        a = _BACKWARD[_FORWARD[a] ^ b]
        parity[major] = a
        parity[major + major_count] = a ^ b
    return bytes(parity)


def ecc(source):
    """Return the 172 P bytes and 104 Q bytes for a 2,064-byte source."""
    if len(source) != 2064:
        raise ValueError("ECC source must be 2,064 bytes")
    p = _parity(source, 86, 24, 2, 86)
    q = _parity(source + p, 52, 43, 86, 88)
    return p + q


def _bcd(value, limit):
    return value >> 4 < 10 and value & 15 < 10 and (value >> 4) * 10 + (value & 15) < limit


def verify_sector(sector):
    """Return (mode, reason), where reason is empty only for a verified sector.

    Mode 2 with no XA subheader is outside this verifier and is reported as
    unverified, not as damaged. Every other failure names the first invalid
    field, so callers can distinguish a corrupt sector from an unsupported one.
    """
    if len(sector) != SECTOR:
        return "", "short sector"
    if sector[:12] != SYNC:
        return "", "invalid sync"
    if not (_bcd(sector[12], 100) and _bcd(sector[13], 60) and
            _bcd(sector[14], 75)):
        return "", "invalid BCD sector address"
    mode = sector[15]
    if mode == 1:
        if edc(sector[:2064]) != sector[2064:2068]:
            return "mode1", "EDC mismatch"
        if sector[2068:2076] != bytes(8):
            return "mode1", "nonzero reserved bytes"
        if ecc(sector[12:2076]) != sector[2076:]:
            return "mode1", "P/Q ECC mismatch"
        return "mode1", ""
    if mode != 2:
        return "", "unsupported sector mode"
    if sector[16:20] != sector[20:24]:
        # A plain Mode 2 sector has no XA subheader or form bit. We cannot
        # distinguish that layout from a corrupted XA copy using these bytes.
        return "mode2", "XA subheader unavailable"
    form2 = bool(sector[18] & 0x20)
    if form2:
        if edc(sector[16:2348]) != sector[2348:]:
            return "mode2-form2", "EDC mismatch"
        return "mode2-form2", ""
    if edc(sector[16:2072]) != sector[2072:2076]:
        return "mode2-form1", "EDC mismatch"
    source = bytes(4) + sector[16:2076]
    if ecc(source) != sector[2076:]:
        return "mode2-form1", "P/Q ECC mismatch"
    return "mode2-form1", ""


def verify_image(path):
    """Stream a raw image; return counts and first failure, including short tails."""
    counts = collections.Counter()
    size = os.path.getsize(path)
    if size % SECTOR:
        return {"status": "failed", "counts": {}, "sectors": size // SECTOR,
                "first_bad": size // SECTOR, "reason": "short final sector"}
    with open(path, "rb") as fh:
        for index in range(size // SECTOR):
            mode, reason = verify_sector(fh.read(SECTOR))
            if reason:
                status = "unverifiable" if reason in (
                    "unsupported sector mode", "XA subheader unavailable") else "failed"
                return {"status": status, "counts": dict(counts), "sectors": index + 1,
                        "first_bad": index, "reason": reason}
            counts[mode] += 1
    return {"status": "verified", "counts": dict(counts),
            "sectors": size // SECTOR, "first_bad": None, "reason": ""}
