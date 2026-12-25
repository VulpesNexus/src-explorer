"""
srcsdk.core.formats — the catalog of known Burnout 2 asset formats.

Reusable knowledge table that labels a file even before a full codec exists for
it, so SRC Explorer shows meaningful types on day one. Grades match the
project standard; provenance is the build/evidence that established each row.
As codecs land (srcsdk.codecs), the `codec` field flips from None to the codec
name and Explorer promotes the entry from inspect-only to editable.

Source: cross-platform asset taxonomy [OBS 3-platform] (CORPUS_EXPANSION),
IOP DWARF [OBS retail] (IOP_MODULES.md), asset-loader map.
"""
import collections
import os

Format = collections.namedtuple(
    "Format", "ext label subsystem grade codec note")

# ordered roughly by subsystem
_FORMATS = [
    # -- Nintendo DS: Burnout Legends, a port and not the classic engine ------
    Format(".eff", "DS asset container (effects)", "ds", "SUP", None,
           "**Nintendo DS.** `[DS] Burnout Legends` (NTSC-U and PAL retail) is in the corpus as a `root/game_data` tree beside a Nintendo DS ROM, and it is a **different codebase from the classic Criterion engine** -- measured, not assumed: its containers share no magic, no chunk vocabulary and no record structure with any RenderWare stream in the corpus, its sound is Nintendo's own `SDAT` archive rather than RenderWare Audio, and its images are DS tile and palette data rather than `RwRaster`. Evidence about it is evidence about a port, and it never speaks for the engine family.\n**One container, nine extensions.** The leading word is `0x87654321` on 1,212 files across `.eff` (520), `.4x4` (324), `.ttx` (144), `.bg` (84), `.nbg` (48), `.lst` (26), `.mut` (24), `.nob` (24) and `.nds` (18) -- so the extension names the *role* and the magic names the *format*, the same arrangement `.dat` has in the PS2 builds. The next word is a size that lands **exactly** on the end of the file.\n**The third word is a decompressed size, and the container is compressed.** Measured over all **1,212** files: `12 + word2 == filesize` *and* `word3 > word2` hold on every one, with an expansion ratio of 1.11-4.27 (median 1.70) -- the profile of a stored output length, not a version. This entry said *\"beyond that the layout is [UNK]\"* until `BLegendsDS.bms`, a community script, pointed at the field; the arithmetic confirming it is measured here, and the **LZSS** algorithm -- classic Okumura, ring 4096, match 18, threshold 2 -- was that tool's claim until it was implemented and run: **1,212 of 1,212 containers decompress to exactly their declared size** (measured 2026-08-19, re-derived independently 2026-08-19). The nine `loading_N.nds` yield 98,308 bytes each -- a 4-byte header and **256 x 192 x 2**, one full DS screen of 16-bit pixels -- so they are bitmap data, not video and not a ROM.\n**It defeated the RenderWare sniff.** Those first two words also satisfy `rwstream.sniff` -- the size reaches the end of the file and the third word decodes as a plausible RW 3.x version -- so `car.ttx` and `l2.nob` were identified as RenderWare streams and reported as byte-exact round trips. Retired by requiring the chunk id's **vendor** field to be one `RwPluginVendor` allocates (`batype.h` ends at 9; `0x87654321` claims `0x876543`)"),
    Format(".4x4", "DS compressed-texture container", "texture", "SUP", None,
           "Same `0x87654321` container as `.eff`; see that entry. 324 of 338 "
           "carry the magic and 14 do not, so the extension is **not** a "
           "guarantee of the format even within one build. The measured car "
           "payload is a 256 x 256 DS 4x4 compressed texture: 4096 blocks, "
           "a BGR555 palette, texel words and palette-index words. It is not "
           "a model set. Unknown payload shapes remain unsupported."),
    Format(".ttx", "DS asset container (textures)", "texture", "SUP", None,
           "Same 0x87654321 container as .eff. Files share stems with .4x4 "
           "and .eff, but that is not evidence of a model layout: the "
           "measured car .4x4 is a compressed texture, .ttx is a linear "
           "texture page, and .eff can contain GXFIFO geometry."),
    Format(".bg", "DS asset container (menu background)", "ds", "SUP", None,
           "Same `0x87654321` container as `.eff`; all 84 live under "
           "`game_data/menus`"),
    Format(".nbg", "DS track sky (half a panorama)", "ds", "OBS", None,
           "Same `0x87654321` container as `.eff`. 256 x 64 pixels; `_0` is "
           "the upper half and `_1` the lower, and both are shown in the "
           "colors of `_1` (`codecs.dscontainer`). The `n` prefix recurs "
           "across this tree (`.nbg`/`.nob`/`.nds`/`.ngp`) and what it "
           "distinguishes is [UNK]"),
    Format(".nob", "DS track ground (collision)", "ds", "OBS", None,
           "Same `0x87654321` container as `.eff`. The ground under each map "
           "cell, with a surface kind per face (`model.dstrack`); the game "
           "reads the height under a car from it and draws none of it. "
           "Previously misidentified as a RenderWare stream; see the `.eff` "
           "entry"),
    Format(".lst", "DS asset container (level set)", "ds", "SUP", None,
           "Same `0x87654321` container as `.eff`, and the largest files in the "
           "DS tree at a 632 KB median"),
    Format(".mut", "DS track texture changes", "ds", "OBS", None,
           "Same `0x87654321` container as `.eff`. Which texture coordinates "
           "of the `l1.lst` beside it the game scrolls (arrows, water) or "
           "hides (the Checkpoint and Finish signs), and when "
           "(`model.dstrack`)"),
    Format(".bsm", "Engine sound model (authoring form)", "audio", "OBS", None,
           "**A per-car engine sound model, and the authoring form of data that "
           "ships baked into every `.rcx`** (`RaceCarStreamStructure."
           "mapBSMTrees`, offset 3292: slot 0 the `E` model, slot 1 the `A` "
           "model, slot 2 null on all 26 cars checked). The baked copy is the "
           "file minus its 4-byte version word -- byte-identical in 14 of 16 "
           "comparisons across four cars, two slots and two builds. A "
           "file type that stops shipping was **not** cut.\n"
           "**88 files, on the Jul 27 and Aug 5 2002 PS2 prototypes only** "
           "(44 each, 22 cars x `A`+`E`); 8 more sit on the Aug 6 2002 demo "
           "disc, which is not ingested. Retail ships none.\n"
           "Layout: a header, then layer records that begin with a "
           "NUL-terminated wave name resolving in the companion `.RWS` "
           "dictionary. Layer names are self-describing -- `fund`, `char`, "
           "`exh1..3` -- and numeric ones (`scg2039`, `msc1627`) are **RPM "
           "points**. `A` models carry 3 layers, `E` models 8 (7 on `ROADCS`, "
           "6 on `ROAD`).\n"
           "**There is no count field, and the file is self-delimiting.** "
           "Measured on all 88: `last_record_name_offset + stride - 16 == "
           "filesize` holds **88/88**, so a reader walks records until the file "
           "is exhausted and provably never over-reads. Header word 1 is "
           "**always 8** -- it matched the layer count on 40 files by "
           "coincidence and is not a count. Stride is per-file: 608 on 86 "
           "files, 752 on the two `DRIVEEDE.BSM`, and is read from the gap "
           "between records 1 and 2"),
    Format(".chr", "DS character/glyph data (compressed)", "ds", "OBS", None,
           "Leading word `0x12345678` -- **the other DS container magic**. Stems "
           "are `bigfont`, `smallfont`, `icons`, `wlicons`, `gamblebutton`: glyph "
           "and icon cells. `.char` + `.plt` (512 bytes + a palette) is the "
           "plainer DS tile/palette pair.\n"
           "**An 8-byte header, not 12**: magic + compressed size, and "
           "`8 + size == filesize` on **36 of 36** `.chr`. Unlike the "
           "`0x87654321` container it does **not** store a decompressed size, "
           "which is why a community reader has to guess an output buffer.\n"
           "**The magic does not name one layout.** `.map` shares it but not the "
           "arithmetic: `8 + size == filesize` on only **6 of 30**, the other 24 "
           "overshooting by 9-11 bytes. Whatever `.map` is, it is not `.chr` with "
           "a different extension, and this entry no longer claims it is. "
           "[UNK] what the trailing bytes are.\n"
           "Compression is **LZSS** per the community script `BLegendsDS.bms` -- classic Okumura, "
           "ring 4096, match 18, threshold 2. The container arithmetic above is "
           "measured here and so is the algorithm now: implemented and run over "
           "the whole `0x87654321` family, **1,212 of 1,212 decompress to exactly "
           "their declared size**"),
    Format(".dsxe", "Nintendo DS sound archive (SDAT)", "audio", "OBS", None,
           "Magic `SDAT` on 10 of 10 -- **Nintendo's own SDAT format**, publicly "
           "documented, not RenderWare Audio. Stems name the banks: `ingame`, "
           "`intro`, `light`, `menu`, `music`. A decoder for it belongs to the DS "
           "port and would tell the engine family nothing"),
    Format(".mvi", "DS video (4X Technologies 4XM)", "video", "OBS",
           None,
           "**`RIFF` is not the discriminator and naming it here was an\n"
           "understatement.** `RIFF` at +0 is shared with WAV, AVI and\n"
           "ATRAC3, all of which this corpus holds; what makes these twelve\n"
           "files 4XM is the **form type `MVI_` at +8**, which is what\n"
           "`codecs.mvi` claims on. Read by that codec since 2026-08-19: a\n"
           "leaf-driven chunk walk consumes 12 of 12 to the final byte,\n"
           "1,642 frames. The codec field stays empty here because it is\n"
           "**derived** from `Codec.ext` -- see the module header."),
    Format(".plt", "DS palette", "ds", "INF", None,
           "Sits beside `icon.char`; 2 files. A 4bpp DS tile needs a 16-entry "
           "palette and this is the file that would hold one"),
    Format(".char", "DS tile data", "ds", "INF", None,
           "512 bytes exactly, beside `icon.plt`. 512 bytes is 2 x 8x8 4bpp DS "
           "tiles' worth, which is consistent with an icon and is not proof"),
    Format(".iso", "Disc image (ISO 9660)", "container", "OBS", "iso9660",
           "T0: standard ISO 9660; GTFSDVD reads it directly"),
    Format(".qkl", "NFL Street 2 pack file (QL01)", "foreign", "OBS", None,
           "**Not Criterion's. EA Tiburon's, and its reader ships on the same "
           "disc.** `core.formatregistry` called `.qkl` *\"the only genuinely "
           "undiscovered on-disc content this census found\"*; it is a foreign "
           "demo's archive, and the whole chain is observable without "
           "disassembling anything.\n"
           "**Population: 4 files, 2 discs, 2 distinct names.** A walk of the "
           "whole corpus for `*.qkl` returns `STREET/DATA/MORE/FE.QKL` "
           "(15,138,580 B) and `GAME4.QKL` (6,148,311 B) on exactly two "
           "builds -- `Burnout Revenge (Retail) (NTSC-U) (SLUS-21242) (PS2)` "
           "and `(Retail) (Asia) (SLAJ-25066) (PS2)` -- and the two copies of "
           "each are byte-identical (sha256 `12c1f518...`, `f93de640...`). "
           "**2 of 44** Revenge/Dominator builds carry a `STREET/` folder at "
           "all, 61 files each, and no other build in the corpus has one.\n"
           "**The boot path, read out of the executable.** "
           "`SLUS_212.42` holds the string `cdrom0:\\STREET\\DEMO.ELF;1` "
           "at +3,831,872 and `SLAJ_250.66` the same string at +3,832,000 -- "
           "the target of `CB4Game::BootNFLStreet2Demo` "
           "(`Game/Ps2/B4GamePS2.cpp`, beside `SetDemoPath`/`GetDemoPath` and "
           "`CGTFileSystem::SetDemoPath`). `STREET/SYSTEM/` carries its own "
           "`IOPRP280.IMG` and IRX set: a second bootable game's system "
           "folder.\n"
           "**The consumer is `STREET/DEMO.ELF`** -- 3,880,680 B, "
           "sha256 `8cd4cfae...`, byte-identical on both discs -- which "
           "contains the format strings `%s%d.qkl`, `%s%s%d.qkl` and "
           "`fe.qkl`, and a heap name `Qkl` in a fixed-width table beside "
           "`FEDLL`, `Audmon`, `IGMisc`, `FELoop`, `StaData` and `UIS`. "
           "**Criterion's own executable names it zero times**: a search for "
           "`qkl`/`QKL`/`QL01`/`Qkl` over all 4,247,124 bytes of `SLUS_212.42` "
           "and all 4,247,252 of `SLAJ_250.66` returns nothing, which is what "
           "a foreign demo looks like from inside. *(proven-negative, over "
           "two whole retail images; the same negative was already reported "
           "over the 2005-07-14 prototype's 15,919 functions, 1,053 globals "
           "and ELF symtab -- those are two witnesses, not one, because one "
           "reads symbols and the other reads bytes.)*\n"
           "**It is an archive, and its directory names NFL Street 2's own "
           "files.** 12-byte header: `QL01`, header size **12**, and a payload "
           "offset (4,140 in `GAME4`, 3,708 in `FE`) that lands exactly on the "
           "first `DATA` chunk. Then `FILS` -- tag, size, count, then `count` "
           "48-byte entries each a NUL-terminated lowercase filename -- 24 "
           "entries in `GAME4.QKL` (`ambbank.dat`, `crowddat.dat`, "
           "`fieldsfx.dat`, `objmodel.dat`, `uis_*.dat`) and 31 in `FE.QKL` "
           "(`plaface.dat`, `plahair.dat`, `plajewel.dat`, `uis_chal.dat`). "
           "`12 + count x 48 == chunk size` on both. Then `DTLS`, 246 and 182 "
           "records of 12 bytes.\n"
           "**54 of those 55 names exist as a loose file under "
           "`STREET/DATA/`**, so the pack is a bundled copy of the demo's own "
           "`.DAT` set -- teams, crowd, field SFX and path-finding, an "
           "American-football game's vocabulary and none of it Criterion's. "
           "The single exception is instructive rather than a miss: "
           "`FE.QKL` names `plarosterhair.dat` and the disc carries "
           "`PLARHAIR.DAT`, which is the ISO 9660 8.3 abbreviation of the same "
           "asset -- the archive keeps the authoring name and the filesystem "
           "keeps the short one.\n"
           "**Disposition: foreign.** No workflow reads one, no codec should, "
           "and the honest count of undiscovered *Criterion* content on the "
           "Revenge PS2 discs is now **zero**. What remains unknown is the "
           "`DTLS` record semantics and the payload codec, and neither is this "
           "project's to decode"),
    Format(".irx", "IOP relocatable module", "system", "OBS", None,
           "ELF32 MIPS R3000; many carry DWARF"),
    Format(".img", "IOP module archive (IOPRP)", "system", "SUP", None,
           "IOPRP2xx.IMG packs boot IRX modules"),
    # `codecs.plaintext` reads these (decision of 2026-10-23: show the
    # text, keep them system files). The codec lists `.cnf` as a weak
    # extension, which `core.role` does not count, so they stay `system`.
    Format(".cnf", "Boot and network config (Sony)", "system", "OBS",
           "plaintext",
           "text. 49 SYSTEM.CNF, one per PS2 disc (BOOT2 = cdrom0:\\SLUS_204.97;1, "
           "VER, VMODE); 20 Burnout 3 NETWORK/ and CNF/ files, Sony's sample "
           "settings for the network adaptor, USB Ethernet and modem dialing; "
           "1 PSP MODULE.CNF"),
    Format(".bcd", "Replay camera data", "camera", "OBS", "bcd",
           "788 files, decoded 2026-08-01. **NOT collision data** -- the name "
           "invites that reading and the corpus catalogued it that way for "
           "months, but the only code site composing a .bcd path in either the "
           "retail PS2 image or the Aug 5 prototype is "
           "`CReplayCameraData::Setup(EGameMode)`. `.bcd` is to "
           "CReplayCameraData what `.bgd` is to CGameData. **Banner** "
           "(20 bytes: "
           "`char tag[8]` + `0xCC` filler + `word_a` + `count`) -> a header of "
           "12-byte groups -> **`count` records of 32 bytes, each opening with "
           "a unit quaternion**, then a world position and one float [UNK].\n"
           " * **788 of 788 parse with zero validator errors**; 393 locate "
           "their record array and every one of the 311,973 records is "
           "unit-length. The quaternion is the oracle: stride 32 scores 99.9%, "
           "and 16/24/20 score 50/25/12.5%.\n"
           " * **A .bcd carries the authoring host's byte order** -- 297 "
           "little-endian, 96 big-endian (GameCube), read from the file and "
           "never from the platform, as .rwa does.\n"
           " * Two record tags: `B2RIDV 0` is the oriented-record layout above; "
           "**`B2RTDV 1` is a second layout** (56 files) and is carried "
           "verbatim. 339 files are the 80-byte placeholder (`count == 0`).\n"
           " * `vector[3]` is a **per-record** float, not a constant: 252 files "
           "hold one value and a main collision layer holds 661.\n"
           " * **A crash junction's cameras are the track's crash-mode camera "
           "set.** 15 of "
           "the ports' 30 `tracks/Crash/crash_N.bcd` are byte-identical to a "
           "PS2 `<TRACK>_2.BCD`; the ports promoted the layer to a first-class "
           "object.\n"
           "Earlier readings retired: the format was believed to be collision; "
           "bytes +9..+11 were read as an EE-RAM "
           "pointer and are uninitialized exporter memory; the payload "
           "was read as `(normal, distance)` planes (0 of 40 unit normals) and "
           "as sector/triangle ranges (0 of 120 PS2, 0 of 150 GC).\n"
           "Still [UNK]: `word_a`, the 12-byte header groups, `vector[3]`'s "
           "meaning, the `B2RTDV` layout, and `MNTL_0`/`MNTL_1`, which fit no "
           "offset on any platform. `RpCollBSPTree` is the runtime tree (Aug5 "
           "[OBS]); whether these records build it is untested"),
    Format(".bgd", "Track data", "world", "OBS", "bgd",
           "StartData + GameDataHeader + typed blocks (CGameData::Reset, Aug5); "
           "logical track data -- lanes, triggers, traffic, cameras -- not the "
           "visual mesh.\n"
           "**Four StartData generations coexist in retail PS2**, measured over "
           "every `.bgd` in the corpus: `B2 Start Info version 3` (163 files, "
           "layers 1-6), `B2Starts1` (17, layer 1 only), `B2Starts2` (10, "
           "layers 1/5/6) and `B2SGDV 2` (6, layer 1 only). The same four "
           "appear on the Jul 27 and Aug 5 2002 prototypes, and the `B2SGDV 2` "
           "set is **the same six reverse tracks in all three builds**. A role "
           "marker would partition the layers and these do not -- `version 3` "
           "spans every layer while the others cluster at layer 1 -- so the "
           "banner records **which version of the exporter last touched that "
           "track**, and retail ships four because not every track was "
           "re-exported"),
    Format(".rws", "RenderWare Stream", "audio", "OBS", "rwstream",
           "chunk tree tiles exactly on all 3 platforms; root id 0x0809 "
           "(vendor 8, RenderWare Audio [INF]); PS2 RW3.2, Xbox/GC RW3.4"),
    # Generation 0's car, six extensions and one layout. The split is the
    # streaming slot and the level of detail, not the format: `.pc*` are
    # 512,000 bytes and `.ac*` are 307,200 — the latter being the same
    # `BURNOUT1_UNIT_SIZE` the world spools.
    Format(".pc1", "Car model (Gen 0, play, detail 1)", "car", "OBS", "pcf",
           "memory image of RaceCarHeader (Burnout 1 DWARF); RpClump -> "
           "persistent RpGeometry -> mesh cache -> a recorded DMA chain"),
    Format(".pc2", "Car model (Gen 0, play, detail 2)", "car", "OBS", "pcf",
           "as .pc1; shares its load slot with .ac2"),
    Format(".pcf", "Car model (Gen 0, front end)", "car", "OBS", "pcf",
           "as .pc1, loaded into a per-car front-end slot"),
    Format(".ac2", "Car model (Gen 0, AI, detail 2)", "car", "OBS", "pcf",
           "as .pc1 at 307,200 bytes -- BURNOUT1_UNIT_SIZE"),
    Format(".ac3", "Car model (Gen 0, AI, detail 3)", "car", "OBS", "pcf",
           "as .ac2"),
    Format(".ac4", "Car model (Gen 0, AI, detail 4)", "car", "OBS", "pcf",
           "as .ac2"),
    Format(".rcx", "Car model", "car", "OBS", "rcx",
           "memory image of RaceCarStreamStructure (Aug5 DWARF); pointers are "
           "file offsets relocated by FixupRCXFile; PS2 geometry is a recorded "
           "DMA chain and decodes to a Scene"),
    Format(".rcf", "Car model (front end)", "car", "OBS", "rcx",
           "the same RaceCarStreamStructure as .rcx, holding the front-end "
           "model, a different mesh from the race model (measured: 2 of "
           "26-31 objects agree per car): CRaceCar::Setup(lnIndex, "
           "lbIsFrontEnd) picks .rcf with an 0xC8000 buffer and .rcx with "
           "0x64000, both through the same loader"),
    Format(".dic", "Texture dictionary", "texture", "OBS", "texdict",
           "a 4-byte texture count followed by a standard RenderWare "
           "TEXDICTIONARY (0x0016) stream. Both Xbox load sites do "
           "RwStreamRead(stream, buf, 4) before RwStreamFindChunk(0x16) and "
           "never read buf again, so the engine skips the prefix; the value "
           "matches the dictionary's own STRUCT count on 3/3 files. The "
           "TEXTURENATIVE payloads inside are carried verbatim by the "
           "container codec and decoded separately by codecs.rwtexture, which "
           "renders all 319 of them"),
    Format(".pss", "Track world (static)", "world", "OBS", "pss",
           "memory image of PSSStaticWorld with absolute pointers into a fixed "
           "load buffer (CStaticWorld::Setup, Aug5); materials, sky, "
           "backdrops, water, chevrons, props, ambient sound and the index of "
           "the streamed world.\n"
           "**The extension names two formats.** 591 corpus files are this "
           "one; **72 are Sony MPEG program streams** -- `00 00 01 BA` at +0 "
           "-- on the multi-title demo discs Burnout 2 and Burnout 3 shipped "
           "on. Content separates them and nothing else can: `codecs.mpegps` "
           "claims the program streams by magic, which outranks the extension "
           "match this row licenses, so a *truncated* static world still "
           "reaches the reader that can refuse it precisely."),
    Format(".tra", "Traffic vehicle model library", "traffic", "OBS", "tra",
           "TrafficStreamStructure: a 64-byte header then "
           "`TrafficCarStructure mTrafficModels[26]`, indexed by EB2VehicleType "
           "-- compact car through airliner. **Not routes, spawns or density**: "
           "the authored traffic layout (generators, fillers, hulls, lights, "
           "light groups, per-segment speed and density) is in `.bgd`, and "
           "`TrackData.mnNumTrafficVehicles` is what bounds the engine's "
           "registration loop (CTrafficSystemDraw.cpp::FixUpTRA). One file per "
           "build; the corpus holds 8 for Burnout 2 across three platforms. "
           "mxVersionNumber is 0xB2DA + a revision, the same scheme .rcx uses "
           "with 0xB2CA: PS2 0x0007/0x0008, Xbox 0x2001, GameCube 0x2004. "
           "Records decode on all three; GameCube's are 64 bytes longer "
           "(codecs/gctraffic.py). Burnout 1's library is another container, "
           "two tables of 34 clumps, read on PS2 and GameCube "
           "(codecs/b1traffic.py)"),
    Format(".psw", "Track world (streamed, 1 player)", "world", "OBS", "psw",
           "**Two generations, and the codec reads both.** Generation 1 "
           "(Burnout 2, no magic) is PSWStreamedUnit memory images that tile "
           "the file by their own munDataSize; the visual track, decoded per "
           "unit as recorded PS2 DMA chains (CStreamedWorld::FixUpStreamUnit). "
           "Generation 0 (Burnout 1, magic 0xAF20/0xAF22) is "
           "SRCWorldUnitTag reached through a **linked chain** -- the last "
           "eight bytes of every chunk are the next chunk's destination and "
           "size, walked by bin.spoolchain exactly as CSpoolBuffer::Update "
           "does. Historical PS2 proof: 68 of 68 files, 14,418 units. "
           "The earlier 34-file GC refusal is an old-reader result, "
           "not current coverage. "
           "GameCube uses a different tag chain, and codecs.b1gcworld reads "
           "it since 2026-12-23: 125 of 125 files of the three held builds, "
           "with their textures, vertex colors, shared copies, and collision. "
           "The older bounded reader had only the 166-unit EU2 payload, "
           "checked in three byte-identical acquisitions, not three "
           "independent proofs. Authoring and native "
           "writing remain unsupported"),
    Format(".p2w", "Track world (streamed, 2 player)", "world", "OBS", "psw",
           "the two-player cut of the same world: CStreamedWorld::Setup "
           "appends '.p2w' when mb2Player is set, otherwise '.psw'"),
    Format(".p1w", "Track world, 2 players, first file (Burnout 1)", "world",
           "OBS", "psw",
           "the split screen's world. Same magic (0xAF22) and version as its "
           ".p2w sibling and a different fixed load address, because both are "
           "in memory at once: CRenderWorld::Init opens the .p1w and the .p2w "
           "together where CTrack::Init says two players share the screen, "
           "and the .psw alone otherwise (PAL prototype of 2001-09-12, "
           "0x1BF500 and 0x1664B8). It was recorded as the one-player world "
           "until 2026-12-24. **Read by the "
           "psw codec since 2026-08-04** on PS2 -- see the .psw entry; the "
           "sentence 'only the Burnout 2 generation parses' that stood here is "
           "no longer true"),
    Format(".ivs", "Audio stream (PS2, streamed)", "audio", "OBS", "ivs",
           "Burnout 2's PS2 music and replay audio, and the largest block of "
           "the corpus no codec claimed: 419 files, 4.35 GB. A 16-byte header "
           "-- play length, file size, 48000 Hz, channel count, channel mask "
           "-- over channel-interleaved SPU2 ADPCM from 0x10, one 16-byte "
           "block per channel in turn. Read by `codecs/ivs.py` since "
           "2026-08-08: **419 of 419 parse, 0 errors, 0 warnings**, 15.2 hours "
           "of playable audio. Only word +0 is unidentified, and it is graded "
           "[INF] with the property validate() checks"),
    Format(".wma", "Audio (Xbox)", "audio", "OBS", None, "Xbox-only; WMA/XACT"),
    Format(".xsb", "Sound bank (Xbox)", "audio", "OBS", None, "Xbox XACT"),
    Format(".tpl", "Texture palette (GC)", "texture", "OBS", None, "GameCube GX"),
    Format(".vag", "ADPCM sample (PS2)", "audio", "SUP", None, "sceVag / SPU2 ADPCM"),
    Format(".dff", "RenderWare model (Clump)", "geometry", "OBS", "rwstream",
           "standard RenderWare DFF (CLUMP 0x10, RW 3.1); frontend/menu models"),
    Format(".ico", "PS2 save icon", "system", "OBS", None,
           "Sony's memory-card icon: a 20-byte header, a triangle list with "
           "morph shapes, a keyframe animation and a 128x128 RGBA5551 texture "
           "that is raw or run-length coded. Read by `codecs/icn.py`; 52 of 52 "
           "corpus files parse with zero trailing slack"),
    Format(".icn", "Save icon", "system", "OBS", None,
           "**Two formats under one name.** 12 of 13 are literally PNG -- PSP "
           "save icons, 144x80, no wrapper, read by `codecs/png.py` on the "
           "strength of the signature. The thirteenth is the same PS2 "
           "memory-card icon `.ico` carries"),
    Format(".png", "Source art raster", "texture", "OBS", "png",
           "standard PNG; Burnout 1's prototype ships 80 as source art beside "
           "the models that use them"),
    Format(".sgd", "Track data (SGDVER generation)", "world", "OBS", "sgd",
           "the generation of logical track data before .bgd, announcing itself "
           "as 'SGDVER 7' at offset 0. Read by LoadGameData @0x0019AA70 "
           "(gamedata.cpp), named by the link map. A 116-byte header (banner, "
           "twelve record strides at +16, twelve counts at +64), then "
           "**TrackData at +116** -- 320 bytes from the DWARF: the start grid, "
           "the vehicle roster, the ambient and directional lights -- then "
           "thirteen typed blocks.\n"
           "**The block walk closed on 2026-08-04** and the size law "
           "`filesize == 116 + 320 + sum(count[i] * size[i]) + 16 * count[1]` "
           "holds on **506 of 506** files, both byte orders, prototype through "
           "retail. The extra term is `NodePos`, the array `SplineData` points "
           "at with its second pointer and the header never mentions; it is why "
           "the earlier sum closed on only 54 of 143. Six blocks carry a DWARF "
           "type whose size is unique in the build (`TriggerData` 920, "
           "`TrafficGenData` 2396, `HotspotData` 3136, `TrafficLightData` 192, "
           "`SplineData` 16, `NodeData` 24); four are located, sized and "
           "deliberately unnamed. **Byte order is the authoring host's** -- 165 "
           "of the 506 are big-endian and were read little-endian until the "
           "codec stopped declaring a platform"),
    Format(".sid", "Symbol table for .sgd", "world", "OBS", "sid",
           "the names LoadGameData discards. A 256-byte LightWave source path, "
           "then 32-byte NUL-terminated name slots, then an optional block of "
           "floats (129 files have one, 30 do not). 159 files, Burnout 1 only, "
           "**1,228,490 names** of which 1,205,875 are `Node N`; index-parallel "
           "to the same-stem .sgd, whose header count slot 1 it matches on 159 "
           "of 159. **The game never opens it** -- a 32-byte name per record "
           "would have cost ~220 KB of console RAM per segment, so the "
           "separation is a memory decision. Nothing in Burnout 2 inherited the "
           "role. 23,257 slots still hold the tail of the name they replaced, "
           "because the exporter's strcpy did not clear the buffer, so a "
           "renamed object left a fossil on the shipped disc. Ten distinct "
           "source paths survive and they are Criterion's track art tree"),

    # ------------------------------------------------------------------
    # Identified by the 2026-07-29 corpus survey (`validate.survey`), from
    # measured leading bytes rather than from a guess about the extension.
    # None of these has a codec yet; all of them can now be *named*, which is
    # the difference between Explorer saying "no codec claimed this file" and
    # Explorer saying what the file is and what is missing.
    #
    # **2026-09-03: that sentence was written on 2026-07-29 and five of the
    # rows below have outgrown it** -- `.awd`, `.hwd` and `.lwd` are read by
    # `rwaudiobank` and `.bgv`/`.btv` by `bgv`. The `codec=None` written into
    # each row is *not* the live answer and has not been since 2026-08-03:
    # `_registry_codecs()` below derives the field from `Codec.ext`, so the
    # literal is only a baseline. Ask `formats.by_ext(ext).codec`, never the
    # literal, and read the comment on `_registry_codecs` for why.
    # ------------------------------------------------------------------
    Format(".awd", "RenderWare Audio wave bank (all)", "audio", "OBS", None,
           "chunk id 0x0809 at +0 on every console file. The header is NOT a "
           "plain 12-byte RenderWare chunk header -- the word at +4 does not "
           "tile the file on any of the 880 .awd/.hwd/.lwd files -- so "
           "`rwstream` correctly declines it. A 16-byte RwaUUID sits at +0x18 "
           "and is constant per platform: {AAEAC9AC-FC38-4917-AE81-"
           "64EADBC79353} on all 651 PS2 files and {453A2D04-E45F-4BC8-81F0-"
           "DF758B01F273} on all 49 Xbox files. Neither is one of the ten "
           "UUIDs the Burnout 2 Aug 5 build names, so both are new.\n"
           "**Why the header does not tile:** the word at +4 holds values "
           "around 0x011xxxxx, which look like runtime addresses rather than "
           "lengths, and an independent community description of this "
           "container says it stores its assets in a **linked list**. A list "
           "pointer is exactly what would sit where a chunk size sits and "
           "exactly why a tiling test refuses the file. Measurement and "
           "description agree; neither was derived from the other.\n"
           "**Read by `rwaudiobank` since 2026-09-03, and the `None` above is "
           "a baseline, not the answer.** The codec had read this container "
           "all along under its other two role names and declared only "
           "`.hwd`/`.lwd` in `Codec.ext`, which is the single field "
           "`_registry_codecs()` derives this column from — so the catalog "
           "said nobody read `.awd`, and `codecs.base.identify` then used "
           "that to veto the codec's own structural match. Measured over "
           "every `.awd` held (3,187 files, 2026-09-03): `identify` returned None "
           "on **3,187 of 3,187** before the repair and `rwaudiobank` on "
           "**3,187 of 3,187** after; of those, **2,433** yield a bank with "
           "waves and **754** do not. The 754 are **745 Xbox files** (every "
           "Burnout 3 and Revenge Xbox build; those banks are big-endian), "
           "4 PS2 prototype files, and 5 belonging to Criterion's *Black*, "
           "which is held as reference and is not Burnout. No `.awd` is PSP "
           "— that platform's `.hwd`/`.lwd` are a different format under "
           "the same suffix and it ships no `.awd` at all. Off-PS2 the "
           "Explorer now reports `BANK_EMPTY`, which is what `.hwd`/`.lwd` "
           "already do there, rather than “no codec”.\n"
           "**The two file counts here are two dates, not a disagreement.** "
           "880 `.awd`/`.hwd`/`.lwd` is the 2026-07-29 survey over 38 builds "
           "(266 + 307 + 307), and 651 PS2 + 49 Xbox + 180 PSP is that same "
           "population. The corpus is now 9,117 of them (3,187 + 2,965 + "
           "2,965, `knowledge/content_census.json` 2026-08-20 over 69,357 "
           "files; the same three counts in the 2026-09-17 census over "
           "70,247, which also splits `.awd` 2,433 / 754 as measured "
           "above). The UUID and tiling claims were never re-run at the "
           "larger denominator and are still 2026-07-29 statements"),
    Format(".hwd", "RenderWare Audio wave dictionary (high detail)", "audio",
           "OBS", None,
           "the same container as .awd at high detail -- the high/low pair is "
           "a role, not a format. Mean size 187.7 KB on PS2 (202 files) and "
           "609.5 KB on Xbox (15): these carry audio.\n"
           "**On PSP the extension is reused for something else, and the file "
           "sizes settle it.** Burnout Legends' 180 .hwd/.lwd files do not "
           "begin 0x0809, and they average **200 bytes (.hwd) and 33 bytes "
           "(.lwd)** -- far too small to hold samples. The audio moved to EA's "
           "BNKl banks (.hdt/.ldt/.sdt, 18.2/3.0/17.7 MB) and these two became "
           "descriptors pointing into them. Where a console file carries a "
           "codec UUID, the PSP files carry a constant 8-byte prefix "
           "00 01 00 00 44 00 46 AC with a varying tail -- the same signature "
           "that appears in .swd records.\n"
           "A community source states that PSP .hwd holds engine pitch "
           "information and .lwd the sounds themselves. The direction is right "
           "-- the PSP pair is metadata, not wave banks -- but the specific "
           "claim is refuted by measurement: a 33-byte mean leaves no room for "
           "sounds"),
    Format(".lwd", "RenderWare Audio wave dictionary (low detail)", "audio",
           "OBS", None, "see .hwd; the low-detail half of the same pair"),
    Format(".bgv", "Vehicle container (B3+)", "car", "SUP", None,
           "549 files across Burnout 3, Revenge, Dominator and Legends on four "
           "platforms -- the successor to Burnout 2's .rcx, and much wider in "
           "scope: mesh and LODs, texture data, deformation and physics "
           "configuration, and **pointers to external files** including the "
           "value database and the vehicle's own .hwd/.lwd audio. "
           "**The leading u32 is a version, not a count.** Measured here as "
           "0x17 (229 files), 0x1F (115), 0x15 (110) and six other values; the "
           "community's Burnout format documentation independently states that "
           "the first byte is the version and that 0x25 is Revenge on Xbox 360, "
           "which also reports those files as zlib-compressed. Two witnesses, "
           "one reading -- and it corrects this project's earlier guess that "
           "the word was a record count"),
    Format(".btv", "Vehicle container, earlier generation", "car", "SUP",
           None,
           "405 files; **the same leading-word distribution as .bgv** (0x17, "
           "0x15, 0x1F) on the same titles and platforms, which is the "
           "measurement behind the community's statement that BTV files are "
           "identical to BGVs and precede them. Recorded as corroboration "
           "rather than adoption: the distributions were measured here first "
           "and agree"),
    Format(".gin", "Ginsu engine-audio synthesis data", "audio", "INF", None,
           "180 files per build, Burnout Revenge on Xbox 360 only (1,260 across "
           "the seven held x360 builds; byte-identical set on all six retail "
           "pressings). Magic 'Gnsu' followed by the ASCII version '20' on 180 "
           "of 180.\n"
           "\n"
           "**Identified 2026-09-03 from B4Extern.pdb**, which had never been "
           "mined. The tag is not a Criterion prefix because it is not "
           "Criterion's: `Ginsu` is a namespace, and the PDB names its whole "
           "consumer API --\n"
           "    Ginsu::GinsuSynthData::BindToData(void*) -> bool\n"
           "    Ginsu::GinsuSynthData::DecodeBlock(int)          [private]\n"
           "    Ginsu::GinsuSynthData::GetSamples(int, int, short*) -> bool\n"
           "    Ginsu::GinsuSynthData::FrequencyToSample(float) const -> int\n"
           "    Ginsu::GinsuSynthData::CycleToSample(float) const -> int\n"
           "    Ginsu::GinsuSynthData::SampleToCycle(int) const -> float\n"
           "    Ginsu::GinsuSynthData::CyclePeriod(float) const -> float\n"
           "    Ginsu::GinsuSynthesis::{Construct, SetSynthData, StartSynthesis,\n"
           "        UpdateFrequency, GetCurrentPitch, StopSynthesis,\n"
           "        PacketCompletionCallback, GetMemblockSize}\n"
           "    CB4SoundEngineModelGinsu::{Prepare(CB4RaceCar*), Start, Update(float), Release}\n"
           "    CB4SoundEngineModelHybrid::kapcGinsuFileNames  (const char**)\n"
           "and two static constants, `Ginsu::GinsuSynthesis::ku32PacketSize` "
           "and `ku32MemblockSize`, which live in the executable rather than in "
           "the file.\n"
           "\n"
           "**What that makes it (inferred, from the signatures):** cycle-indexed "
           "granular synthesis for engine noise. `GetSamples` renders into a "
           "`short*`, so the output is 16-bit PCM; `SampleToCycle` / "
           "`CycleToSample` map between sample index and *engine cycle* rather "
           "than time; `FrequencyToSample` takes a float and returns a sample "
           "position, which is how RPM selects the grain. Two shipped strings "
           "corroborate the reading -- 'Map Rpm to Ginsu Range' and 'Loops "
           "follow Ginsu RPM' -- and a third, '%s/Ginsu%s', is the path "
           "template `kapcGinsuFileNames` fills.\n"
           "\n"
           "**Header, decoded (little-endian, on a big-endian console):** "
           "+0 8-byte banner 'Gnsu20\\0\\0'; +8 and +12 two IEEE floats that "
           "bracket the RPM range (1175.1 and 8960.2 on PVEH/HIGH/AS/CAR1AA); "
           "+28 reads 32000 on every file sampled, which is the sample rate. "
           "The naming is per-car and per-variant: pveh/high/<series>/Car<N><V><x>.gin.\n"
           "\n"
           "**Exactly what is unresolved:** the block encoding that "
           "`DecodeBlock` reads, and the meaning of the fields between +16 and "
           "+36, which differ between files rather than being constant. This is "
           "IDENTIFIED and STRUCTURALLY read at the header, not decoded at the "
           "payload -- 17 distinct file sizes over 180 files, so the payload is "
           "variable-length and its record boundary is not yet known."),
    Format(".arena", "Neko arena definition", "frontend", "OBS", None,
           "146 files, Burnout Dominator on PSP only. Magic 'Neko', then a u32 "
           "version of 1 on 146 of 146, two zero words, and the asset's own "
           "name as a NUL-terminated string at +0x10"),
    Format(".hdt", "EA BNKl sound bank (high detail)", "audio", "OBS", None,
           "magic 'BNKl' on 126 of 126, then {u16 minor=5, u16 major} and a "
           "table of increasing 32-bit offsets. PSP only, Dominator and "
           "Legends. The high/low/short triple .hdt/.ldt/.sdt is the same "
           "detail-role naming as .hwd/.lwd one generation earlier.\n"
           "**This is EA's sound format, not Criterion's** -- SDT/BNKL is "
           "described externally as Electronic Arts', and its arrival on PSP "
           "is the audible half of the acquisition: the PSP titles kept "
           "Criterion's file *names* and moved the audio itself onto EA "
           "middleware, which is why .hwd and .lwd shrink to a few hundred "
           "bytes on that platform"),
    Format(".ldt", "BNKl sound bank (low detail)", "audio", "OBS", None,
           "magic 'BNKl' on 90 of 90; see .hdt"),
    Format(".sdt", "BNKl sound bank (stream)", "audio", "OBS", None,
           "magic 'BNKl' on 85 of 85; see .hdt"),
    Format(".hwb", "DNBW wave bank (high detail)", "audio", "OBS", None,
           "magic 'DNBW' on 90 of 90, Burnout Revenge on Xbox 360 only, "
           "followed by big-endian offsets and ASCII bank names ('High', "
           "'gen_hud'). The tag is 'WBND' with its bytes reversed, which is "
           "what a little-endian fourcc looks like when the file that carries "
           "it is big-endian"),
    Format(".xwb", "DNBW wave bank (streamed)", "audio", "OBS", None,
           "magic 'DNBW' on 50 of 50; see .hwb. Not Microsoft's XACT .xwb "
           "despite the extension -- the magic is Criterion's"),
    Format(".swd", "PSP sound wave directory", "audio", "SUP", None,
           "47 files, Burnout Legends on PSP. No magic; a table of 16-byte "
           "records. The records contain the same 44 00 46 AC signature that "
           "sits where a codec UUID would be in PSP .hwd/.lwd, which is the "
           "evidence that the two belong to one PSP audio system"),
    Format(".mus", "RIFF WAVE music", "audio", "OBS", None,
           "standard RIFF/WAVE on 57 of 57 -- `fmt ` tag 0xFFFE "
           "(WAVE_FORMAT_EXTENSIBLE) at 44,100 Hz, then `fact` and `data`. "
           "Not a Criterion format: any audio tool opens these"),
    Format(".loc", "LOCH localization table", "text", "OBS", None,
           "magic 'LOCH' on 20 of 20 (Revenge and Dominator, three platforms), "
           "then a header word of 0x14, and a nested 'LOCI' index chunk. "
           "Header-plus-index is the whole shape; the strings follow"),
    Format(".esm", "Src Engine Model definition", "audio", "OBS", None,
           "**a text file.** All 38 open with a ';***' banner and the line "
           "';Src Engine Model Definition'. Burnout 1 only, PS2 and GameCube. "
           "`Src` here is the engine's own name -- Shiny Red Car, the first "
           "Burnout's development title, which is also where this SDK's name "
           "comes from. Nothing needs decoding; it needs displaying"),
    Format(".hsm", "Vehicle parameter records (HSM)", "parameters", "OBS", "hsmlsm",
           "The former model-shape interpretation is refuted by codecs.hsmlsm: "
           "158 HSM/LSM files contain fixed parameter records, not vertices or "
           "indices. Their possible engine-sound role remains a hypothesis."),
    Format(".lsm", "Vehicle parameter records (LSM)", "parameters", "OBS", "hsmlsm",
           "Same fixed parameter-record framing as HSM; no geometry is decoded. "
           "Field meanings and the possible engine-sound role remain unmeasured."),
    Format(".gcb", "GameCube asset bundle", "container", "SUP", None,
           "34 files, Burnout 1 GameCube only. A table of NUL-terminated "
           "asset names ('2pn', '2psr01', '2psr10') padded with 0xCCCCCCCC. "
           "The names match the .iop table on the PS2 side of the same build, "
           "so the two are the same manifest expressed per platform"),
    Format(".iop", "IOP asset manifest", "container", "SUP", None,
           "38 files, Burnout 1 PS2. ASCII asset names ('hard', 'comp', "
           "'coup') in a table; the GameCube build carries the same names in "
           ".gcb"),
    Format(".txd", "Texture dictionary (B3+)", "texture", "OBS", None,
           "144 files, Burnout 3 through Dominator, four platforms (25 when this row was written; the rest were extracted later -- **a file count is a fact about an extraction, not about a format**). **Not a "
           "RenderWare stream despite the conventional extension.** The 8-byte "
           "magic is `00 00 3C 54 81 ED DE BC`, or that whole run reversed on "
           "Xbox 360; read as a RenderWare chunk header it declares a vendor of "
           "5,520,384 and a 3 GB payload, so `rwstream` stopped claiming the "
           "extension on 2026-07-29. Criterion reused RenderWare's name for a "
           "format of their own"),
    Format(".prx", "PSP relocatable module", "system", "OBS", None,
           "PSP executables: 13 encrypted ('~SCE'), 12 plain ELF and 10 "
           "'~PSP'. Sony's format, not Criterion's"),
    Format(".pmf", "PSP movie", "video", "OBS", "psmf",
           "Sony's PSP movie container. Not a Criterion format"),
    Format(".at3", "ATRAC3 audio (PSP)", "audio", "OBS", None,
           "Sony's ATRAC3. Not a Criterion format"),
    Format(".xmv", "Xbox media video", "video", "OBS", None,
           "Microsoft's Xbox video container. Not a Criterion format.\n"
           "**The extension names two formats and the codec field must stay "
           "empty because of it.** 628 corpus files are the original Xbox "
           "container -- `xobX` at +12 -- and `codecs.xmv` reads them, "
           "selected by that tag; 540 more on the Xbox 360 discs are ASF, "
           "which opens with the ASF header GUID and needs no demux because "
           "it is already a standard container. Naming one codec here would "
           "route the other family to a reader that refuses it. "
           "**And the two do not add up to the name, which is the third "
           "thing it names.** 1,171 corpus basenames end `.xmv`, so 628 + "
           "540 leaves **3**, and all three are **zero bytes** -- "
           "`OVID/ALL_SW_N.XMV` on Burnout Revenge retail Xbox (Asia and "
           "NTSC-U) and `OVID/ALL_SW_P.XMV` on the PAL pressing. A shipped "
           "empty file is something the disc says, not a gap in a census. "
           "Symmetrically, the tag is not confined to the name: **631** "
           "files carry `xobX`, the other three being two `.old` and one "
           "`.new` backup suffix -- so the format's denominator is 631 and "
           "the extension's is 628. Measured by content 2026-08-19 over "
           "69,357 files. Re-measured 2026-11-13 after two builds joined: "
           "1,374 names, 759 tagged, 756 both, 615 ASF, and the same 3 "
           "zero-byte files."),
    Format(".m2v", "MPEG-2 video", "video", "OBS", "m2v",
           "standard MPEG-2 elementary stream, and the single largest media "
           "class in the corpus. The codec reads the stream -- dimensions, "
           "frame rate, duration, bit rate, profile and GOP structure -- and "
           "decodes no pictures; any player does that.\n"
           "**The extension is right for 341 of 383 corpus files and wrong "
           "for 42.** 26 are Sony's **DNAS 2 authentication module**: a "
           "2,048-byte wrapper over a complete PS2 ELF32 MIPS relocatable "
           "object with 3,733 symbols, on Burnout 3 and Burnout Legends -- "
           "including on Xbox and PSP discs, where a PS2 binary cannot run. "
           "13 more are Burnout Revenge files at entropy 8.000 and 3 are an "
           "unidentified fourth class. `core.identify` names them by content; "
           "`codecs.base.identify` no longer routes them here"),
    Format(".elf", "PS2 executable", "system", "OBS", None,
           "ELF32 MIPS R5900. Opened by `core.executable`, not by a codec -- "
           "an executable is not an asset and does not belong in the asset "
           "pipeline"),
]

#: The catalog above is the engine/middleware baseline: container, platform
#: and RenderWare formats that any Criterion PS2 title may carry. A title
#: profile may add or override entries for its own authored containers, so a
#: second title contributes formats as metadata rather than as a code edit.
_BY_EXT = {f.ext: f for f in _FORMATS}


def _title_formats():
    try:
        from . import title as _title
        return _title.default().formats or {}
    except Exception:                                    # noqa: BLE001
        return {}


#: The registry `_registry_codecs` read last with its answer, and the table
#: `_merged` made from that answer. Listing a game asks for 478 files' formats,
#: and each asked for the whole table again (2026-12-23).
_READ = ([], {})
_TABLE = (None, None)


def _registry_codecs():
    """`{ext: codec name}` — **who actually reads this**, asked of the codecs.

    The `codec` field on a `Format` row is a *hand-written copy* of something
    the codecs already declare in `Codec.ext`, and the module docstring above
    promises it "flips from None to the codec name as codecs land". It did not
    flip: measured 2026-08-03, `.bgv` (110 corpus files), `.bsm` and `.btv`
    were read by registered codecs and the catalog said nobody read them.
    Everything downstream that asks the catalog — `core.assetkind`'s decode
    coverage, `capability_report`'s "no codec claims this format yet" sentence
    -- was repeating that as fact.

    So the promise is kept by derivation instead of by discipline. A codec that
    declares an extension flips its catalog row by existing.

    Imported lazily: `codecs.base` imports this module, so a module-level
    import would be circular. Failure is silent and returns `{}` — the
    catalog must still label files when the codec package cannot load, which
    is the whole reason it exists.
    """
    try:
        from .. import codecs                              # noqa: F401
        from ..codecs import base as codec_base
    except Exception:                                      # noqa: BLE001
        return {}
    global _READ
    codecs_ = codec_base.registry()
    if codecs_ == _READ[0]:
        return _READ[1]
    out = {}
    for codec in codecs_:
        for ext in codec.ext:
            out.setdefault(ext.lower(), (codec.name, codec.title or codec.name))
    _READ = (codecs_, out)
    return out


def _merged():
    """Engine baseline overlaid with the active title's own formats."""
    extra = _title_formats()
    reg = _registry_codecs()
    if not extra and not reg:
        return _BY_EXT
    global _TABLE
    if not extra and _TABLE[0] is reg:
        return _TABLE[1]
    merged = dict(_BY_EXT)
    for ext, (name, title) in reg.items():
        base = merged.get(ext)
        if base is None:
            # A codec reads something the catalog has never named. Say so
            # rather than dropping it: an unlabelled row that decodes is still
            # more useful than no row, and it is a visible prompt to write the
            # catalog entry.
            merged[ext] = Format(ext, title, "",
                                 "OBS", name,
                                 "no catalog entry; the codec claims it")
        elif base.codec != name:
            merged[ext] = base._replace(codec=name)
    for ext, d in extra.items():
        base = merged.get(ext)
        merged[ext] = Format(
            ext,
            d.get("label", base.label if base else "unknown"),
            d.get("subsystem", base.subsystem if base else ""),
            d.get("grade", base.grade if base else "UNK"),
            d.get("codec", base.codec if base else None),
            d.get("note", base.note if base else ""))
    if not extra:
        _TABLE = (reg, merged)
    return merged


# ---------------------------------------------------------------- by name ----
# Some formats are not identified by their extension, and pretending otherwise
# is how 748 files end up in one bucket called ".dat".
#
# From Burnout 3 onward Criterion stopped giving world data typed extensions
# and started giving it **typed filenames inside a per-track folder**. The
# extension became `.dat` for everything and the role moved into the stem. The
# survey found the split immediately: `enviro`, `static`, `streamed` and
# `propinst` account for 678 of the 748 `.dat` files, 183 of them each for the
# first three, across four titles and five platforms.
#
# Two of those stems are the direct successors of Burnout 2's own world files,
# which is why they are worth naming even before anything decodes them:
#
#     Burnout 2            Burnout 3 and later
#     .pss  static world   static.dat
#     .psw  streamed world streamed.dat
#
# Measured, not assumed: the leading word of `streamed.dat` is 0x00000001 on
# 141 files and 0x01000000 on 37 — **the same value in two byte orders**, split
# exactly along PS2/PSP versus Xbox 360/GameCube. That is a fourth independent
# witness for the project's standing rule that byte order is platform-specific
# and never a format difference.
#
# **This paragraph used to close with "`propinst.dat` shows the same pattern at
# 0x02/0x03", and that reading is now refuted.** Re-measured 2026-09-03 over
# **all 1,067** `PROPINST.DAT` in the corpus, with the byte order decided by
# `muDataSize == filesize` rather than by the shape of the version word:
#
#     PS2 / PSP / Xbox   little-endian   muVersionNumber = 2   808 files
#     Xbox 360           big-endian      muVersionNumber = 3   259 files
#
# 2 and 3 are **two different revisions**, not one value in two orders — and
# the split is not PS2/PSP versus the rest either, because the original Xbox is
# little-endian and sits with PS2. What is true of this family is that the
# Xbox 360 branch is simultaneously big-endian and one revision ahead, which is
# a statement about that branch and not a fifth witness for the byte-order
# rule. The `streamed.dat` half of the paragraph is unaffected and still
# measured.
_BY_STEM = {
    "enviro": ("Track environment (B3+)", "world",
               "183 files across Burnout 3, Revenge, Dominator and Legends. "
               "No magic; the leading word varies. Role is named by the "
               "filename, which is how the engine addresses it"),
    "static": ("Track world, static (B3+)", "world",
               "183 files, 1.5 GB -- the largest single asset class after "
               "video. The successor to Burnout 2's .pss, by name and by role"),
    "streamed": ("Track world, streamed (B3+)", "world",
                 "183 files, 1.4 GB. The successor to Burnout 2's .psw. Its "
                 "leading word is 0x00000001 on 141 files and 0x01000000 on "
                 "37 -- one value, two byte orders, split by platform"),
    "propinst": ("Prop instances (B3+)", "world",
                 "**CB4TrackPropData, confirmed 2026-09-03 on 1,067 of "
                 "1,067.** An earlier reading had "
                 "this as a *hypothesis* -- the filename and "
                 "`CB4TrackPropData::muDataSize` *\"should settle it in one "
                 "read\"*. They do.\n"
                 "The 32-byte header from `mdebug` (`World/B4PropManager`, "
                 "identical in the 2005-07-14 Revenge and 2007-01-31 "
                 "Dominator stores) is `muVersionNumber`, `muDataSize`, four "
                 "array pointers (`mpaPropInstances`, `mpaPropMatrices`, "
                 "`mpaPropSetMetaData`, `mpaRouteMetaData`), then "
                 "`mu16NumTotalProps`, `mu16NumPropSets`, `mu16NumTrackProps` "
                 "and `mu8NumRoutes`. Read against the file, on **every** "
                 "`PROPINST.DAT` in the corpus:\n"
                 " * `muDataSize == filesize` in exactly one byte order -- "
                 "**1,067/1,067**;\n"
                 " * `mpaPropInstances == 32`, so the array starts where the "
                 "header ends -- 1,067/1,067. The pointers are **file-relative "
                 "byte offsets**, the `FixUp` convention, not addresses;\n"
                 " * `mpaPropMatrices - mpaPropInstances == "
                 "mu16NumTotalProps x 80` -- 1,067/1,067, and 80 is "
                 "`sizeof(CB4PropInstance)` taken from the type, not fitted;\n"
                 " * `mpaPropSetMetaData - mpaPropMatrices == "
                 "mu16NumTotalProps x 64` -- 1,067/1,067, and 64 is "
                 "`sizeof(CB4InstanceData)`. The file is therefore **exactly** "
                 "header + instances + matrices, closing with no slack.\n"
                 "**The instrument can fail, and the first predicate is not "
                 "what makes it fail.** Run over every `.dat` in the corpus "
                 "that is not a `PROPINST.DAT` -- **6,043 files** -- the full "
                 "chain is satisfied by **none**, and the same is true of the "
                 "**3,201** `ENVIRO.DAT`, `STATIC.DAT` and `STREAMED.DAT` "
                 "sharing a folder with one. But **162 of those 3,201 satisfy "
                 "`muDataSize == filesize`** -- all of them PSP `STATIC.DAT` "
                 "-- so the discrimination lives in predicates two through "
                 "five, not in a file-size coincidence. *(An earlier reading "
                 "here said the control scored 0 of 5 on 303 of 303 with "
                 "\"every one rejected at `muDataSize == filesize`\"; that "
                 "was three builds taken in walk order, and the clause about "
                 "the first predicate is refuted by the 162.)*\n"
                 "**Record level**, re-run over **all 484,648** instances in "
                 "all 1,067 files rather than a sample: `mu16MatrixIndex` is "
                 "in `[0, mu16NumTotalProps)` on every one and in fact equals "
                 "the record ordinal -- 484,648/484,648; `mu8PropTypeIndex` "
                 "takes 30 dense values 0-29 over the whole population, the "
                 "shape of an index into a `CB4PropType[]`.\n"
                 "**Four fields are unmeasured, and saying so is part of the "
                 "result.** `mu16NumPropSets` and `mu8NumRoutes` are **0 on "
                 "all 1,067**, so the prop-set and route predicates are "
                 "0-of-0 and prove nothing about `CB4PropSetMetaData` (4 B) or "
                 "`CB4RouteMetaData` (6 B); both pointers simply address "
                 "end-of-file. `mu8PropState` is 0 on all **484,648** "
                 "records. And `mu16NumTrackProps == mu16NumTotalProps` on "
                 "every file, so whatever distinguishes a *track* prop from a "
                 "*total* prop never fires in shipped data.\n"
                 "**`mSphere` is the fourth, and it was nearly published as "
                 "evidence.** All 64 bytes of it -- `CGtSphereTreeSphere`, "
                 "the first member of every `CB4PropInstance` -- are **zero "
                 "on 484,648 of 484,648** records, so each instance record "
                 "carries exactly four non-zero bytes and the sphere is filled "
                 "in at load time or not at all. A predicate that the leading "
                 "floats are *\"finite and under 20 km\"* therefore passes "
                 "on every record in the corpus and could not have failed on "
                 "any: it is a 0-of-0 wearing a denominator, and it is "
                 "recorded here as unmeasured rather than as confirmation. "
                 "The matrices are the control that makes this a finding "
                 "rather than a parse error -- all 484,648 `CB4InstanceData` "
                 "records are non-zero.\n"
                 "**One part of the hypothesis is refuted.** It read "
                 "`CB4TrackPropData` -> `CB4PropInstance[]` -> "
                 "`CB4PropType[]`; the header has no prop-type pointer and the "
                 "matrix array closes the file, so **`CB4PropType` is not in "
                 "this file** and its carrier is still unlocated. "
                 "`CB4PropType` is also **184 B in Revenge and 192 B in "
                 "Dominator** (Dominator adds `mbSigShort`), so a reader must "
                 "take the size from the build.\n"
                 "**Population**: 1,067 files over 44 builds -- 716 Revenge "
                 "(PS2, Xbox, Xbox 360), 351 Dominator (PS2, PSP) -- holding "
                 "484,648 prop instances. Per file 0 to 1,643 instances, 32 to "
                 "236,624 bytes; a 32-byte file is a valid empty header. The "
                 "earlier note here said *\"129 files\"*, which was a count of "
                 "one part of the corpus and is superseded"),
    "dreplayn": ("Demo replay, NTSC", "replay",
                 "Burnout 2 attract-mode replay; the n/p pair is NTSC/PAL and "
                 "the gcn/xbox suffixes are the same data per platform"),
    "dreplayp": ("Demo replay, PAL", "replay", "see dreplayn"),
    "lintron": ("Level intro camera, NTSC", "replay",
                "Burnout 2; paired with lintrop exactly as dreplayn is with "
                "dreplayp"),
    "lintrop": ("Level intro camera, PAL", "replay", "see lintron"),
    "vdb": ("Value database", "parameters",
            "the Value Database as a standalone file rather than embedded in "
            "a .bgv; Revenge and Dominator"),
    "vlist": ("Vehicle list", "parameters",
              "Burnout 3 onwards; small, paired with tlist"),
    "tlist": ("Track list", "parameters", "see vlist"),
    "stagehed": ("Stage header", "world", "Burnout 3, Legends and Revenge"),
    "prgdata": ("Progression data", "parameters",
                "Burnout 3, Legends and Revenge"),
    "loadsc": ("Loading screen", "texture", "Burnout Revenge; 20 files"),
}

#: Suffixes the engine appends to one logical asset to make a per-platform or
#: per-region variant. Stripping them before a stem lookup is what lets
#: `dreplaynxbox.dat` and `dreplayn.dat` resolve to the same role.
_STEM_SUFFIXES = ("gcn", "ngc", "xbox", "ps2", "psp")

#: The extensions stem-named assets actually carry. **Measured 2026-08-25**
#: over the whole of `Reversing/Source Files` — 68,395 files walked, 7,672
#: resolved by `stem_role`:
#:
#:     .dat  6,651      .bin    975      .xml     31
#:     .m2v      8      .xmv      5      .db       2
#:
#: and the last two rows of that table are **why this constant exists**. All
#: 13 `.m2v`/`.xmv` are `STATIC.M2V` and `STATIC.XMV` — Xbox and MPEG-2 videos
#: whose stem happens to be a track-world family name — and `describe()` put
#: the stem above the extension, so every one of them was reported as
#: *"Track world, static (B3+)"*. Their content says otherwise on all 13.
#:
#: The rule that fixes it needs no second list and is in `describe()`: **a stem
#: may answer only where the extension names no format.** This tuple is what
#: the *file dialog* offers, which is a different question — a user has to be
#: able to reach `STATIC.DAT` and `LOADSC1.BIN` without choosing All Files --
#: and it is stated with its denominator so the next person can re-run it.
STEM_EXTENSIONS = (".bin", ".dat", ".db", ".xml")


def stem_patterns():
    """Glob patterns for the extensions stem-named assets are found under.

    Deliberately **not** a claim that `.dat` is one format: it is at least
    eight, which is exactly why no kind may be rooted on it. It is a claim
    that a user who wants to open one should not have to select *All files*.
    """
    return ["*%s" % ext for ext in STEM_EXTENSIONS]


def stem_families():
    """`[(label, subsystem)]` — every role a filename stem can name."""
    return sorted({(label, subsystem)
                   for label, subsystem, _note in _BY_STEM.values()})


def stem_role(path):
    """(label, subsystem, note) for a filename whose *stem* names its role.

    Returns None when the stem is not one the corpus established. Digits and
    platform suffixes are stripped first, so `l0introngcn.dat` and
    `lintron.dat` reach the same entry.
    """
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    for suf in _STEM_SUFFIXES:
        if stem.endswith(suf):
            stem = stem[:-len(suf)]
    stem = "".join(ch for ch in stem if not ch.isdigit())
    return _BY_STEM.get(stem)


#: Extensions that name **two unrelated formats**, disambiguated by where the
#: file sits. Each entry is `ext -> (path fragment, label, subsystem, note)`.
#:
#: `.ac3` is the measured case and it is a good one. The catalog reads it as
#: *"Car model (Gen 0, AI, detail 3)"*, which is right for
#: `PLAYCARS/BUS/BUS.AC3`, and Burnout 1's three PS2 discs also ship
#: `Assets/AUDIO/AC3/TRACK1.AC3` .. `TRACK12.AC3` at ~25 MB each. Those are
#: **Dolby AC-3 audio**, and four independent witnesses say so:
#:
#:   * the AC-3 sync word `0x0B77`, byte-swapped to `77 0B` in the PS2's
#:     little-endian word order, at offset 8;
#:   * a **constant 6,144-byte stride** between sync words — the IEC 61937
#:     pack size used for AC-3 over S/PDIF;
#:   * the directory, `AUDIO/AC3`;
#:   * the stem, `TRACK<n>`, one per track.
#:
#: This is not academic. `core.assetclosure` treats `.ac3` as a vehicle entry
#: point, so the catalog's answer pulled **12 files x ~25 MB x 3 builds --
#: about 900 MB of audio** into a geometry-only view, which is precisely the
#: audio-hauling failure the closure rules were designed to avoid, arriving
#: through a mislabeled extension rather than through a bad rule.
#:
#: **The discriminator is the path, not a magic number, and that is deliberate**
#: -- `describe()` must stay a cheap question that never opens the file, because
#: the Explorer asks it for every entry in a listing.
_BY_PATH = {
    ".raw": ("/game_data/", "DS font glyph sheet", "font",
             "`font8x16.raw` and `menufont.raw` of Legends DS, the letters of "
             "a font at 8 bits per pixel (`codecs.dscontainer`). Burnout 1 on "
             "Xbox gives the extension to its sound effects"),
    ".db": ("/street/data/", "NFL Street 2 demo data (EA)", "foreign",
            "`STREET/DATA/MORE/STREAMED.DB` on Revenge PS2 discs: a tagged "
            "database (`codecs.streetdb`). Its stem named it a streamed track "
            "world, which it is not"),
    ".img": ("/apploader.img", "GameCube apploader (apploader.img)", "system",
             "The program a GameCube disc loads the game with. The extension "
             "is a PlayStation 2 module archive elsewhere."),
    ".map": ("/game_data/overlay/", "DS overlay tile map", "ds",
             "Legends DS overlay maps reference same-stem .chr tiles; the shared "
             "screen preview reads recorded tile indices, flips and palette banks. "
             "This path role does not describe linker maps elsewhere or establish "
             "native background priority."),
    ".ac3": ("/audio/", "Dolby AC-3 audio stream", "audio",
             "sync word 0x0B77 byte-swapped at +8, constant 6,144-byte pack "
             "stride. Burnout 1 PS2 ships 12 as AUDIO/AC3/TRACK<n>.AC3; the "
             "same extension is a Generation 0 AI car model elsewhere.\n"
             "**Measured 2026-08-06: it is IEC 61937, not a bare elementary "
             "stream.** The file opens `72 F8 1F 4E` -- the Pa/Pb preamble "
             "S/PDIF pass-through uses -- and the 6,144-byte stride is the "
             "IEC 61937 burst period for AC-3 at 48 kHz, not a property of "
             "AC-3 itself. `core.identify` matches the preamble, so the "
             "36 audio files are identified by content and the 90 vehicles "
             "under the same extension are not mistaken for them"),
}


#: **Roles for the files no extension or stem named (2026-10-23).** The format
#: census of the redesign program found 2,034 corpus files every rung below
#: answered with *"an extension carrying at least seven (six) formats"* or
#: nothing at all; a read-only classification gave each a role, mostly from
#: content checked on every file of its group (`references/format-census/
#: UNKNOWNS_ROLES.md` and `unknowns_roles.json` in that program's records:
#: 1,751 confirmed, 278 likely, 5 possible). These rules name those roles by
#: where the files sit. Like a stem, a rule speaks only where the extension
#: names no format, and it says how sure the role is. Measured before it
#: landed: over all 68,074 census paths the rules answer for exactly the 2,034
#: and change the description of no other file. The rules for the DS
#: cartridge's own files, the programs called after a serial, and the DVD
#: trailers came later (2026-12-24): nothing else had named those.
#:
#: Each entry: `(pattern on the lower-cased, /-separated path, label,
#: subsystem, note)`; the first match wins.
_BY_RULE = [
    (r"/(data|language/strings)/(global|head|main|cred)[a-z]{0,2}\d?\.bin$",
     "Localized string table", "text",
     "`08 03` tag, then an offset table: `0x10 + 4 x count` is the first "
     "offset; `model.b3strings` reads 480 of 564, and the other 84 are Xbox "
     "360 `LANGUAGE/STRINGS` tables stored big-endian (UTF-16BE). Burnout 3, "
     "Legends, Revenge, Dominator; confirmed on every file"),
    (r"/data/(track|vehicle)[es]\.bin$",
     "Per-track or per-vehicle name tables", "text",
     "Burnout 3 demo; magic `ec4e9eb0 fa2236b9`, an offset array of 1 to 77 "
     "string tables `model.b3strings` reads; confirmed"),
    (r"/fe/[^/]+\.bin$",
     "Front-end APT movie pack (`@y0&` container)", "frontend",
     "8-byte magic `@y0&...`, a count, a table at 0x40 of (name, data) "
     "offsets with names such as `main`; little-endian on PS2/Xbox, "
     "big-endian on Xbox 360. The directory parses on all 1,050 corpus files "
     "with the magic; the members (APT movie data) are not decoded. Revenge, "
     "Dominator; confirmed"),
    (r"/language/fonts/[^/]+\.bin$|/frontend/japfont\.bin$",
     "Bitmap font", "font",
     "glyph table (UTF-16 code points, floats) and an embedded atlas; tagged "
     "`v1.4` (byte order per platform), Burnout 2's `ver2`, or a face name "
     "(Dominator); likely"),
    (r"/tracks/replay\d+[np](old)?\.dat$",
     "Attract-mode replay recording (Burnout)", "replay",
     "`REPLAY<n><N|P>.DAT`: version 0x10 (big-endian on GameCube), then a "
     "frame count; confirmed on all 104"),
    (r"/tracks/(forward|reverse)/[^/]+/l?\d*replay\.dat$",
     "Attract or intro replay recording (Burnout 2)", "replay",
     "`REPLAY.DAT`, `L<n>REPLAY.DAT`: version 0x20; confirmed on all 28"),
    (r"/tracks/.*ghost\.dat$",
     "Ghost-car recording (Burnout, Xbox)", "replay",
     "version 1, a frame count, then 76-byte frames; likely"),
    (r"/netgui/(jis2ucs|ucs2jis)\.bin$",
     "JIS X 0208 / UCS-2 conversion table", "text",
     "65,536 little-endian u16 entries (U+3000 maps to 0x2121); confirmed"),
    (r"/(sound/dsp|audio/bin|data)/(dsstdfx|b\dxboxfx|b\ddistfx)\.bin$",
     "Xbox DirectSound DSP effects image", "audio",
     "0x804 zero bytes, then a 12-byte signature shared by all four titles; "
     "likely"),
    (r"/loadscrn\.bin$",
     "Loading-screen image pack", "texture",
     "a count, then (id, size, offset) records; images of 133,120 or 67,584 "
     "bytes. Burnout 3, Legends, Dominator; confirmed"),
    (r"/data/(prgdata[a-z]|diprgdat)\.bin$",
     "Progression data", "parameters",
     "Burnout 3 demo `PRGDATA?` (read by `model.prgdata`) and Dominator "
     "`DiPrgDat` (same root shape, not yet read)"),
    (r"/data/distahed\.bin$",
     "Stage header (Dominator)", "world",
     "`DiStaHed`: 102 stages, PS2 version 19 at +0x968, PSP version 11 at "
     "+0x314; read by `codecs.gen3tables`; confirmed"),
    (r"/data/dimpslst\.bin$",
     "Event-series list (Dominator)", "parameters",
     "`DiMPSLst`: 21 named records with ids; likely"),
    (r"/graphics/lion[a-z]*\.obj$",
     "Compiled D3DX9 effect (Xbox 360)", "shader",
     "not Wavefront OBJ: \"D3DX9.1 Effect Compiler\", vs_3_0/ps_3_0, the "
     "size field equals the file size minus 12; confirmed"),
    (r"/frontend/global\.grd$",
     "Front-end RAM image (Burnout 2 GameCube)", "frontend",
     "pre-relocated: absolute GameCube MEM1 pointers, texture-like blocks "
     "from +0x2000; likely"),
    (r"/game_data/(gametext|menutext)\.bin$",
     "Text table (Legends DS)", "text", "u32 offset array and strings; likely"),
    (r"/game_data/ford\d+_\d+\.dat$",
     "Ascending u16 table (Legends DS)", "parameters",
     "6,000 ascending values; meaning open (possible)"),
    (r"/network/auth_[a-z]+\.dat$",
     "Online authentication blob (Burnout 3 prototype)", "network",
     "64 KiB at 8.00 bits per byte, no strings; possible"),
    (r"/psp_game/sysdir/update/data\.bin$",
     "PSP firmware update archive (`PSAR`)", "system",
     "or a zero-filled placeholder of that name on some discs"),
    (r"/psp_game/sysdir/(boot\.bin|update/eboot\.bin)$",
     "PSP boot module", "system",
     "`SYSDIR/BOOT.BIN` is a plain ELF and `UPDATE/EBOOT.BIN` an encrypted "
     "module (`~PSP`) on most discs; a few carry zero-filled placeholders of "
     "those names. Content decides which"),
    (r"/psp_game/sysdir/eboot\.bin$", "PSP game executable (`EBOOT.BIN`)",
     "system", "encrypted (`~PSP`) on retail discs, a plain ELF on one "
     "prototype (census, by content)"),
    (r"/upload\.dat$", "PSP PBP package (`UPLOAD.DAT`)", "system",
     "opens `\\0PBP` (census, by content)"),
    (r"/eacn/eacn_disc\.bin$", "Executable module (ELF, `EACN`)", "system",
     "an ELF (census, by content)"),
    (r"(^|/)fst\.bin$", "GameCube file system table (`fst.bin`)", "system",
     "the disc's directory; `gen2streamed` misclaims these five by content"),
    (r"/value_database/extended\.dat$", "Value Database table (text)",
     "parameters", "quoted, comma-separated text (census, by content)"),
    (r"(^|/)umd_data\.bin$", "PSP UMD_DATA.BIN", "system",
     "disc id, hash and text record; confirmed"),
    (r"/kbooti\.bin$", "Encrypted PSP kernel module image", "system",
     "7.98 bits per byte from the first byte; likely"),
    (r"/sku\.bin$", "SKU flag (one byte)", "parameters", "likely"),
    (r"(^|/)(boot|bi2)\.bin$", "GameCube disc header (`boot.bin`, `bi2.bin`)",
     "system", "confirmed"),
    (r"/psp_game/usrdir/vtwt/",
     "Virtua Tennis: World Tour demo data (Sega)", "foreign",
     "on the Legends PSP demo disc; confirmed"),
    (r"/psp_game/usrdir/rd2demo/",
     "TOCA Race Driver 2 demo data (Codemasters)", "foreign",
     "on the Legends PSP demo disc: TIFF images, an INI, files encrypted "
     "with a fixed key; confirmed"),
    (r"/psp_game/usrdir/lemmings/", "Lemmings demo data", "foreign",
     "on the Legends PSP demo disc: level data and raw PS-ADPCM; confirmed"),
    (r"/psp_game/usrdir/mercury/", "Mercury demo data", "foreign",
     "on the Legends PSP demo disc: `.paq` archives and `.msc` sample "
     "banks; confirmed"),
    (r"/psp_game/usrdir/medievil/", "MediEvil Resurrection demo data",
     "foreign", "on the Legends PSP demo disc: a `TOCS` archive; confirmed"),
    (r"/psp_game/usrdir/uces\d+/", "WipEout Pure demo data", "foreign",
     "on the Legends PSP demo disc: `.wad` archives; confirmed"),
    (r"/nfsunder/", "Need for Speed: Underground demo data (EA)", "foreign",
     "carried on Burnout 3 PS2 discs; `ZDIR.BIN` indexes `ZZDATA<n>.BIN`; "
     "confirmed"),
    (r"/street/data/.*\.dat$", "NFL Street 2 demo data (EA)", "foreign",
     "`TERF` files carried on Revenge PS2 discs; confirmed"),
    (r"/cartridge/arm[79]\.bin$", "Nintendo DS program (ARM9, ARM7)",
     "system", "the two programs the cartridge header names"),
    (r"/cartridge/banner\.bin$", "Nintendo DS title banner", "system",
     "the icon and the names the console's menu shows"),
    (r"/cartridge/f[an]t\.bin$", "Nintendo DS file table", "system",
     "where the cartridge's files are, and what they are called"),
    (r"/cartridge/header\.bin$", "Nintendo DS cartridge header", "system",
     "512 bytes at the start of the cartridge"),
    (r"/s[a-z]{3}_\d{3}\.\d\d$",
     "PlayStation 2 / PSP (MIPS) executable (ELF32 MIPS)", "system",
     "the program a PlayStation 2 disc starts, called after its serial"),
    (r"/video_ts/[^/]+\.vob$", "MPEG program stream (Sony PSS / DVD)",
     "video", "a DVD-Video title or menu"),
    (r"/video_ts/[^/]+\.(ifo|bup)$", "DVD-Video chapter and menu table",
     "video", "`.BUP` is the same table once more"),
    (r"\.(txt|ini)$", "Plain text", "text", "standard"),
]


def rule_role(path):
    """(label, subsystem, note) from `_BY_RULE`, or None."""
    import re
    probe = "/" + path.replace("\\", "/").lower().lstrip("/")
    for pattern, label, subsystem, note in _BY_RULE:
        if re.search(pattern, probe):
            return (label, subsystem, note)
    return None


def path_role(path):
    """(label, subsystem, note) when an extension's meaning depends on where
    the file is, or `None`.

    Checked **before** the stem and the extension, because it is the only one
    of the three that can overrule a catalog entry that is otherwise
    correct.
    """
    import os
    ext = os.path.splitext(path)[1].lower()
    rule = _BY_PATH.get(ext)
    if rule is None:
        return None
    fragment, label, subsystem, note = rule
    probe = "/" + path.replace("\\", "/").lower().lstrip("/")
    return (label, subsystem, note) if fragment in probe else None


def describe(path):
    """(label, subsystem, note, how) — the best description of one file.

    The catalog is keyed by extension, and for two extensions that is the wrong
    key: `.dat` is at least six formats and `.bin` several more, so `by_ext`
    correctly returns nothing and the audit correctly reported 1,059 files as
    *"nothing in the catalogue describes this extension"*.

    But `stem_role` already resolved 795 of the 807 `.dat` files into `Track
    world, static (B3+)` and the rest — the knowledge existed and the **label
    path did not use it**. That is technical debt of the most annoying kind: a
    user told "unknown" about a file the SDK can name.

    So: **path first, stem second, extension third.** `how` says which
    answered, because a description that came from a filename convention is
    weaker evidence than one that came from a magic number, and a reader is
    entitled to know which.

    Path comes first because it is the only one that overrules a catalog
    entry which is otherwise *correct*: `.ac3` genuinely is a Generation 0 AI
    car model, and it is also Dolby AC-3 audio when it sits under `AUDIO/`.
    See `_BY_PATH`.

    **Corrected 2026-08-25: a stem may answer only where the extension names
    no format.** The stem rung sat unconditionally above the extension rung,
    so the 8 `STATIC.M2V` and 5 `STATIC.XMV` in this corpus — videos whose
    filename happens to be a track-world family name — were every one of them
    described as *"Track world, static (B3+)"*. Content settles all 13 the
    other way (`MPEG-2 video elementary stream`, `Xbox video (XMV)`).

    The guard is `by_ext`, not a list of excluded extensions, which is what
    keeps it to one owner: a stem convention is evidence about a filename and
    a cataloged extension is evidence about a format, so the weaker witness
    may only speak where the stronger one is silent. `.dat`, `.bin`, `.xml`
    and `.db` are silent — that is why those families needed a stem resolver
    in the first place — and nothing else changes.
    """
    by_path = path_role(path)
    if by_path is not None:
        return by_path + ("path",)
    ext = os.path.splitext(path)[1]
    f = by_ext(ext)
    role = stem_role(path)
    if role is not None and f is None:
        return (role[0], role[1], role[2], "filename")
    if f is not None:
        return (f.label, f.subsystem, f.note, "extension")
    # A `_BY_RULE` role outranks the registry only where the registry says
    # no more than "a mixture" or "unknown"; an extension it RECOGNIZES as a
    # format (an EA BIGF archive, an AFS archive) keeps that answer.
    from . import formatregistry           # local: formatregistry imports nothing here
    rec = formatregistry.get(ext)
    if rec is None or rec.status in ("unclassifiable", "unknown"):
        rule = rule_role(path)
        if rule is not None:
            return rule + ("path",)
    return _from_registry(ext)


def _from_registry(ext):
    """Last resort: what the *ignorance* registry knows about this extension.

    `core.formatregistry` exists to record formats nobody has decoded, and on
    2026-08-01 it absorbed 113 extensions — 4,072 files, 19.4% of the corpus --
    that this catalog had never heard of. Those entries carry a label, a
    family and a status, which is strictly more than the "unknown" a user was
    being shown.

    **Reading the registry rather than copying its labels here is the point.**
    The project's standing rule is to state a connection once: duplicating the
    names would create two tables that drift, and the last time a fact lived in
    two places the disagreement is what shipped. So the registry owns *why we
    do not understand this*, the catalog owns *what a decoder should do with
    it*, and neither restates the other.

    `how` is `"registry"` so a caller can tell this apart from a magic-number
    identification. It is deliberately the weakest of the three: an entry may
    say no more than that the format exists and nobody has looked.
    """
    from . import formatregistry           # local: formatregistry imports nothing here
    rec = formatregistry.get(ext)
    if rec is None:
        return None
    note = rec.note or (rec.claims[0].text if rec.claims else "")
    return (rec.label, rec.family, note, "registry")


def by_ext(ext):
    return _merged().get(ext.lower())


def all_formats():
    """Every known format, **alphabetically by its displayed extension**.

    This used to return declaration order — the order the codecs happened to be
    written in — followed by anything else sorted. A reader cannot predict
    that, and two callers that each re-sorted differently produced two orders
    for one catalog.

    Sorting belongs here, once, because this is the shared layer every listing
    reads. **No caller may re-sort**: `test_core` asserts this order is already
    correct so a panel that sorts again is doing redundant work at best and
    disagreeing at worst.
    """
    m = _merged()
    return [m[e] for e in sorted(m, key=lambda e: (e or "").lower())]


def label_for(path):
    import os
    f = _merged().get(os.path.splitext(path)[1].lower())
    return f.label if f else "unknown"
