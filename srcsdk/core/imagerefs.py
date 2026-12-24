"""
srcsdk.core.imagerefs — what an executable's own bytes say about everything else.

Two services, both derived from the image and nothing else.

**`strings(exe)`** — every printable run in the loaded windows, with the virtual
address it lives at. Architecture-independent: it is just bytes.

**`xrefs(exe)`** — `{address: [pc]}`, which code materializes which address.
MIPS only, and it says so. On MIPS an absolute address is built from a pair:

    lui   $v0, 0x0035          hi[$v0] = 0x00350000
    addiu $v0, $v0, 0x1A40     -> 0x00351A40

`providers/image.py` has run exactly this loop since the small-data work — over
the **first 256 words**, to recover `$gp`, and then over the whole text window
but only for `$gp`-relative operands. The idiom, the decoder and the loop were
all already written. Widening them to absolute targets is what turns
*"the executable contains asset names"* — which the project has known and
documented — into *"this function loads that asset"*, computable rather than
transcribed.

Honest limits, because a reference table that overstates itself is worse than
none:

* **The register file is tracked linearly, not per basic block.** A `lui` whose
  matching `addiu` sits after a branch is still paired; one whose register is
  clobbered by a path this scan cannot see may pair wrongly. In practice the
  compiler emits the pair adjacently and the corpus bears that out, but a hit is
  evidence, not proof, and `Xref.confidence` says which shape produced it.
* **A pair is not a call.** `lui`/`addiu` materializes an address; whether the
  code then loads from it, stores to it or passes it as an argument is not
  decided here.
* **No relocation is consulted.** A fully linked image has none to consult; that
  is the case this exists for.

Stdlib-only.
"""
import collections
import re

from . import mips

#: The shortest printable run worth recording. Four is the shortest asset
#: extension plus a dot, and shorter runs are overwhelmingly noise: at three the
#: Aug 5 image yields six times as many strings and no additional asset name.
MIN_STRING = 4

#: How an address reference was recognized, weakest last.
PAIR = "lui+addiu"          # an address materialized into a register
PAIR_MEM = "lui+load"       # an address used directly as a memory operand

_PRINTABLE = re.compile(rb"[\x20-\x7e]{%d,}" % MIN_STRING)

Str = collections.namedtuple("Str", "addr text")
Xref = collections.namedtuple("Xref", "addr pc confidence")


def _windows(exe):
    """`[(va, size, file_offset)]` for every loaded window. Never raises."""
    try:
        wins = list(exe.load_windows or ())
    except Exception:                                       # noqa: BLE001
        wins = []
    if wins:
        return wins
    try:
        return [exe.text_window]
    except Exception:                                       # noqa: BLE001
        return []


def strings(exe, min_length=MIN_STRING, limit=200000):
    """Every printable run in the image, as `[Str]`, ascending by address.

    Deduplicated by address, not by text: the same literal appearing twice is
    two strings and two potential reference sites.
    """
    out = []
    for win in _windows(exe):
        try:
            va, size, _off = win
        except Exception:                                   # noqa: BLE001
            continue
        try:
            blob = exe.read(va, size)
        except Exception:                                   # noqa: BLE001
            blob = b""
        if not blob:
            continue
        for m in _PRINTABLE.finditer(blob):
            text = m.group(0)
            if len(text) < min_length:
                continue
            out.append(Str(va + m.start(), text.decode("latin1")))
            if len(out) >= limit:
                return out
    out.sort(key=lambda s: s.addr)
    return out


def is_mips(exe):
    """Whether the address scan applies to this image.

    Asked of the executable rather than of a platform name, for the reason the
    codecs probe their own bytes: a container states its machine and a caller's
    guess about which console it holds is a second copy of a fact.
    """
    machine = getattr(exe, "machine", None)
    if machine is not None:
        return machine in (8, "mips", "MIPS")          # EM_MIPS
    fmt = (getattr(exe, "format", "") or "").upper()
    return fmt == "ELF"


def xrefs(exe, limit=400000):
    """`{address: [Xref]}` — which code materializes which address.

    Returns an empty mapping, not an error, on an image whose architecture this
    does not decode. A caller must be able to ask without first knowing.
    """
    if not is_mips(exe):
        return {}
    try:
        base, size, _off = exe.text_window
    except Exception:                                       # noqa: BLE001
        return {}
    try:
        words = exe.words(base, base + size)
    except Exception:                                       # noqa: BLE001
        return {}

    out = collections.defaultdict(list)
    hi = {}
    n = 0
    for i, w in enumerate(words):
        pc = base + i * 4
        o = mips.op(w)
        if o == mips.OP_LUI:
            hi[mips.rt(w)] = mips.imm16(w) << 16
            continue
        src = mips.rs(w)
        if src not in hi:
            # A register written by anything else no longer holds a known high
            # half. Forgetting it is what keeps a stale `lui` from pairing with
            # an unrelated instruction forty words later.
            _forget(hi, w, o)
            continue
        if o in (mips.OP_ADDIU, mips.OP_ORI):
            addr = hi[src] + (mips.simm16(w) if o == mips.OP_ADDIU
                              else mips.imm16(w))
            out[addr & 0xFFFFFFFF].append(Xref(addr, pc, PAIR))
            hi[mips.rt(w)] = addr
            n += 1
        elif o in mips.MEM_OPS:
            addr = hi[src] + mips.simm16(w)
            out[addr & 0xFFFFFFFF].append(Xref(addr, pc, PAIR_MEM))
            n += 1
        else:
            _forget(hi, w, o)
        if n >= limit:
            break
    return dict(out)


def _forget(hi, w, o):
    """Drop the tracked high half of any register this instruction writes."""
    if o == mips.OP_SPECIAL:
        hi.pop(mips.rd(w), None)
    elif o in (mips.OP_ADDI, mips.OP_ADDIU, mips.OP_SLTI, mips.OP_SLTIU,
               mips.OP_ANDI, mips.OP_ORI, mips.OP_XORI) or o in mips.LOADS:
        hi.pop(mips.rt(w), None)


class SymbolMap(object):
    """Address → the function containing it, from the image's own symbols.

    Absent symbols this answers None for everything, which is the correct
    answer for a stripped retail image and is why callers must treat the
    function side of a reference as optional.
    """

    #: The reader may hand back either the ELF constant or its decoded name.
    #: Accepting both is not defensiveness: `Symbol.type` is a *string* in this
    #: SDK ('FUNC'), and a scan written against STT_FUNC = 2 silently matched
    #: nothing and reported "no function symbols" on an image carrying 4,067.
    FUNC = (2, "FUNC", "STT_FUNC")

    def __init__(self, exe):
        self._spans = []
        try:
            syms = exe.symbols
        except Exception:                                   # noqa: BLE001
            syms = ()
        for s in syms:
            if getattr(s, "type", None) not in self.FUNC:
                continue
            addr, size = getattr(s, "addr", 0), getattr(s, "size", 0)
            if not addr:
                continue
            self._spans.append((addr, addr + (size or 4), s.name))
        self._spans.sort()

    def __len__(self):
        return len(self._spans)

    def at(self, addr):
        """The name of the function containing `addr`, or None."""
        import bisect
        i = bisect.bisect_right(self._spans, (addr, float("inf"), "")) - 1
        if i < 0:
            return None
        lo, hi, name = self._spans[i]
        return name if lo <= addr < hi else None
