"""
srcsdk.codecs.d3dxfx — Burnout Revenge Xbox 360 compiled effects
(`graphics/lion*.obj`). Census 2026-10-23: 28 files, four effects (`lion`,
`lionblend`, `lionnorm`, `lionnormblend`) on seven builds. Not Wavefront OBJ.

Big-endian throughout. What is read, and how each part is established:

    +0x00  u32 0xA3D70101 (the file's magic, *observed* on 28 of 28)
    +0x04  u32 the size of what follows the 12-byte header (file size - 12
           on 28 of 28)
    +0x08  u32 an offset (meaning unmeasured)

* **Shaders**: each embedded shader carries a D3D9 constant table in its
  published layout (`D3DXSHADER_CONSTANTTABLE`: size 28, creator offset,
  version token, constant count, constant-info offset, flags, target offset,
  all relative to the table). A table is accepted only when its target
  offset lands on a `vs_x_y`/`ps_x_y` string and its creator offset on the
  compiler's name, so the shader model, the compiler ("Microsoft (R) Xbox 360
  Shader Compiler 2.0.2417.0") and every constant (name, register set,
  register, count) are read, not searched for.
* **Effect names**: the effect's string pool follows the shaders and ends
  with the creator "D3DX9.1 Effect Compiler"; records refer to it by offsets
  from +0x0C.
* **Techniques and passes**: a technique record is `{u32 name, u32 pass
  count, u32 (0 on all; meaning unmeasured), u32 pass array}` whose name and
  every pass name resolve into the pool (*inferred* layout, matching
  D3DX9's technique/pass model). Found: `Lion_Basic`, `Lion_Blend`,
  `Lion_NORM` + `Lion_Debug`, `Lion_NORMBlend` + `Lion_Debug`, one pass each.

Shader microcode is not disassembled (implementation limitation).

Read-only. Stdlib-only.
"""
import re
import struct

from .base import Codec, register
from ..core import outline, provenance
from ..core import spans as spans_mod
from ..core.outline import OutlineNode
from ..validate.framework import Checker
from ..core.counts import counted

MAGIC = b"\xa3\xd7\x01\x01"
REGSETS = {0: "bool", 1: "int4", 2: "float4", 3: "sampler"}
_TARGET = re.compile(rb"([vp]s_\d_\d|[vp]s_\d_sw)\x00")
_STRING = re.compile(rb"[\x20-\x7e]{2,}\x00")

CLAIMS = (
    provenance.Claim(
        "fx.ctab",
        "Embedded shaders carry D3D9 constant tables (size 28, creator, "
        "version, constants, info, flags, target), big-endian.",
        provenance.SUP, ("Revenge X360",),
        "Every target string in the 28 files is the target of exactly one "
        "constant table whose creator offset lands on the compiler string.",
        "python -m unittest srcsdk.tests.test_d3dxfx",
        witnesses=(provenance.OFFICIAL, provenance.REVERSED)),
    provenance.Claim(
        "fx.techniques",
        "Technique records {name, pass count, 0, pass array} referring to "
        "the effect string pool by offsets from +0x0C.",
        provenance.INF, ("Revenge X360",),
        "28 of 28 files: one or two techniques, every name resolving into "
        "the pool.",
        "python -m unittest srcsdk.tests.test_d3dxfx",
        witnesses=(provenance.REVERSED,)),
)


class Shader(object):
    def __init__(self, ctab, model, compiler, version, constants):
        self.ctab = ctab
        self.model = model
        self.compiler = compiler
        self.version = version
        self.constants = constants      # [(name, set, register, count)]


class Effect(object):
    def __init__(self, blob):
        self.blob = blob
        self.content = 0
        self.word8 = 0
        self.shaders = []
        self.techniques = []            # [(offset, name, [pass names])]
        self.pool = {}                  # relative offset -> string
        self.creator = ""


def _u(blob, o):
    return struct.unpack_from(">I", blob, o)[0]


def _cstr(blob, o):
    end = blob.find(b"\0", o, o + 256)
    return blob[o:end].decode("latin-1") if end >= 0 else None


def _ctab_for(blob, target_at):
    """The constant table whose target offset names `target_at`, or None."""
    lo = max(0, target_at - 0x2000)
    for c in range((target_at - 28) & ~3, lo - 1, -4):
        if _u(blob, c) != 28:
            continue
        creator, version, count, info, _flags, target = struct.unpack_from(
            ">6I", blob, c + 4)
        if c + target != target_at:
            continue
        comp = _cstr(blob, c + creator) if c + creator < len(blob) else None
        if not comp or c + info + 20 * count > len(blob):
            continue
        consts = []
        for i in range(count):
            name, rset, reg, rcount, _r, _ti, _dv = struct.unpack_from(
                ">IHHHHII", blob, c + info + 20 * i)
            consts.append((_cstr(blob, c + name), REGSETS.get(rset, rset),
                           reg, rcount))
        return Shader(c, _cstr(blob, target_at), comp, version, consts)
    return None


def parse_fx(blob):
    blob = bytes(blob)
    if blob[:4] != MAGIC:
        raise ValueError("not an Xbox 360 compiled effect: the file begins "
                         "%s, not a3 d7 01 01" % blob[:4].hex(" "))
    if len(blob) < 64:
        raise ValueError("an effect is larger than 64 bytes")
    fx = Effect(blob)
    fx.content, fx.word8 = struct.unpack_from(">II", blob, 4)
    if fx.content != len(blob) - 12:
        raise ValueError("the size word says %d bytes follow the header; %d "
                         "do" % (fx.content, len(blob) - 12))
    for m in _TARGET.finditer(blob):
        sh = _ctab_for(blob, m.start())
        if sh is None:
            raise ValueError("the shader target %r at 0x%x has no constant "
                             "table pointing at it" % (m.group(1),
                                                       m.start()))
        fx.shaders.append(sh)
    for m in _STRING.finditer(blob):
        fx.pool[m.start() - 0xC] = m.group()[:-1].decode("latin-1")
    pos = blob.find(b"D3DX9")
    if pos >= 0:
        fx.creator = _cstr(blob, pos)
    for i in range(12, len(blob) - 16, 4):
        name, n, zero, arr = struct.unpack_from(">4I", blob, i)
        if name not in fx.pool or not 1 <= n <= 32 or zero:
            continue
        if arr + 0xC + 4 > len(blob) or _u(blob, arr + 0xC) not in fx.pool:
            continue
        passes = None
        for stride in (8, 12, 16, 20, 24, 28, 32):
            offs = [arr + 0xC + k * stride for k in range(n)]
            if offs[-1] + 4 <= len(blob) and all(
                    _u(blob, o) in fx.pool for o in offs):
                passes = [fx.pool[_u(blob, o)] for o in offs]
                break
        if passes:
            fx.techniques.append((i, fx.pool[name], passes))
    if not fx.shaders:
        raise ValueError("no embedded shader (no constant table with a "
                         "vs_/ps_ target)")
    return fx


@register
class D3dxEffectCodec(Codec):
    name = "x360fx"
    weak_ext = (".obj",)
    magic = MAGIC
    platform = "x360"
    title = "Compiled effect (Xbox 360, D3DX9)"
    claims = CLAIMS

    def parse(self, blob, ctx=None):
        return parse_fx(blob)

    def validate(self, obj, ctx=None):
        c = Checker("x360fx")
        c.warn(bool(obj.techniques), "NO_TECHNIQUE",
               "no technique record was recognized", "fx.techniques")
        c.count("shaders", len(obj.shaders))
        c.count("techniques", len(obj.techniques))
        c.note("NOT_DISASSEMBLED", "shader microcode is listed, not "
               "disassembled", "fx.ctab")
        return c.done()

    def spans(self, obj, blob, ctx=None):
        led = spans_mod.SpanLedger(len(blob), self.name)
        led.own(0, 12, "fx/header", claim="fx.ctab")
        for i, (off, _n, _p) in enumerate(obj.techniques):
            led.own(off, 16, "fx/technique/%d" % i, grade=provenance.INF,
                    claim="fx.techniques")
        for i, s in enumerate(obj.shaders):
            led.own(s.ctab, 28, "fx/shader/%d/ctab" % i, claim="fx.ctab")
        return led.seal(reason=spans_mod.NOT_MODELLED,
                        owner="fx/(microcode, parameters, annotations)")

    def outline(self, obj, ctx=None):
        root = OutlineNode(
            "Compiled effect (Xbox 360)", kind=outline.CONTAINER, offset=0,
            size=len(obj.blob), claim="fx.ctab",
            detail="%d techniques, %d shaders" % (len(obj.techniques),
                                                  len(obj.shaders)),
            fields=[("creator", obj.creator),
                    ("techniques", ", ".join(t[1] for t in obj.techniques)),
                    ("shader models", ", ".join(s.model
                                                for s in obj.shaders)),
                    ("word at +8 (meaning unmeasured)", "0x%x" % obj.word8)],
            obj=obj)
        tnode = root.add(OutlineNode("techniques", kind=outline.CONTAINER,
                                     grade=provenance.INF,
                                     claim="fx.techniques"))
        for off, name, passes in obj.techniques:
            t = tnode.add(OutlineNode(name, offset=off, size=16,
                                      grade=provenance.INF,
                                      claim="fx.techniques",
                                      detail=counted(len(passes), "pass",
                                                     "passes")))
            for p in passes:
                t.add(OutlineNode(p, grade=provenance.INF,
                                  claim="fx.techniques", detail="pass"))
        snode = root.add(OutlineNode("shaders", kind=outline.CONTAINER,
                                     claim="fx.ctab"))
        for i, s in enumerate(obj.shaders):
            node = snode.add(OutlineNode(
                "%s (shader %d)" % (s.model, i), offset=s.ctab, size=28,
                claim="fx.ctab", detail=s.compiler,
                fields=[("model", s.model), ("compiler", s.compiler),
                        ("version token", "0x%08x" % s.version),
                        ("constants", len(s.constants))]))
            for name, rset, reg, count in s.constants:
                node.add(OutlineNode(name or "(unnamed)", claim="fx.ctab",
                                     detail="%s register %d, count %d"
                                            % (rset, reg, count)))
        return root
