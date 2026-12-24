"""
srcsdk.model.dslzss — the LZSS encoder Legends DS's containers were made with.

`codecs.dscontainer` decodes the two Legends DS containers with classic
Okumura LZSS (a 4,096-byte ring started at 4,078 and filled with 0x20, a flag
byte per eight items read low bit first, 1 for a literal, and a pair of a
12-bit ring position and a 4-bit length less 3). This module is the other
half: Haruhiko Okumura's own encoder (LZSS.C, 1989), ported step for step,
binary search trees and tie-breaking included, so that its output is not
merely a stream that decoder accepts but the stream the game's files hold.

What establishes the variant (measured 2026-11-15, `tests/test_dsfontimport`):
re-encoding what each held `0x12345678` container decodes to gives back its
LZSS stream byte for byte (observed; the counts are in the test). A decoder
is only one witness to an encoder; the byte-identical stream is a second,
and it is what lets a re-encoded file keep every byte the game's tool wrote
when nothing changed. That the console's decoder accepts a stream with an
edited payload is inferred from that, not run.

Written 2026-11-15. Stdlib-only. No file I/O.
"""

N = 4096                 # the ring
F = 18                   # the longest match
THRESHOLD = 2            # a match must be longer than this to be a pair
NIL = N
FILL = 0x20


def encode(data, fill=FILL):
    """Okumura's `Encode()`: `data` as an LZSS stream (bytes)."""
    data = bytes(data)
    text = bytearray(N + F - 1)
    lson = [NIL] * (N + 1)
    rson = [NIL] * (N + 257)
    dad = [NIL] * (N + 1)
    state = [0, 0]                       # match_position, match_length

    def insert(r):
        cmp = 1
        p = N + 1 + text[r]
        rson[r] = lson[r] = NIL
        state[1] = 0
        while True:
            if cmp >= 0:
                if rson[p] != NIL:
                    p = rson[p]
                else:
                    rson[p] = r
                    dad[r] = p
                    return
            else:
                if lson[p] != NIL:
                    p = lson[p]
                else:
                    lson[p] = r
                    dad[r] = p
                    return
            i = 1
            while i < F:
                cmp = text[r + i] - text[p + i]
                if cmp:
                    break
                i += 1
            if i > state[1]:
                state[0] = p
                state[1] = i
                if i >= F:
                    break
        dad[r] = dad[p]
        lson[r] = lson[p]
        rson[r] = rson[p]
        dad[lson[p]] = r
        dad[rson[p]] = r
        if rson[dad[p]] == p:
            rson[dad[p]] = r
        else:
            lson[dad[p]] = r
        dad[p] = NIL

    def delete(p):
        if dad[p] == NIL:
            return
        if rson[p] == NIL:
            q = lson[p]
        elif lson[p] == NIL:
            q = rson[p]
        else:
            q = lson[p]
            if rson[q] != NIL:
                while rson[q] != NIL:
                    q = rson[q]
                rson[dad[q]] = lson[q]
                dad[lson[q]] = dad[q]
                lson[q] = lson[p]
                dad[lson[p]] = q
            rson[q] = rson[p]
            dad[rson[p]] = q
        dad[q] = dad[p]
        if rson[dad[p]] == p:
            rson[dad[p]] = q
        else:
            lson[dad[p]] = q
        dad[p] = NIL

    out = bytearray()
    code = bytearray([0])
    mask = 1
    s, r = 0, N - F
    for i in range(s, r):
        text[i] = fill
    pos = 0
    length = 0
    while length < F and pos < len(data):
        text[r + length] = data[pos]
        pos += 1
        length += 1
    if length == 0:
        return b""
    for i in range(1, F + 1):
        insert(r - i)
    insert(r)
    while length > 0:
        if state[1] > length:
            state[1] = length
        if state[1] <= THRESHOLD:
            state[1] = 1
            code[0] |= mask
            code.append(text[r])
        else:
            code.append(state[0] & 0xFF)
            code.append(((state[0] >> 4) & 0xF0) | (state[1] - (THRESHOLD + 1)))
        mask = (mask << 1) & 0xFF
        if mask == 0:
            out += code
            code = bytearray([0])
            mask = 1
        last = state[1]
        i = 0
        while i < last and pos < len(data):
            c = data[pos]
            pos += 1
            delete(s)
            text[s] = c
            if s < F - 1:
                text[s + N] = c
            s = (s + 1) & (N - 1)
            r = (r + 1) & (N - 1)
            insert(r)
            i += 1
        while i < last:
            i += 1
            delete(s)
            s = (s + 1) & (N - 1)
            r = (r + 1) & (N - 1)
            length -= 1
            if length:
                insert(r)
    if len(code) > 1:
        out += code
    return bytes(out)
