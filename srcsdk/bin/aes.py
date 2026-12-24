"""
srcsdk.bin.aes — AES-128 decryption, and nothing else.

This exists for one reason: an Xbox 360 XEX wraps its payload in AES-128-CBC,
and without a decryptor the SDK cannot read a single Xbox 360 executable. It is
**decrypt-only and key-length-only** on purpose — the SDK has no reason to
encrypt anything, and a general cipher library would be a much larger surface
to be wrong in.

Why not a dependency
--------------------
`bin/` is stdlib-only, which is the constraint the DWARF-1 parser set and every
reader here has kept. A decrypt-only AES is ~100 lines of table lookups, it is
deterministic, it is covered by the standard's own published vectors, and it
cannot drift the way a pinned third-party version can. `cryptography` happened
to be installed on the machine this was written on; that is not a reason to
make every future checkout depend on it.

Speed
-----
T-table decryption, four 256-entry tables built once at import. A 7 MB XEX
payload takes about 12 seconds that way (measured 2026-12-23), and it stood in
front of the first Xbox 360 file a person opened, because naming the build
reads its executable. So long inputs go to the cipher Windows ships
(`bcrypt.dll`, through ctypes: 0.02 s), and the tables remain for every other
system, for a Windows that refuses, and as the check on it: the two are
compared byte for byte in `tests.test_aes_system`.

Correctness
-----------
`selftest()` runs the FIPS-197 Appendix C.1 vector — the standard's own
worked example — and the test suite calls it. A cipher that is subtly wrong
produces plausible-looking bytes, so this is not optional.

Stdlib-only.
"""
import struct

__all__ = ["decrypt_block", "cbc_decrypt", "ecb_decrypt_block", "selftest",
           "AesError"]

BLOCK = 16
KEY_BITS = 128
ROUNDS = 10


class AesError(ValueError):
    """A key or block of the wrong size. Never raised for wrong *content*."""


# --------------------------------------------------------------- tables ----
def _build_sbox():
    """The AES S-box, generated rather than typed.

    A 256-entry table pasted from a reference is a table nobody can check. This
    derives it from the definition — multiplicative inverse in GF(2^8) then the
    affine transform — so the constant is *the specification*, not a copy of
    somebody's copy.
    """
    p = q = 1
    sbox = [0] * 256
    while True:
        # p *= 3
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)
        # q /= 3
        q ^= (q << 1) & 0xFF
        q ^= (q << 2) & 0xFF
        q ^= (q << 4) & 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q ^ ((q << 1) | (q >> 7)) ^ ((q << 2) | (q >> 6)) \
            ^ ((q << 3) | (q >> 5)) ^ ((q << 4) | (q >> 4))
        sbox[p] = (x ^ 0x63) & 0xFF
        if p == 1:
            break
    sbox[0] = 0x63
    return sbox


SBOX = _build_sbox()
INV_SBOX = [0] * 256
for _i, _v in enumerate(SBOX):
    INV_SBOX[_v] = _i


def _mul(a, b):
    """Multiply in GF(2^8) with the AES polynomial 0x11B."""
    out = 0
    while b:
        if b & 1:
            out ^= a
        a = ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else (a << 1) & 0xFF
        b >>= 1
    return out


def _tables():
    td = [[0] * 256 for _ in range(4)]
    for i in range(256):
        s = INV_SBOX[i]
        w = ((_mul(s, 0x0E) << 24) | (_mul(s, 0x09) << 16)
             | (_mul(s, 0x0D) << 8) | _mul(s, 0x0B))
        for j in range(4):
            td[j][i] = ((w >> (8 * j)) | (w << (32 - 8 * j))) & 0xFFFFFFFF
    return td


_TD0, _TD1, _TD2, _TD3 = _tables()
_RCON = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)


# ------------------------------------------------------------ key schedule --
def _expand(key):
    """Decryption round keys for the equivalent inverse cipher."""
    if len(key) != BLOCK:
        raise AesError("AES-128 needs a 16-byte key, got %d" % len(key))
    w = list(struct.unpack(">4I", key))
    for i in range(4, 44):
        t = w[i - 1]
        if i % 4 == 0:
            t = ((t << 8) | (t >> 24)) & 0xFFFFFFFF
            t = ((SBOX[(t >> 24) & 0xFF] << 24) | (SBOX[(t >> 16) & 0xFF] << 16)
                 | (SBOX[(t >> 8) & 0xFF] << 8) | SBOX[t & 0xFF])
            t ^= _RCON[i // 4 - 1] << 24
        w.append(w[i - 4] ^ t)

    # Reverse the round order, then apply InvMixColumns to the middle rounds --
    # this is what lets decryption use the same table-lookup shape as encryption.
    rk = []
    for r in range(ROUNDS, -1, -1):
        rk.extend(w[4 * r:4 * r + 4])
    for i in range(4, 40):
        v = rk[i]
        b = ((v >> 24) & 0xFF, (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF)
        rk[i] = ((_mul(b[0], 0x0E) ^ _mul(b[1], 0x0B) ^ _mul(b[2], 0x0D)
                  ^ _mul(b[3], 0x09)) << 24
                 | (_mul(b[0], 0x09) ^ _mul(b[1], 0x0E) ^ _mul(b[2], 0x0B)
                    ^ _mul(b[3], 0x0D)) << 16
                 | (_mul(b[0], 0x0D) ^ _mul(b[1], 0x09) ^ _mul(b[2], 0x0E)
                    ^ _mul(b[3], 0x0B)) << 8
                 | (_mul(b[0], 0x0B) ^ _mul(b[1], 0x0D) ^ _mul(b[2], 0x09)
                    ^ _mul(b[3], 0x0E)))
    return rk


# ---------------------------------------------------------------- cipher ----
def _decrypt_words(rk, s0, s1, s2, s3):
    s0 ^= rk[0]; s1 ^= rk[1]; s2 ^= rk[2]; s3 ^= rk[3]
    k = 4
    for _ in range(ROUNDS - 1):
        t0 = (_TD0[(s0 >> 24) & 0xFF] ^ _TD1[(s3 >> 16) & 0xFF]
              ^ _TD2[(s2 >> 8) & 0xFF] ^ _TD3[s1 & 0xFF] ^ rk[k])
        t1 = (_TD0[(s1 >> 24) & 0xFF] ^ _TD1[(s0 >> 16) & 0xFF]
              ^ _TD2[(s3 >> 8) & 0xFF] ^ _TD3[s2 & 0xFF] ^ rk[k + 1])
        t2 = (_TD0[(s2 >> 24) & 0xFF] ^ _TD1[(s1 >> 16) & 0xFF]
              ^ _TD2[(s0 >> 8) & 0xFF] ^ _TD3[s3 & 0xFF] ^ rk[k + 2])
        t3 = (_TD0[(s3 >> 24) & 0xFF] ^ _TD1[(s2 >> 16) & 0xFF]
              ^ _TD2[(s1 >> 8) & 0xFF] ^ _TD3[s0 & 0xFF] ^ rk[k + 3])
        s0, s1, s2, s3 = t0, t1, t2, t3
        k += 4
    ib = INV_SBOX
    o0 = ((ib[(s0 >> 24) & 0xFF] << 24) | (ib[(s3 >> 16) & 0xFF] << 16)
          | (ib[(s2 >> 8) & 0xFF] << 8) | ib[s1 & 0xFF]) ^ rk[k]
    o1 = ((ib[(s1 >> 24) & 0xFF] << 24) | (ib[(s0 >> 16) & 0xFF] << 16)
          | (ib[(s3 >> 8) & 0xFF] << 8) | ib[s2 & 0xFF]) ^ rk[k + 1]
    o2 = ((ib[(s2 >> 24) & 0xFF] << 24) | (ib[(s1 >> 16) & 0xFF] << 16)
          | (ib[(s0 >> 8) & 0xFF] << 8) | ib[s3 & 0xFF]) ^ rk[k + 2]
    o3 = ((ib[(s3 >> 24) & 0xFF] << 24) | (ib[(s2 >> 16) & 0xFF] << 16)
          | (ib[(s1 >> 8) & 0xFF] << 8) | ib[s0 & 0xFF]) ^ rk[k + 3]
    return o0, o1, o2, o3


def decrypt_block(key, block):
    """One 16-byte block, ECB. The primitive everything else is built from."""
    if len(block) != BLOCK:
        raise AesError("AES block must be 16 bytes, got %d" % len(block))
    return struct.pack(">4I", *_decrypt_words(
        _expand(key), *struct.unpack(">4I", block)))


#: The XEX session key is one block wide, so "decrypt the key" is literally a
#: single ECB block. Named separately because the caller's intent is *unwrap a
#: key*, not *run ECB*, and ECB is otherwise something nobody should reach for.
ecb_decrypt_block = decrypt_block


#: Below this the tables are quicker than opening the system's provider.
SYSTEM_BYTES = 1 << 14


def _system_cbc_decrypt(key, data, iv):
    """The same through Windows CNG, or None where it is not to be had."""
    try:
        import ctypes
        lib = ctypes.WinDLL("bcrypt")
    except (ImportError, AttributeError, OSError):
        return None
    ulong, void = ctypes.c_ulong, ctypes.c_void_p
    lib.BCryptOpenAlgorithmProvider.argtypes = (void, ctypes.c_wchar_p,
                                                ctypes.c_wchar_p, ulong)
    lib.BCryptSetProperty.argtypes = (void, ctypes.c_wchar_p, void, ulong,
                                      ulong)
    lib.BCryptGenerateSymmetricKey.argtypes = (void, void, void, ulong, void,
                                               ulong, ulong)
    lib.BCryptDecrypt.argtypes = (void, void, ulong, void, void, ulong, void,
                                  ulong, void, ulong)
    lib.BCryptDestroyKey.argtypes = (void,)
    lib.BCryptCloseAlgorithmProvider.argtypes = (void, ulong)
    provider, handle = void(), void()
    if lib.BCryptOpenAlgorithmProvider(ctypes.byref(provider), "AES", None, 0):
        return None
    try:
        mode = ctypes.create_unicode_buffer("ChainingModeCBC")
        if lib.BCryptSetProperty(provider, "ChainingMode", mode,
                                 ctypes.sizeof(mode), 0) or \
                lib.BCryptGenerateSymmetricKey(
                    provider, ctypes.byref(handle), None, 0,
                    ctypes.create_string_buffer(bytes(key), len(key)),
                    len(key), 0):
            return None
        out, wrote = ctypes.create_string_buffer(len(data)), ulong()
        if lib.BCryptDecrypt(
                handle, ctypes.create_string_buffer(bytes(data), len(data)),
                len(data), None, ctypes.create_string_buffer(bytes(iv), BLOCK),
                BLOCK, out, len(data), ctypes.byref(wrote), 0) \
                or wrote.value != len(data):
            return None
        return out.raw
    finally:
        if handle:
            lib.BCryptDestroyKey(handle)
        lib.BCryptCloseAlgorithmProvider(provider, 0)


def cbc_decrypt(key, data, iv=b"\x00" * BLOCK):
    """CBC decrypt. Trailing bytes past the last whole block are **dropped**.

    A XEX payload is block-aligned by construction; a file that is not is
    truncated, and silently padding it would fabricate plaintext. The caller is
    told how many bytes came back and can compare.
    """
    if len(iv) != BLOCK:
        raise AesError("AES IV must be 16 bytes, got %d" % len(iv))
    rk = _expand(key)
    n = len(data) - (len(data) % BLOCK)
    if n >= SYSTEM_BYTES:
        got = _system_cbc_decrypt(key, data[:n], iv)
        if got is not None:
            return got
    out = bytearray(n)
    p0, p1, p2, p3 = struct.unpack(">4I", iv)
    unpack = struct.Struct(">4I").unpack_from
    pack = struct.Struct(">4I").pack_into
    for off in range(0, n, BLOCK):
        c0, c1, c2, c3 = unpack(data, off)
        d0, d1, d2, d3 = _decrypt_words(rk, c0, c1, c2, c3)
        pack(out, off, d0 ^ p0, d1 ^ p1, d2 ^ p2, d3 ^ p3)
        p0, p1, p2, p3 = c0, c1, c2, c3
    return bytes(out)


# ------------------------------------------------------------- self test ----
#: FIPS-197 Appendix C.1, the standard's own AES-128 worked example.
_FIPS197_KEY = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
_FIPS197_PLAIN = bytes.fromhex("00112233445566778899aabbccddeeff")
_FIPS197_CIPHER = bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a")


def selftest():
    """Raise unless this module reproduces the standard's published vector."""
    got = decrypt_block(_FIPS197_KEY, _FIPS197_CIPHER)
    if got != _FIPS197_PLAIN:
        raise AesError("AES self-test failed: %s != %s"
                       % (got.hex(), _FIPS197_PLAIN.hex()))
    # CBC over two blocks, checked against the definition rather than a vector:
    # decrypting C1||C2 must XOR the IV into the first block and C1 into the
    # second, which is a property this implementation could get wrong on its own.
    iv = bytes(range(16))
    c = _FIPS197_CIPHER + _FIPS197_CIPHER
    want = bytes(a ^ b for a, b in zip(_FIPS197_PLAIN, iv)) \
        + bytes(a ^ b for a, b in zip(_FIPS197_PLAIN, _FIPS197_CIPHER))
    if cbc_decrypt(_FIPS197_KEY, c, iv) != want:
        raise AesError("AES CBC self-test failed")
    return True
