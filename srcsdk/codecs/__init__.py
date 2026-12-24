"""
srcsdk.codecs — one Codec per asset format (L1).

Import a codec module to register it. The registry maps extension/magic to a
Codec so tools (SRC Explorer) can identify any file without hardcoding a
type table. Every codec pairs parse() with build() and is gated by a round-trip
test in srcsdk.validate before its build() is trusted.
"""
from .base import (  # noqa: F401
    Codec, CodecResolver, Context, NotAuthored, RangeMembers, register,
    registry, identify, get_codec)

# Import concrete codecs so they self-register on `import srcsdk.codecs`.
from . import iso9660   # noqa: F401,E402  container   (T0)
from . import rwstream  # noqa: F401,E402  .rws/.dff   (RenderWare stream)
from . import texdict
from . import txd   # noqa: F401,E402  .dic        (texture dictionary, G1)
from . import rcx       # noqa: F401,E402  .rcx        (car model, T20a)
from . import bgd       # noqa: F401,E402  .bgd        (track data, T20b)
from . import psw       # noqa: F401,E402  .psw/.p2w   (streamed world, T31)
from . import bsm       # noqa: F401,E402  .bsm        (engine sound model, T92)
from . import pss       # noqa: F401,E402  .pss        (static world, T31)
from . import pcf
from . import png       # noqa: F401,E402  .png        (source art raster)
from . import icn       # noqa: F401,E402  .ico/.icn   (PS2 memory-card icon)
from . import rwaudiobank  # noqa: F401,E402  .hwd/.lwd (vehicle wave bank)
from . import sgd       # noqa: F401,E402  .sgd        (game data, SGDVER)
from . import sid       # noqa: F401,E402  .sid        (symbol table for .sgd)
from . import bgv       # noqa: F401,E402  .bgv/.btv   (vehicle container, B3+)
from . import bcd       # noqa: F401,E402  .bcd        (replay camera data)
from . import m2v       # noqa: F401,E402  .m2v        (MPEG-2 video stream)
from . import mpegps    # noqa: F401,E402  .pss/.mpg   (MPEG program stream)
from . import psmf      # noqa: F401,E402  .pmf        (PSP movie, PSMF)
from . import xmv       # noqa: F401,E402  .xmv        (Xbox video container)
from . import mvi       # noqa: F401,E402  .mvi        (DS video, 4X 4XM)
from . import ivs       # noqa: F401,E402  .ivs        (PS2 streamed audio, T192)
from . import tra       # noqa: F401,E402  .tra        (traffic model library)
# Before the Gen 2 track codecs: content-only identification takes the first
# claim, and `gen2streamed`/`gen2static` accept 21 Dominator and Legends
# vehicle lists by content (measured 2026-10-23).
from . import gen3tables    # noqa: F401,E402  VDB, VLIST, TLIST, STAGEHED, PRGDATA, strings
from . import gen2static    # noqa: F401,E402  STATIC.DAT   (Gen 2 resident track)
from . import gen2streamed  # noqa: F401,E402  STREAMED.DAT (Gen 2 streamed track)
from . import gen2props     # noqa: F401,E402  PROPINST.DAT (Gen 2 track props)
from . import gen2enviro    # noqa: F401,E402  ENVIRO.DAT   (Gen 2 environment)
# Standard and foreign formats (redesign 2026-10-23; the format census's
# hex-only groups). After everything above, so they lose any tie.
from . import vag        # noqa: F401,E402  .vag        (PS2 SPU2 ADPCM, headerless / VAGp)
from . import ulaw       # noqa: F401,E402  .ulw        (G.711 mu-law, B1 GameCube)
from . import pcmraw     # noqa: F401,E402  .raw        (B1 Xbox PCM16 sound effects)
from . import riff       # noqa: F401,E402  .wav/.at3/.mus (RIFF/WAVE; PCM decoded)
from . import eabig      # noqa: F401,E402  .big        (EA BIGF archive)
from . import sfo        # noqa: F401,E402  PARAM.SFO   (PSF table)
from . import pbp        # noqa: F401,E402  .pbp / upload.dat (PSP PBP)
from . import ps2iconsys  # noqa: F401,E402  icon.sys   (PS2 save descriptor)
from . import dds        # noqa: F401,E402  .dds        (DirectDraw surface)
from . import xwb        # noqa: F401,E402  .xwb        (XACT wave bank, Xbox)
from . import xwbx360    # noqa: F401,E402  .hwb/.xwb   (XACT wave bank, Xbox 360; XMA via FFmpeg)
from . import asf        # noqa: F401,E402  .wma/.xmv   (ASF: WMA audio, WMV3 video)
from . import iec61937   # noqa: F401,E402  .ac3        (AC-3 in IEC 61937 bursts)
from . import ginsu      # noqa: F401,E402  .gin        (Ginsu granular engine sound, X360)
from . import gcbanner   # noqa: F401,E402  .bnr        (GameCube banner)
from . import dsbanner   # noqa: F401,E402  /cartridge/banner.bin (DS banner)
from . import ttf        # noqa: F401,E402  .ttf/.otf   (TrueType font)
from . import jpeg       # noqa: F401,E402  JPEG, by signature
# Sound banks and the remaining sound formats (P2, 2026-10-23).
from . import pspbnk      # noqa: F401,E402  .hdt/.ldt/.sdt (EA BNKl, PSP)
from . import pspwave     # noqa: F401,E402  .swd/.hwm/.swm (+ Legends .hwd/.lwd via rwaudiobank)
from . import sonyspu     # noqa: F401,E402  .hd/.bd (Sony SPU bank)
from . import b1sfxbank   # noqa: F401,E402  .gcb/.iop (Burnout 1 sound banks; chosen over P6's iopmanifest)
from . import dssdat      # noqa: F401,E402  .dsxe (DS SDAT)
from . import xomsound    # noqa: F401,E402  .sbk/.sbr (Lemmings, Legends PSP demo)
from . import mercurymsc  # noqa: F401,E402  .msc (Mercury, Legends PSP demo)
from . import xactsb      # noqa: F401,E402  .xsb (XACT sound bank, B2 Xbox)
# Front end, fonts and images (P4).
from . import aptpack      # noqa: F401,E402  @y0& front-end packs (+ aptmovie)
from . import loadscrn     # noqa: F401,E402  LOADSCRN.BIN loading-screen packs
from . import bitmapfont   # noqa: F401,E402  critfont, domfont, b1font, fntm, dspag, pfr
from . import loch         # noqa: F401,E402  .loc LOCH
from . import textindex    # noqa: F401,E402  string.idx, .ast
from . import codepage     # noqa: F401,E402  JIS2UCS/UCS2JIS
from . import bumpmap      # noqa: F401,E402  .bum
from . import rawrgb       # noqa: F401,E402  NETGUI .rgb
from . import gctpl        # noqa: F401,E402  .tpl
from . import tiff         # noqa: F401,E402  .tif
from . import netgui       # noqa: F401,E402  NETGUI .pf
from . import fepackage    # noqa: F401,E402  B2 FRONTEND.PS2 / frontend.gcn / global.grd
from . import d3dxfx       # noqa: F401,E402  X360 graphics/*.obj
from . import demodisc     # noqa: F401,E402  SCEE_DD .ddp/.dd2
# Gen 2/3 track-side extras (P5a).
from . import hsmlsm       # noqa: F401,E402  .hsm/.lsm
from . import kfs          # noqa: F401,E402  .kfs
from . import streetdb     # noqa: F401,E402  Revenge STREET .db
# Burnout 1/2 track files and recordings (P5b).
from . import inputreplay  # noqa: F401,E402  .dat  (B1/B2 input replays, lesson intros)
from . import b1ghost      # noqa: F401,E402  Ghost.dat (B1 Xbox ghost path)
from . import b1xbox       # noqa: F401,E402  .xbw/.hit (B1 Xbox world, collision)
from . import b1tables     # noqa: F401,E402  .sth .crs .eds .tag .rle .pgs
from . import b1stream     # noqa: F401,E402  .sri .si2 .helpsri .sr2
from . import authblob     # noqa: F401,E402  NETWORK/AUTH_*.DAT
# Containers, system, DS, foreign (P6). `iopmanifest` is not registered:
# `b1sfxbank` reads the same `.iop/.gcb` with the stronger evidence.
from . import dscontainer  # noqa: F401,E402
from . import dsdata       # noqa: F401,E402
from . import ioprp        # noqa: F401,E402
from . import pspmodule    # noqa: F401,E402
from . import arena        # noqa: F401,E402
from . import consolesys   # noqa: F401,E402
from . import afs          # noqa: F401,E402
from . import xboxdsp      # noqa: F401,E402  Xbox DirectSound effect images
from . import foreign      # noqa: F401,E402
from . import plaintext  # noqa: F401,E402  text files  (text view + structure); last


def install():
    """Fill `model.texturecapability`'s registry from the codecs that own the
    formats. Idempotent, and called once below.

    **Here rather than in `srcsdk/__init__`.** That module imports nothing at
    all — it declares the layering and a version — so putting the call there
    would make `import srcsdk` pull in every codec and invert the layering its
    own docstring states. This package already imports all three owners two
    dozen lines above, and registering here means the texture registry is
    complete at exactly the moment the codec registry is: whichever codec a
    caller touches first, the parent package runs, and the answer to *"which
    files have a texture route?"* is the same. That determinism is the reason
    the calls are not at each codec's module scope.

    The last two are **keyed on the codec, not an extension**
    (`texturecapability.Provider.codecs`): a Generation 2/3 `STATIC.DAT` and
    `ENVIRO.DAT` share `.dat` with many formats. Added 2026-10-24.
    """
    return (pss.register_texture_provider(),
            texdict.register_texture_provider(),
            bgv.register_texture_provider(),
            gen2static.register_texture_provider(),
            gen2enviro.register_texture_provider())


install()
