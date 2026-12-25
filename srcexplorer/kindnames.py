"""EXPLORE surface. What a file is called where a player reads it.

The SDK names a format exactly (*Vehicle container (B3+)*, *Car model (Gen 0,
AI, detail 2)*), and those names stay in Research and under *Advanced*, where
somebody compares formats. The tree, *By kind*, a page's subtitle, and the
inspector answer another question, *what is this file for*, and :func:`plain`
answers it in a player's words.

The table was written from every label the SDK gives over the whole corpus
(193 of them, 2026-12-23). A label with no row here is drawn as it is, and
``tests/test_kind_names.py`` holds that each key is a label the SDK has, so a
row cannot outlive its format. Two formats may share a name: *Textures* is
what both are for.

No Qt and no SDK, like :mod:`srcexplorer.words`.
"""
from __future__ import annotations

import re

_CAR = "Vehicle: model, paint, and textures"
_ROAD = "Track: road and buildings"
_SHARED = "Track: shared objects and textures"
_LANES = "Track: lanes, starts, and checkpoints"
_SOUNDS_HIGH, _SOUNDS_LOW = "Sounds, full detail", "Sounds, low detail"
_TEXT, _MENUS = "Game text", "Menu screens"

PLAIN: dict[str, str] = {
    # -- cars ---------------------------------------------------------------
    "Vehicle container (B3+)": _CAR,
    # Every ``.btv`` of a retail disc is a traffic vehicle: ``TRAF``, ``TSPC``,
    # and the numbers the menus do not have in ``COMP`` and ``HEVY``.
    "Vehicle container, earlier generation":
        "Traffic vehicle: model and textures",
    "Car model (front end)": "Car model for the menus",
    "Car model (Gen 0, front end)": "Car model for the menus",
    "Car model (Gen 0, play, detail 1)": "Car model, detail 1",
    "Car model (Gen 0, play, detail 2)": "Car model, detail 2",
    "Car model (Gen 0, AI, detail 2)": "Car model for rivals, detail 2",
    "Car model (Gen 0, AI, detail 3)": "Car model for rivals, detail 3",
    "Car model (Gen 0, AI, detail 4)": "Car model for rivals, detail 4",
    "Traffic vehicle model library": "Traffic vehicles",
    "Car attachment points (PositionTag, CoronaTag)":
        "Car: where its lights and parts sit",
    "Vehicle parameter records (HSM)": "Vehicle settings (HSM)",
    "Vehicle parameter records (LSM)": "Vehicle settings (LSM)",
    "Burnout 3 vehicle parameter graph (.hsm/.lsm)": "Vehicle settings",
    # -- tracks -------------------------------------------------------------
    "Track data": _LANES,
    "Track data (SGDVER generation)": _LANES,
    "Symbol table for .sgd": "Track: names for its data",
    "Track world (streamed, 1 player)": "Track for one player",
    "Track world (streamed, 2 player)": "Track for two players",
    "Track world, 2 players, first file (Burnout 1)": "Track for two players",
    "Track world, streamed (B3+)": _ROAD,
    "Generation 2 streamed track database": _ROAD,
    "Track world (static)": _SHARED,
    "Track world, static (B3+)": _SHARED,
    "Generation 2 static track database": _SHARED,
    "Track environment (B3+)": "Track: sky and light",
    "Generation 2/3 track environment": "Track: sky and light",
    "Prop instances (B3+)": "Track: props",
    "Generation 2/3 track props": "Track: props",
    "Track world, Burnout 1 Xbox": "Track",
    "Collision, Burnout 1 Xbox": "Track: collision",
    "Per-unit hulls (ExporterHull)": "Track: outlines of its sections",
    "Per-unit coronas (SRCCorona)": "Track: light glows",
    "Racing line / spline": "Track: racing line",
    "Per-track two-word file": "Track: two numbers",
    "World shared objects and placements (stream index)":
        "Track: where its objects stand",
    "Track unit shells, Burnout 1 GameCube":
        "Track: simple shapes of its sections",
    "Nintendo DS track package (RACE)": "Track (DS)",
    "Tagged street database (Revenge STREAMED.DB)":
        "NFL Street 2 demo data (EA)",
    # -- cameras and recorded driving ---------------------------------------
    "Replay camera data": "Replay cameras",
    "Level intro camera, NTSC": "Race intro cameras (NTSC)",
    "Level intro camera, PAL": "Race intro cameras (PAL)",
    "Attract-mode replay recording (Burnout)": "Recorded race",
    "Attract or intro replay recording (Burnout 2)": "Recorded race",
    "Demo replay, NTSC": "Recorded race (NTSC)",
    "Demo replay, PAL": "Recorded race (PAL)",
    "Input replay (pad recording)": "Recorded race",
    "Ghost-car recording (Burnout, Xbox)": "Ghost car recording",
    "Ghost recording (car path)": "Ghost car recording",
    # -- sound --------------------------------------------------------------
    "RenderWare Stream": "Sounds",
    "Wave Bank": "Sounds",
    "RenderWare Audio wave bank (all)": "Sounds",
    "RenderWare Audio wave bank (fixed-up image)": "Sounds",
    "RenderWare Audio wave dictionary (high detail)": _SOUNDS_HIGH,
    "RenderWare Audio wave dictionary (low detail)": _SOUNDS_LOW,
    "EA BNKl sound bank (high detail)": _SOUNDS_HIGH,
    "BNKl sound bank (low detail)": _SOUNDS_LOW,
    "BNKl sound bank (stream)": "Sounds, streamed",
    "EA BNKl sound bank (PSP)": "Sounds",
    "DNBW wave bank (high detail)": _SOUNDS_HIGH,
    "DNBW wave bank (streamed)": "Sounds, streamed",
    "XACT wave bank (Xbox 360, big-endian)": "Sounds",
    "Burnout 1 sound bank (GameCube)": "Sounds",
    "Burnout 1 sound bank (PS2)": "Sounds",
    "Audio stream (PS2, streamed)": "Streamed sound",
    "PS2 streamed audio": "Streamed sound",
    "ADPCM sample (PS2)": "Sound",
    "PS2 ADPCM sample": "Sound",
    "Headerless PCM sound effect": "Sound effect",
    "8-bit mu-law audio": "Sound",
    "ATRAC3 audio (PSP)": "Sound (PSP)",
    "Audio (Xbox)": "Sound (WMA)",
    "ASF (WMV video / WMA audio)": "Sound or movie (WMA, WMV)",
    "RIFF WAVE music": "Music",
    "RIFF/WAVE audio": "Sound (WAV)",
    "Dolby AC-3 audio stream": "Surround sound (Dolby)",
    "Dolby AC-3 in IEC 61937 bursts": "Surround sound (Dolby)",
    "PSP wave directory": "List of sounds (PSP)",
    "PSP sound wave directory": "List of sounds (PSP)",
    "Sound bank (Xbox)": "Sound cues (Xbox)",
    "XACT sound bank (Xbox)": "Sound cues (Xbox)",
    "Sony SPU sound-bank header": "Sounds: the list",
    "Sony SPU sound-bank body": "Sounds: the recordings",
    "Nintendo DS sound archive (SDAT)": "Sounds and music (DS)",
    "Xbox DirectSound DSP effects image": "Sound effects program (Xbox)",
    "Ginsu engine-audio synthesis data": "Engine sound",
    "Ginsu granular engine sound": "Engine sound",
    "Engine sound model (authoring form)": "Engine sound model",
    "Src Engine Model definition": "Engine sound model",
    # -- pictures and models ------------------------------------------------
    "Texture dictionary": "Textures",
    "Texture dictionary (B3+)": "Textures",
    "Texture palette (GC)": "Textures",
    "GameCube texture palette (TPL)": "Textures",
    "DS compressed-texture container": "Textures (DS)",
    "DS asset container (textures)": "Textures (DS)",
    "Nintendo DS 4x4 compressed texture, unpacked": "Textures (DS)",
    "Burnout 2 front-end texture snapshot": "Menu textures",
    "Loading-screen image pack": "Loading screens",
    "Loading-screen pack": "Loading screens",
    "Source art raster": "Picture (PNG)",
    "Raw screen raster (NETGUI)": "Picture",
    "TIFF image": "Picture (TIFF)",
    "JPEG image": "Picture (JPEG)",
    "dds": "Picture (DDS)",
    "Bump map (Xbox, animated)": "Bump map",
    "Xbox save image (XPR0 packed resource)": "Saved game picture (Xbox)",
    "PS2 save icon": "Memory card icon",
    "Save icon": "Memory card icon",
    "PS2 memory-card icon": "Memory card icon",
    "PlayStation save-icon descriptor": "Memory card icon: name and light",
    "PS2 save descriptor (icon.sys)": "Memory card icon: name and light",
    "RenderWare model (Clump)": "3D model",
    "DS asset container (effects)": "Model or effect (DS)",
    "DS track ground (collision)": "Track ground (DS)",
    "DS asset container (menu background)": "Menu background (DS)",
    "DS track sky (half a panorama)": "Track sky (DS)",
    "DS asset container (level set)": "Level list (DS)",
    "DS track texture changes": "Track texture changes (DS)",
    "DS character/glyph data (compressed)": "Tiles or letters (DS)",
    "Nintendo DS LZSS tiles or tile map (0x12345678)": "Tiles or letters (DS)",
    "Nintendo DS raw tiles or palette": "Tiles or colors (DS)",
    "DS tile data": "Tiles (DS)",
    "DS palette": "Colors (DS)",
    "DS overlay tile map": "Map picture (DS)",
    "Nintendo DS grid with point stencils": "Grid (DS)",
    "Ascending u16 table (Legends DS)": "Number table (DS)",
    "Nintendo DS u16 ramp table (ford#_###.dat)": "Number table (DS)",
    # -- movies -------------------------------------------------------------
    "MPEG-2 video": "Movie",
    "MPEG program stream": "Movie",
    "INTRO2 pack (named .m2v; not MPEG video)":
        "Other data under a movie's name",
    "Xbox media video": "Movie",               # .xmv, on Xbox and Xbox 360
    "Xbox video (XMV)": "Movie (Xbox)",
    "PSP movie": "Movie (PSP)",
    "PlayStation Portable movie (PSMF)": "Movie (PSP)",
    "DS video (4X Technologies 4XM)": "Movie (DS)",
    "Nintendo DS video (4XM)": "Movie (DS)",
    # -- text and fonts -----------------------------------------------------
    "Localized string table": _TEXT,
    "String table": _TEXT,
    "LOCH localization table": _TEXT,
    "LOCH localization block": _TEXT,
    "Text table (Legends DS)": _TEXT,
    "Nintendo DS text table (6 languages)": _TEXT,
    "String index (PSP)": "Game text: the index",
    "Per-track or per-vehicle name tables": "Names of cars or tracks",
    "Per-object name tables": "Names of cars or tracks",
    "Bitmap font": "Font",
    "Bitmap font (Burnout 1)": "Font",
    "Bitmap font (Criterion)": "Font",
    "Bitmap font (Dominator face-name)": "Font",
    "Bitmap font (EA FntM)": "Font",
    "Bitmap font (Sony FPSP)": "Font",
    "NETGUI font package (Sony)": "Font",
    "Bitstream Portable Font Resource": "Font",
    "TrueType font": "Font (TrueType)",
    "JIS X 0208 / UCS-2 conversion table": "Japanese character table",
    "Code-page table (JIS / UCS-2)": "Japanese character table",
    # -- menus and rules ----------------------------------------------------
    "Front-end APT movie pack (`@y0&` container)": _MENUS,
    "Front-end APT pack (@y0&)": _MENUS,
    "APT movie with its textures (front-end pack member)": "Menu screen",
    "Neko arena definition": "Menu screen or font (PSP)",
    "Criterion arena (Neko): EA APT front-end screen or font":
        "Menu screen or font (PSP)",
    "Burnout 2 frontend package": "Menu package",
    "Burnout 2 frontend package, GameCube": "Menu package",
    "Value database": "Game settings (value database)",
    "Game rules / default high scores": "Game rules and default high scores",
    "SKU flag (one byte)": "Release flag",
    "Legends SKU flag": "Release flag",
    # -- packages -----------------------------------------------------------
    "big": "Packed files (EA)",
    "CRI AFS archive": "Packed files (CRI)",
    # Every one of Burnout 1's discs is a bank of a car's or a race's sounds.
    "GameCube asset bundle": "Sounds",
    "IOP asset manifest": "Sounds",
    "PSP asset descriptor": "Load list (PSP)",
    "pbp": "PSP package",
    "PSP PBP package (`UPLOAD.DAT`)": "PSP package",
    # -- the console's own --------------------------------------------------
    "PS2 executable": "Game program (PS2)",
    "Xbox executable": "Game program (Xbox)",
    "Xbox 360 executable": "Game program (Xbox 360)",
    "GameCube executable": "Game program (GameCube)",
    "PSP boot module": "Game program (PSP)",
    "PSP game executable (`EBOOT.BIN`)": "Game program (PSP, encrypted)",
    "DS font glyph sheet": "Letters (DS)",
    "Nintendo DS program (ARM9, ARM7)": "Game program (DS)",
    "Nintendo DS title banner": "Game icon and name (DS)",
    "Nintendo DS file table": "Cartridge file list (DS)",
    "Nintendo DS cartridge header": "Cartridge header (DS)",
    "PlayStation 2 / PSP (MIPS) executable (ELF32 MIPS)":
        "Game program (PS2, PSP)",
    "MPEG program stream (Sony PSS / DVD)": "Movie",
    "DVD-Video chapter and menu table": "Movie disc: chapters and menus",
    "Nintendo DS ROM": "Game program (DS)",
    "Nintendo DS ROM image (.srl)": "Game program (DS)",
    "Executable module (ELF, `EACN`)": "Online play program",
    "IOP relocatable module": "Console driver (PS2)",
    "IOP module archive (IOPRP)": "Console drivers (PS2)",
    "PS2 IOP replacement image (ROMDIR)": "Console drivers (PS2)",
    "PSP relocatable module": "Console driver (PSP)",
    "Encrypted PSP kernel module image": "Console driver (PSP, encrypted)",
    "PSP firmware update archive (`PSAR`)": "Console update (PSP)",
    "PSP update archive (PSAR; payload not decrypted)": "Console update (PSP)",
    "Boot and network config (Sony)": "Console settings",
    "Online authentication blob (Burnout 3 prototype)": "Online sign-in data",
    "Network authentication data (encrypted)": "Online sign-in data",
    "PSP UMD_DATA.BIN": "Disc label (PSP)",
    "sfo": "Game information (PSP)",
    "GameCube disc header (`boot.bin`, `bi2.bin`)": "Disc header (GameCube)",
    "GameCube disc header (boot.bin)": "Disc header (GameCube)",
    "GameCube disc header information (bi2.bin)": "Disc header (GameCube)",
    "GameCube file system table (`fst.bin`)": "Disc file list (GameCube)",
    "GameCube file system table (fst.bin)": "Disc file list (GameCube)",
    "GameCube apploader (apploader.img)": "Disc loader (GameCube)",
    "Compiled D3DX9 effect (Xbox 360)": "Shader (Xbox 360)",
    "Compiled effect (Xbox 360, D3DX9)": "Shader (Xbox 360)",
    "Extension carrying at least six formats":
        "Game data of a kind SRC does not know",
    "Extension carrying at least seven formats":
        "Game data of a kind SRC does not know",
    "IOP module bundle (NFS Underground)":
        "Console modules (Need for Speed: Underground)",
    "Burnout Legends PSP demo -- fixed-size record file": "Lemmings demo data",
    "Linker map": "Program symbol list",
    "IOP link map (text)": "Program symbol list",
    "Binary link map (264-byte records)": "Program symbol list",
    "Microsoft MSF 7.00 program database (PDB)": "Program debug data",
    "PE image (Windows / Xbox 360 pre-XEX)": "Windows program",
    "Externalized assert table": "Debug messages",
    "Backup suffix -- not a format": "Backup copy",
    "Extensionless Xbox 360 system update": "Xbox 360 package",
    "empty file": "Empty file",
    "high-entropy payload (compressed or encrypted)":
        "Compressed or encrypted data",
    "Zero-filled placeholder": "Placeholder full of zeros",
}


#: Files whose name belongs to another kind of file, which a list says without
#: opening them. ``core.formats.describe`` answers what the *name* claims, and
#: a page sets that beside what the file holds; a list has room for one answer,
#: and it was the wrong one: a program's symbol list and Sony's online sign-in
#: wore the mark of a movie, and the movies of other demos that of a track.
#: Measured on 2026-12-25 over the 68,124 files of all 109 builds: the first
#: two rules name 79 files and the third 72, each of them what it says, and no
#: other file. The third starts at the root of a disc, so a track opened from
#: a folder of somebody's own called *Videos* stays one.
_NAMED_OTHERWISE = tuple((re.compile(pattern, re.I), label, word)
                         for pattern, label, word in (
    (r"(?:^|[/\\])intro[23][a-z]{0,2}\.m2v$",
     "INTRO2 pack (named .m2v; not MPEG video)", "executable"),
    (r"(?:^|[/\\])b4extern\.pmf$",
     "Binary link map (264-byte records)", "executable"),
    (r"^/(?:monsters/mov|rof/data/video|sce_dd/movies|socom/run/movies|"
     r"hitman2|ratchet|rf2/data/movies|s2assets|videos|atvdemo/movies|"
     r"dogslife|swbfront/data|frdss/trailers|ribbitk/movie|cv3d2/pss|"
     r"genjisa/movie)/.*\.pss$",
     "MPEG program stream", "video"),
))
_SET_ASIDE = re.compile(r"(\.\w+)\.(?:old|new)$", re.I)


def named_otherwise(path: str) -> tuple[str, str] | None:
    """``(label, subsystem)`` of a file whose name is known to mislead."""
    return next(((label, word) for pattern, label, word in _NAMED_OTHERWISE
                 if pattern.search(path)), None)


def set_aside(path: str) -> str:
    """The name a file had before somebody set it aside: *EA_Games.xmv* for
    *EA_Games.xmv.new*."""
    return _SET_ASIDE.sub(r"\1", path)


#: Labels the SDK composes for one file, and what is left of each: a file
#: named as one kind and holding another, the reader's own name, and what a
#: program is.
_SAYS = re.compile(r"^(.*\S)\s+\(named (.*)\)$")
_READER = re.compile(r" \(read by the \w+ codec\)")
_PART = re.compile(r"^PlayStation 2 / PSP \(MIPS\) relocatable object\b.*")


_LOOKS_LIKE = re.compile(r"(?<= looks like )(.+?)(?=, (?:but|in) )")


def in_sentence(text: str) -> str:
    """A refusal of the SDK's, with the kind it names in a player's words:
    *CAR1.HWD looks like “Sounds, full detail”, but its contents do not follow
    that format.*"""
    return _LOOKS_LIKE.sub(lambda m: "“%s”" % plain(m.group(1)), text or "")


def plain(label: str) -> str:
    """``label`` as a player reads it, each part of a dotted one on its own
    (*Car model · variant*); two parts that come to the same words are one
    (*RenderWare Stream · Wave Bank*)."""
    text = _READER.sub("", label or "")
    if text in PLAIN:                   # one label has "(named .m2v" of its own
        return PLAIN[text]
    says = _SAYS.match(text)
    if says:
        holds, name = plain(says.group(1)), plain(says.group(2))
        return holds if holds == name \
            else "%s (its name says: %s)" % (holds, name)
    text = _PART.sub("Program part (PS2, PSP)", text)
    if text.startswith("Executable — "):
        return "Game program · " + text[len("Executable — "):]
    return " · ".join(dict.fromkeys(
        PLAIN.get(part, part) for part in text.split(" · ")))


_SIZE = re.compile(r"\s+—\s+\d+×\d+$|\s\(\d+x\d+\)$")
_BOUND_BY = re.compile(r" \((?:loader table|native page[^)]*)\)$")


def picture(name: str, bound: bool = False) -> str:
    """The name of a picture without its size, which stands beside it. A DS
    car's page also says which table of the game bound it (*Vehicle page
    (loader table) — 256×256*); ``bound`` keeps that for who writes one."""
    name = _SIZE.sub("", name)
    if name.endswith("mip 0"):              # the full size of a DDS surface
        name = name[:-5].rstrip(", ") or "picture"
    return name if bound else _BOUND_BY.sub("", name)


_GRADE = re.compile(r"\s*\[(?:observed|decoded|correlated|inferred|verified|"
                    r"measured|documented)\]")


def remark(text: str) -> str:
    """A value or a checker's sentence without the grade of its evidence, for
    the pages a player reads. Research says how SRC knows a thing
    (*32000 Hz [correlated]*, *18 [decoded]*); a value says what it is."""
    text = _GRADE.sub("", text or "").replace("[unmeasured]", "(not known)")
    text = text.replace(", inferred)", ")").replace(
        "Listed, not decoded: ", "")
    text = re.sub(r"\bunmeasured(?= [a-z])", "unknown", text)
    text = re.sub(r"\bUnmeasured\b", "Not known", text)
    return text.replace("unmeasured", "not known")
