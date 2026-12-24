"""
Providers for the image-level capabilities: executable, memory, small data.

Everything here is derived from the bytes. No provider consults a title id --
the rule from `EXPLORER_ARCHITECTURE.md`: branch on a measured property, never
on which game the bytes came from.
"""
import collections

from ..core import mips
from ..core.capability import Availability, Provider, register


@register
class ExecutableProvider(Provider):
    capability = "executable"

    def probe(self):
        e = self.executable
        if e is None:
            return Availability.absent("no executable loaded")
        return Availability.present(
            toolchain=e.toolchain, format=e.format,
            symbols=len(e.symbols), debug=e.has_debug_info,
            relocations=len(e.relocations))

    def get(self):
        return self.executable


@register
class MemoryImageProvider(Provider):
    """Address space plus the structurally derived code region.

    Deliberately offers no section lookup: shipped PS2 images have no usable
    section table, so anything built on section names works on prototypes and
    fails on the builds players run.
    """

    capability = "memory-image"

    def probe(self):
        e = self.executable
        if e is None:
            return Availability.absent("no executable loaded")
        if not e.load_windows:
            return Availability.absent("image maps no addressed content")
        lo, hi = self.code_region()
        if hi <= lo:
            return Availability.partial(
                "no `jr $ra` found; the image may not be MIPS code",
                windows=len(e.load_windows))
        return Availability.present(windows=len(e.load_windows),
                                    code_bytes=hi - lo)

    # -- the capability ----------------------------------------------------
    def read(self, va, n):
        return self.executable.read(va, n)

    def word(self, va):
        return self.executable.word(va)

    def code_region(self):
        """(entry, structural code end)."""
        e = self.executable
        a, n, _o = e.text_window
        return e.entry, mips.code_limit(e.words(a, a + n), a)

    def function_starts(self):
        e = self.executable
        a, n, _o = e.text_window
        lo, hi = self.code_region()
        return mips.function_starts(e.words(a, a + n), a, lo, hi)


@register
class SmallDataProvider(Provider):
    """`$gp` and the small-data cells it addresses.

    Two independent routes, tried in order:

      1. the CRT entry stub — `lui rX,hi ; addiu rX,rX,lo ; or $gp,rX,$zero`.
         Instruction-for-instruction identical in Burnout 1 Sept 2001 and every
         Burnout 2 build, which is what makes it a toolchain fact rather than a
         title one.
      2. `R_MIPS_GPREL16` relocation consensus, when the image kept them.

    Route 2 is the oracle for route 1: where both are available the provider
    reports their agreement, and disagreement downgrades the result rather than
    being silently resolved.
    """

    capability = "small-data-area"
    R_MIPS_GPREL16 = 7
    R_MIPS_LITERAL = 8

    def probe(self):
        e = self.executable
        if e is None:
            return Availability.absent("no executable loaded")
        gp = self.gp()
        if gp is None:
            return Availability.absent(
                "no `or $gp,rX,$zero` in the entry stub and no GPREL16 "
                "relocations; this image does not use small-data addressing")
        cells = self.cells()
        agree = self._consensus()
        m = dict(gp=gp, cells=len(cells))
        if agree is not None:
            m["reloc_consensus"] = round(agree, 4)
            if agree < 0.9:
                return Availability.partial(
                    "entry-stub $gp agrees with only %.1f%% of GPREL16 "
                    "relocations" % (100.0 * agree), **m)
        if not cells:
            return Availability.partial(
                "$gp resolved but no cells observed", **m)
        return Availability.present(**m)

    # -- the capability ----------------------------------------------------
    def gp(self):
        """`$gp`, from the entry stub, falling back to relocation consensus."""
        v = self._gp_from_entry()
        if v is not None:
            return v
        return self._gp_from_relocs()

    def _gp_from_entry(self):
        e = self.executable
        a, n, _o = e.text_window
        w = e.words(a, min(a + 256, a + n))
        hi = {}
        for x in w:
            o = mips.op(x)
            if o == mips.OP_LUI:
                hi[mips.rt(x)] = mips.imm16(x) << 16
            elif o == mips.OP_ADDIU and mips.rs(x) in hi:
                hi[mips.rt(x)] = hi[mips.rs(x)] + mips.simm16(x)
            elif o == mips.OP_ORI and mips.rs(x) in hi:
                hi[mips.rt(x)] = hi[mips.rs(x)] | mips.imm16(x)
            elif (o == mips.OP_SPECIAL and mips.funct(x) == mips.F_OR
                  and mips.rd(x) == mips.GP):
                return hi.get(mips.rs(x))
        return None

    def _reloc_votes(self):
        e = self.executable
        if not e.relocations or not e.symbols:
            return collections.Counter()
        syms = e.symbols
        votes = collections.Counter()
        for r in e.relocations:
            if r.type != self.R_MIPS_GPREL16 or r.symbol >= len(syms):
                continue
            val = syms[r.symbol].addr
            if not val:
                continue
            w = e.word(r.offset)
            if w is None:
                continue
            votes[val - mips.simm16(w)] += 1
        return votes

    def _gp_from_relocs(self):
        v = self._reloc_votes()
        return v.most_common(1)[0][0] if v else None

    def _consensus(self):
        v = self._reloc_votes()
        if not v:
            return None
        gp = self._gp_from_entry()
        if gp is None:
            gp = v.most_common(1)[0][0]
        return float(v[gp]) / sum(v.values())

    def cells(self):
        """{address: reference count} for every small-data cell code reads."""
        e = self.executable
        gp = self.gp()
        if gp is None:
            return {}
        out = collections.Counter()
        if e.relocations and e.symbols:
            for r in e.relocations:
                if r.type not in (self.R_MIPS_GPREL16, self.R_MIPS_LITERAL):
                    continue
                w = e.word(r.offset)
                if w is not None:
                    out[gp + mips.simm16(w)] += 1
            if out:
                return dict(out)
        # Stripped image: scan for gp-relative memory operands directly.
        a, n, _o = e.text_window
        for x in e.words(a, a + n):
            if mips.op(x) in mips.MEM_OPS and mips.rs(x) == mips.GP:
                out[gp + mips.simm16(x)] += 1
        return dict(out)

    def span(self):
        c = self.cells()
        return (min(c), max(c) + 4) if c else (0, 0)
