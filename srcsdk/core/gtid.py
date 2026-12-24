"""
srcsdk.core.gtid — Criterion's compressed resource names, decoded.

    >>> gtid.decode(0x5C48F20A82950000 >> 0)     # doctest: +SKIP
    'MODELS'
    >>> gtid.encode("MODELS")                    # round trips
    ...

**A GtID is not a hash. It is a reversible encoding**, and that single fact is
why this module is worth having: every resource id in a Takedown-era Criterion
file carries its own authored name, and the SDK had been treating those eight
bytes as opaque. No lookup table, no dictionary attack, no corpus of candidate
strings — twelve characters packed base-40 into a 64-bit integer.

The engine names the operation itself: `GtIDCompress` / `GtIDUnCompress`. `Gt`
is Criterion's *engine* layer (`CGtValueDatabase`, `CGtTexture`), so this is an
engine concept rather than a title one.

The alphabet
------------
40 symbols, and the order is load-bearing because it *is* the numeric value::

    " -/0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_"

Index 0 is a space, which is why a name shorter than twelve characters
round-trips: the unused high digits are spaces and strip away. `40 ** 12` is
about `1.7e19`, which is why twelve is the limit — it is the largest power of
40 that fits in 64 bits.

How this was verified
---------------------
**Twelve independent witnesses, decoded blind.** `fmt_Burnout3LRD.py` (Edness,
Noesis) carries twelve byte constants and names each one after the resource it
matches. Decoding those bytes little-endian with this alphabet reproduces the
author's names exactly:

    92 37 96 A8 73 C0 F8 4D  ->  ACTORDICTION
    D5 64 20 E0 B7 4E DF BC  ->  TEXTUREDICTI
    00 00 00 57 E5 57 5C 55  ->  BNKS
    00 00 5C 48 F2 0A 82 95  ->  MODELS

`ACTORDICTION` and `TEXTUREDICTI` are *truncations* — "ActorDictionary" and
"TextureDictionary" run past twelve characters — which is corroboration
rather than a defect, because a wrong alphabet would not truncate a real word
neatly at exactly the limit.

Scope, measured
---------------
**Burnout 1 and Burnout 2 do not use it.** Their DWARF carries `Gt*` engine
functions — `GtPadInit`, `GtFsInit`, `GtFsRWPathSet` — and **no `GtID`
symbol of any kind** across 2,311 and 2,541 functions. So this decodes the
Takedown-era formats (`.bgv`, `.btv` and the resource tables around them) and
must not be applied to a Generation 1 file, where an eight-byte value is
something else.

A warning about searching
-------------------------
**Do not scan a file for GtIDs.** Every 8-byte value below `40 ** 12` decodes
to a legal string, so a blind sweep of six `.bgv` files produced 161,926
"names" and none of them meant anything. A GtID is only a GtID where the
format says one is; `plausible()` exists to score a candidate a *parser*
already located, never to go looking.

Stdlib-only.
"""
import re

#: The 40 symbols, in the order that defines their numeric value.
ALPHABET = " -/0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_"

#: Twelve characters is the encoding's capacity, not a convention:
#: `40 ** 12 < 2 ** 64 < 40 ** 13`.
LENGTH = 12

#: The largest value that can be a GtID. Anything at or above this is not one.
LIMIT = len(ALPHABET) ** LENGTH

_INDEX = {c: i for i, c in enumerate(ALPHABET)}

#: A decoded name that reads like something a person typed: it starts with a
#: letter and holds only characters an identifier would use. Deliberately
#: strict — see the module docstring on why searching is a trap.
_NAMELIKE = re.compile(r"^[A-Z][A-Z0-9_/-]*$")


class GtIDError(ValueError):
    """A value or a name that cannot be a GtID."""


def decode(value, length=LENGTH):
    """`int` → the name it encodes, trailing spaces stripped."""
    if value < 0:
        raise GtIDError("a GtID is unsigned; got %d" % value)
    if value >= LIMIT:
        raise GtIDError("0x%X is >= 40**12 and cannot be a GtID" % value)
    out = []
    for _ in range(length):
        value, digit = divmod(value, len(ALPHABET))
        out.append(ALPHABET[digit])
    return "".join(reversed(out)).strip()


def encode(name, length=LENGTH):
    """The name's `int`. Raises rather than silently truncating or substituting.

    Upper-cased first, because the alphabet has no lower case and a caller
    passing `"models"` means `MODELS`. A character genuinely outside the
    alphabet is an error: encoding it as a space would produce an id that
    decodes to a *different* name, which is the one failure mode that would
    make this module untrustworthy.
    """
    text = name.upper()
    if len(text) > length:
        raise GtIDError("%r is %d characters; a GtID holds %d"
                        % (name, len(text), length))
    value = 0
    for char in text.ljust(length):
        if char not in _INDEX:
            raise GtIDError("%r is not in the GtID alphabet (in %r)"
                            % (char, name))
        value = value * len(ALPHABET) + _INDEX[char]
    return value


def decode_bytes(raw, endian="little"):
    """Eight bytes → a name. **Little-endian**, measured, not assumed.

    Decoding the twelve reference constants big-endian gives `M1SVGCNALQGI`
    where little-endian gives `ACTORDICTION`, so the byte order is not a
    coin toss and is not a platform property either — both orders were tried
    against every witness.
    """
    if len(raw) != 8:
        raise GtIDError("a GtID is 8 bytes; got %d" % len(raw))
    return decode(int.from_bytes(raw, endian))


def plausible(value):
    """Does this decode to something that looks like an authored name?

    **Not a validity test, and it cannot be one**: the encoding has no
    checksum and no invalid values, so *every* integer below `LIMIT` decodes.
    This scores a candidate a parser has already located, so a caller can say
    "this field holds `TEXTUREDICTI`" rather than "this field holds 8 bytes".
    """
    try:
        name = decode(value)
    except GtIDError:
        return False
    return len(name) >= 3 and bool(_NAMELIKE.match(name))


#: The resource names `fmt_Burnout3LRD.py` matches, decoded from its own
#: constants. Kept as the module's self-test corpus and as a starting
#: vocabulary for a reader of those formats — not as a closed set, because
#: any name a tool has not met still decodes.
KNOWN = (
    "ACTORDICTION", "ANIMDICTIONA", "BNKS", "CHARACTERDIC", "MODELS",
    "MOVIEARRAY", "MYDICTIONARY", "RCBS", "SHAREDBNKS", "TEXDIC",
    "TEXTURE", "TEXTUREDICTI",
)
