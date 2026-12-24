"""srcsdk.core.wavename — how Criterion names a sound that comes in variants.

From Burnout 3 on, a sound's name in a bank has at most twelve characters, the
length of a packed name (`core.gtid`). Where the game picks between several
recordings of one thing, the name is ten characters, filled up with
underscores, and two more that count::

    trafficone23   trafficone, variant 2 of 3
    gear______11   gear, the only one
    BONNIMP_N_1F   BONNIMP_N, variant 1 of 15     (Xbox 360: A is 10, F is 15)

Burnout Revenge's own symbols name the function that reads those two
characters, `CGtSoundUtils::AsciiVariantToInt`, and the ways of choosing,
`ESoundVariantMode`: none, round robin, or random.

**The rule was checked before it was used.** In every distinct bank of
Burnout 3, Revenge, and Dominator, a name that reads this way has all of its
variants, 1 to the last, in the same bank: 3,401 of 3,401 families on PS2 and
Xbox, and 227 of 227 on Xbox 360 [observed 2026-12-23]. `family()` therefore
asks for the whole set and calls anything else a plain name.

The PSP keeps the ten characters and drops the two, so several sounds of a PSP
bank share one name; `numbered()` tells those apart by their order.

Stdlib-only.
"""

_DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
STEM = 10
LENGTH = STEM + 2


def split(name):
    """`(stem, variant, of)` when the name can be read as one of a family,
    else None. Reads one name alone; `family` is the check."""
    name = name or ""
    if len(name) != LENGTH:
        return None
    variant = _DIGITS.find(name[STEM].upper())
    of = _DIGITS.find(name[STEM + 1].upper())
    if not 1 <= variant <= of:
        return None
    return name[:STEM], variant, of


def plain(stem):
    """A stem without the underscores that fill it up."""
    return (stem or "").rstrip("_") or stem


def family(names):
    """One `(text, stem, variant, of)` per name of a bank, in their order.

    `text` is what to show: `trafficone, 2 of 3`, or the name as it is.
    """
    names = list(names)
    seen = {}
    for name in names:
        got = split(name)
        if got:
            seen.setdefault((got[0].casefold(), got[2]), set()).add(got[1])
    out = []
    for name in names:
        got = split(name)
        if got and len(seen[(got[0].casefold(), got[2])]) == got[2]:
            stem, variant, of = got
            stem = plain(stem)
            out.append((stem if of == 1 else "%s, %d of %d"
                        % (stem, variant, of), stem, variant, of))
        else:
            out.append((name or "", name or "", 0, 0))
    return out


def numbered(names):
    """The same rows for names that carry no variant (PSP): where a name comes
    more than once, its sounds are numbered in the bank's order."""
    names = [plain(n) for n in names]
    out, at = [], {}
    for name in names:
        of = names.count(name)
        at[name] = at.get(name, 0) + 1
        out.append((name if of == 1 else "%s, %d of %d"
                    % (name, at[name], of), name, at[name] if of > 1 else 0,
                    of if of > 1 else 0))
    return out
