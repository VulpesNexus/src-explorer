"""
srcsdk.knowledge.mapbinding — does this link map describe THIS image?

A link map is only evidence about the image it was written for. Every other use
of it is an attribution, and an attribution nobody measured is a guess wearing
an address.

**Burnout 3 is the case that forces this module to exist.** It is the only title
in the corpus with no symbol-bearing build — `symtab_bytes` is 0 on both PS2
images — so every Burnout 3 name the project holds comes from one of four link
maps that ship beside the June 8 2004 prototype. `MdebugSource` cross-checks a
map against the compiler's own procedure table before offering a single name;
Burnout 3 has no compiler table, so that check silently degrades to "offer
everything", and `LinkMapSource.card()` then prints the map's address as an
`OBS` row — an observation — for an image that may never have contained it.

What is measured here
---------------------
**Callgraph concordance.** In a linked MIPS image every `jal` target is the
first instruction of a function, by construction of the instruction. So a map
that describes the image must place a symbol on essentially all of them. This
is not a heuristic about what a function looks like — no frame-setup guess, no
padding rule — it is an identity about what `jal` means.

Measured 2026-08-25 over 14 Burnout 3 PS2 executables x 4 maps
(`Reversing/Documentation/harnesses/mapbind/`):

    CEILING   a symbol-bearing control ELF against its own `.symtab`  97.1%
    corpus    best Burnout 3 map x image pair                         10.3%
    FLOOR     an unrelated title's map against the same image          2.3%
    FLOOR     map addresses redrawn in the same range                  0.03%

**and the 10.3% is not spread.** In address order the agreement is a single
unbroken run of 350–489 `jal` targets at the bottom of `.text` and then nothing:
inside the run every target carries a symbol, and past its end the next target
is in no map, on all fourteen images. The run holds the Metrowerks C++ runtime,
the exception machinery, `libc`, and the Sony EE kernel and SDK stubs
(`sceDmaSend`, `ResetEE`, `SetGsCrt`, `_LoadExecPS2`) — the objects a linker
places first and that do not move between builds. The prototype and retail
images are **97.3% byte-identical** across that range.

So the answer is two answers, and both matter:

* **Inside the run, a map symbol is citable.** `jr $ra` lands exactly at the
  map's own `addr + size - 8` on 90.8-92.5% of its functions, against 20.4-24.3%
  for the same test shifted by 16 bytes and 1.0-1.5% for addresses redrawn in
  the same region, where the raw density of `jr $ra` is 1.9-2.1%. That is a
  two-sided per-function check the region passes hundreds of times.
* **Outside it, a map symbol names nothing in this image.** Not "probably
  wrong": measured at chance, on every pair.
  *Refined, 2026-09-25 (SRC-XT-EXH, XC-21):* at the map's own addresses, yes;
  but object-locally, at stated deltas, 7,468 DNAT_200.MAP names are placed on
  DNAT_200.45 (atlas class `b3_ps2_name_carry_v1`, binding table, verified,
  about 0.983 estimated precision). The names are placeable; the addresses
  are not.

What this module refuses to do
------------------------------
It does not decide that a map is right. It reports a region and the numbers
behind it, and it is the caller's job to say so on the page. A caller that wants
one boolean gets `Binding.citable(address)`, and a caller that shows a citation
to a human should show `Binding.caveat(address)` beside it.

Nothing here is Burnout 3-specific in the code. The measurement runs on whatever
image and map it is given, so a build that acquires a debug section later is
measured the same way rather than being special-cased out.

Stdlib-only. No I/O at import time.
"""
import collections
import struct

#: `jr $ra` — the whole instruction word, not a pattern.
JR_RA = 0x03E00008

#: A run shorter than this is not a binding, it is a coincidence. Set from the
#: measurement: the shortest real run in the corpus is 26 targets (`B3INTERN`
#: on the July 2004 family) and the longest accidental agreement anywhere
#: outside a run is 1. Twenty is comfortably between them and is stated here
#: rather than buried in a comparison.
MIN_RUN = 20

Binding = collections.namedtuple(
    "Binding",
    "lo hi run forward forward_total entry_ok entry_total "
    "floor_ok floor_total")


def _forward(symset, targets):
    return sum(1 for t in targets if t in symset)


def _longest_run(symset, targets):
    """The longest run of consecutive in-order targets that all carry a symbol.

    Consecutive *in the image*, not consecutive in the map: the question is
    whether the map covers a contiguous stretch of the image's real functions,
    and a map that names one function in three over the whole image would score
    the same forward percentage while describing nothing.
    """
    ts = sorted(targets)
    best = (0, None, None)
    i = 0
    while i < len(ts):
        if ts[i] not in symset:
            i += 1
            continue
        j = i
        while j < len(ts) and ts[j] in symset:
            j += 1
        if j - i > best[0]:
            best = (j - i, ts[i], ts[j - 1])
        i = j
    return best


def jal_targets(base, blob, lo=None, hi=None):
    """Every distinct `jal` destination inside [lo, hi).

    Scanning words rather than decoding basic blocks means data that happens to
    look like `jal` is counted. That inflates the denominator, so it can only
    make a real map score worse -- the direction an honest denominator should
    err in.
    """
    out = set()
    n = len(blob) - (len(blob) % 4)
    for off in range(0, n, 4):
        w = struct.unpack_from("<I", blob, off)[0]
        if (w >> 26) != 3:
            continue
        pc = base + off
        t = ((pc + 4) & 0xF0000000) | ((w & 0x03FFFFFF) << 2)
        if lo is not None and not (lo <= t < hi):
            continue
        out.add(t)
    return out


def measure(symbols, base, blob, code_lo=None, code_hi=None):
    """Measure `symbols` (address, size, name) against an image.

    Returns a `Binding`, or None when there is no run worth reporting — which
    is itself the answer "this map does not describe this image".
    """
    symset = set(a for a, _s, _n in symbols)
    targets = jal_targets(base, blob, code_lo, code_hi)
    if not targets:
        return None
    run, lo, hi = _longest_run(symset, targets)
    if run < MIN_RUN:
        return Binding(None, None, run, _forward(symset, targets),
                       len(targets), 0, 0, 0, 0)
    ok = tot = fok = ftot = 0
    for a, s, _n in symbols:
        if not (lo <= a <= hi) or s < 8:
            continue
        for shift, hit in ((0, True), (16, False)):
            off = (a + s - 8 + shift) - base
            if off < 0 or off + 4 > len(blob):
                continue
            is_ret = struct.unpack_from("<I", blob, off)[0] == JR_RA
            if hit:
                tot += 1
                ok += is_ret
            else:
                ftot += 1
                fok += is_ret
    return Binding(lo, hi, run, _forward(symset, targets), len(targets),
                   ok, tot, fok, ftot)


def citable(binding, address):
    """Is a map symbol at `address` evidence about this image?"""
    if binding is None or binding.lo is None:
        return False
    return binding.lo <= address <= binding.hi


def pct(n, d):
    return 0.0 if not d else 100.0 * n / d


def summary(binding):
    """One line, with the numbers, for a probe string or a log."""
    if binding is None:
        return "no jal targets in range; the binding was not measured"
    if binding.lo is None:
        return ("this map does not describe this image: %d of %d jal targets "
                "carry a symbol (%.1f%%) and the longest covered run is %d, "
                "under the %d needed to call it a region"
                % (binding.forward, binding.forward_total,
                   pct(binding.forward, binding.forward_total),
                   binding.run, MIN_RUN))
    return ("bound region 0x%08X-0x%08X: %d consecutive jal targets all carry "
            "a symbol, and jr $ra lands at addr+size-8 on %d of %d (%.1f%%) "
            "against %.1f%% for the same test shifted 16 bytes. Outside it, "
            "%d of %d targets (%.1f%%) -- chance."
            % (binding.lo, binding.hi, binding.run, binding.entry_ok,
               binding.entry_total, pct(binding.entry_ok, binding.entry_total),
               pct(binding.floor_ok, binding.floor_total),
               binding.forward - binding.run,
               binding.forward_total - binding.run,
               pct(binding.forward - binding.run,
                   max(binding.forward_total - binding.run, 1))))


def caveat(binding, address):
    """What a page must say beside a citation at `address`, or ''."""
    if binding is None:
        return ("No one has measured whether this link map describes this "
                "image. The address is the map's word about the link it was "
                "written for, and that may not be this one.")
    if citable(binding, address):
        return ""
    if binding.lo is None:
        return ("**This link map does not describe this image.** " +
                summary(binding) + " The name may still be a real function of "
                "some build; the address is not this image's.")
    return ("**This address is outside the region where this map has been "
            "shown to describe this image.** The map covers 0x%08X-0x%08X -- "
            "the toolchain runtime and the Sony SDK, which every build of this "
            "program links identically -- and past that its symbols land on "
            "this image's `jal` targets at chance. Treat the name as a name and "
            "not as an address." % (binding.lo, binding.hi))
