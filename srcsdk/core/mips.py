"""
srcsdk.core.mips — the minimum MIPS decode the structural providers need.

Architecture-level, not title-level and not toolchain-level: every fact encoded
here is true of any MIPS32/R5900 executable. It is deliberately tiny — the full
disassembler lives in `Software/retail/mipsr5900.py` and serves the offline
correlation tooling; the Explorer only needs to recognize a handful of shapes.

Stdlib-only.
"""

OP_SPECIAL, OP_J, OP_JAL, OP_BEQ, OP_BNE = 0, 2, 3, 4, 5
OP_ADDI, OP_ADDIU, OP_SLTI, OP_SLTIU = 8, 9, 10, 11
OP_ANDI, OP_ORI, OP_XORI, OP_LUI = 12, 13, 14, 15
F_JR, F_JALR, F_ADDU, F_DADDU, F_OR = 8, 9, 0x21, 0x2D, 0x25

LOADS = frozenset([32, 33, 34, 35, 36, 37, 38, 39, 49, 55, 30])
STORES = frozenset([40, 41, 42, 43, 46, 57, 63, 31])
MEM_OPS = LOADS | STORES
#: width in bytes of the datum a memory opcode moves
WIDTH = {32: 1, 36: 1, 40: 1, 41: 2, 33: 2, 37: 2, 35: 4, 39: 4, 43: 4,
         49: 4, 57: 4, 34: 4, 38: 4, 42: 4, 46: 4, 55: 8, 63: 8, 30: 16, 31: 16}

GP = 28
RA = 31
SP = 29


def op(w):
    return (w >> 26) & 0x3F


def rs(w):
    return (w >> 21) & 0x1F


def rt(w):
    return (w >> 16) & 0x1F


def rd(w):
    return (w >> 11) & 0x1F


def funct(w):
    return w & 0x3F


def imm16(w):
    return w & 0xFFFF


def simm16(w):
    v = w & 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def jtarget(w, pc):
    """Absolute target of a `j`/`jal` at `pc`."""
    return ((pc + 4) & 0xF0000000) | ((w & 0x03FFFFFF) << 2)


def is_jr_ra(w):
    """`jr $ra` — the universal MIPS return."""
    return op(w) == OP_SPECIAL and funct(w) == F_JR and rs(w) == RA


def is_branch(w):
    o = op(w)
    return o in (OP_BEQ, OP_BNE, 6, 7, 20, 21, 22, 23) or o == 1


def code_limit(words, base):
    """Structural end of code: last `jr $ra`, plus its delay slot.

    Exact on every Criterion PS2 image tested — Burnout 2 Aug 5
    (`0x00319730`) and Burnout 1 Sept 2001 (`0x00327BD4`) both match their
    symbol tables to the byte. Needed because shipped images have no usable
    section table to ask.
    """
    last = -1
    for i, w in enumerate(words):
        if is_jr_ra(w):
            last = i
    return base + 4 * last + 8 if last >= 0 else base


def call_targets(words, base, lo=None, hi=None):
    """Every `jal` destination inside [lo, hi)."""
    out = set()
    for i, w in enumerate(words):
        if op(w) != OP_JAL:
            continue
        t = jtarget(w, base + 4 * i)
        if (lo is None or t >= lo) and (hi is None or t < hi):
            out.add(t)
    return out


def function_starts(words, base, lo, hi):
    """Function entry points, from two independent architecture facts.

    A `jal` names an entry; and the word after a `jr $ra` plus its delay slot
    (skipping alignment padding) begins the next one. Measured at 97.0 % recall
    on Burnout 2 and 97.9 % on Burnout 1, with no toolchain knowledge.
    """
    starts = call_targets(words, base, lo, hi)
    starts.add(lo)
    i, end = (lo - base) // 4, (hi - base) // 4
    n = len(words)
    end = min(end, n)
    while i < end - 2:
        if is_jr_ra(words[i]):
            j = i + 2
            while j < end and words[j] == 0:
                j += 1
            if j < end:
                starts.add(base + 4 * j)
            i = j
            continue
        i += 1
    return starts
