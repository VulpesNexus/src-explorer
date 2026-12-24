# FFmpeg for SRC

SRC decodes WMA, ATRAC3, ATRAC3plus, Xbox 360 XMA, and AC-3 sound, and draws the poster frame of an Xbox 360 `.xmv` movie, by running FFmpeg as a separate program (`srcsdk/core/ffmpeg.py`). A release ships the copy described here as *tools/ffmpeg/ffmpeg.exe* beside the program, which is where that module looks. It is a minimal build of unmodified FFmpeg source that holds only the components SRC uses, under the GNU Lesser General Public License, version 2.1 or later.

The repository never holds *ffmpeg.exe*. *acquire.py* builds it from source and checks it.

## What it is

| | |
|---|---|
| FFmpeg release | 9.0.2, *https://ffmpeg.org/releases/ffmpeg-9.0.2.tar.xz* |
| Source SHA-256 | `8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e` |
| Source signature | Good signature by the FFmpeg release signing key, `FCF9 86EA 15E6 E293 A564 4F10 B432 2F04 D676 58D8` (checked 2026-10-23 against *ffmpeg-9.0.2.tar.xz.asc*) |
| Modifications | none |
| License | LGPL v2.1 or later: *LICENSE* is FFmpeg's *COPYING.LGPLv2.1*, *FFMPEG-LICENSE.txt* is FFmpeg's *LICENSE.md*, byte for byte |
| Executable | *ffmpeg.exe*, 6,233,600 bytes, SHA-256 `6791c45adde1314369162cb2cf57387ef25dd9ae01a1e30b5d38b9bea08f5102`; Windows x64, statically linked, importing only Windows system libraries (the Universal C Runtime, *kernel32*, *bcrypt*, *shell32*) |
| Linked in | parts of the mingw-w64 C runtime, winpthreads, and GCC's *libgcc*: *LICENSES/MINGW-W64-RUNTIME.txt* in a release holds their terms, which ask for their notices and nothing else |
| Toolchain | MSYS2 UCRT64: `mingw-w64-ucrt-x86_64-gcc` 16.2.0-6, `mingw-w64-ucrt-x86_64-binutils` 2.47-4, `mingw-w64-ucrt-x86_64-nasm` 3.02-1, `mingw-w64-ucrt-x86_64-crt` 14.0.0.r495.g63ebe6cdb-1, `mingw-w64-ucrt-x86_64-winpthreads` 14.0.0.r495.g63ebe6cdb-2, `make` 4.4.1-3 |

*ffmpeg-buildconf.txt* and *ffmpeg-L.txt* are the executable's own `-buildconf` and `-L` output.

## Configure line

```
./configure --disable-everything --disable-gpl --disable-nonfree --disable-version3
  --disable-autodetect --enable-w32threads
  --disable-programs --enable-ffmpeg --disable-doc --disable-network
  --disable-avdevice --disable-debug
  --enable-static --disable-shared
  --extra-ldflags='-static -Wl,--no-insert-timestamp'
  --extra-version=srcsdk-lgpl
  --enable-protocol=pipe,file
  --enable-decoder=wmav1,wmav2,wmapro,wmalossless,atrac3,atrac3al,atrac3p,atrac3pal,xma1,xma2,ac3,pcm_s16le,wmv3,vc1,mpeg2video
  --enable-encoder=pcm_s16le,pam
  --enable-demuxer=asf,asf_o,wav,ac3,spdif,mpegvideo
  --enable-muxer=wav,image2pipe,ac3,mp4,matroska,null
  --enable-parser=ac3,vc1,xma,mpegvideo
  --enable-bsf=null
  --enable-filter=thumbnail,scale,format,null,trim,aresample,aformat,anull,atrim
```

The executable states the same line itself (*ffmpeg-buildconf.txt*, or `ffmpeg -version`); it reports itself as `ffmpeg version 9.0.2-srcsdk-lgpl`.

No `--enable-gpl`, `--enable-nonfree`, or `--enable-version3`, and no external library: `--disable-autodetect` keeps the build from picking up zlib, iconv, or anything else it finds. It contains:

| Kind | Components | Used by |
|---|---|---|
| Decoders | `wmav1`, `wmav2`, `wmapro`, `wmalossless` | ASF `.wma`/`.xmv` and Xbox XACT banks (`codecs/asf.py`, `codecs/xwb.py`) |
| | `atrac3`, `atrac3plus` (and the `atrac3al`, `atrac3plusal` lossless variants) | PSP RIFF `.at3` (`codecs/riff.py`) |
| | `xma1`, `xma2` | Xbox 360 XACT banks (`codecs/xwbx360.py`) |
| | `ac3` | IEC 61937 `.ac3` (`codecs/iec61937.py`) |
| | `pcm_s16le` | WAV round trips (`tests/test_ffmpeg.py`) |
| | `wmv3` (with `vc1`, which it is built on) | `.xmv` poster frames (`ffmpeg.frame`) |
| | `mpeg2video` | stream parameters for an MPEG-2 remux, not used by SRC Explorer |
| Demuxers | `asf_o`, `wav`, `ac3`, `asf`, `spdif`, `mpegvideo` | the `input_format`s the codecs pass; `spdif` for `test_iec61937`'s oracle; `mpegvideo` for the remux |
| Muxers | `wav`, `image2pipe`, `ac3`, `null`, `mp4`, `matroska` | decoded sound, poster frames, the spdif oracle, the remux |
| Encoders | `pcm_s16le`, `pam` | decoded sound, poster frames |
| Filters | `thumbnail`, `scale`, `format`, `null`, `trim`, `aresample`, `aformat`, `anull`, `atrim` | the poster frame's `-vf` and the conversions FFmpeg inserts itself; the program adds `crop`, `hflip`, `vflip`, `rotate`, and `transpose` for its own autorotation |
| Parsers | `ac3`, `vc1`, `xma`, `mpegvideo` | the demuxers above |
| Protocols | `pipe`, `file` | stdin and stdout, and the remux's temporary file |

`srcsdk/core/ffmpeg.py` lists, as `REQUIRED`, the subset SRC cannot work without. The remux components are extra: SRC Explorer does not use them and writes its *.mkv* files itself (`srcsdk/core/matroska.py`).

## Building it

1. Get MSYS2: its base archive (*msys2-base-x86_64-latest.tar.xz* from the msys2-installer releases) unpacked into any ASCII-only folder works, with no administrator rights. Start its shell once, and install the toolchain: `pacman -S --needed make diffutils pkgconf mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-nasm`. A current MSYS2 gives newer runtime packages than the ones in the table, and a newer runtime gives different bytes. To reproduce the pinned executable, put the four runtime packages back to the recorded versions from the MSYS2 archive before building (done on 2026-11-13, when the current runtime was `14.0.0.r598`; the result matched the pinned SHA-256): `pacman -U` the packages `mingw-w64-ucrt-x86_64-crt-14.0.0.r495.g63ebe6cdb-1`, `mingw-w64-ucrt-x86_64-headers-14.0.0.r495.g63ebe6cdb-1`, `mingw-w64-ucrt-x86_64-libwinpthread-14.0.0.r495.g63ebe6cdb-2`, and `mingw-w64-ucrt-x86_64-winpthreads-14.0.0.r495.g63ebe6cdb-2` (each `-any.pkg.tar.zst`) from *https://repo.msys2.org/mingw/ucrt64/*.
2. From the folder that holds *srcsdk* (the source archive of a release has it at the top), run `python tools/ffmpeg/acquire.py --build --msys2 <MSYS2 folder>`. It downloads the source, refuses it unless its SHA-256 is the one above, builds it with *build.sh* in an ASCII-only temporary folder, checks the result, and installs *ffmpeg.exe* here only if its SHA-256 is the one pinned in *acquire.py*.
3. `python tools/ffmpeg/acquire.py --check` verifies an installed copy: the pinned SHA-256, the license as the executable states it, every component SRC needs, and the two records above.

By hand: unpack the tarball in an ASCII-only folder and run `sh build.sh ffmpeg-9.0.2 "$PWD/ffmpeg.exe"` in an MSYS2 UCRT64 shell. A different GCC or binutils version gives a working executable with different bytes; *acquire.py* then refuses to install it unless given `--repin`.

## Source

The corresponding source is the unmodified FFmpeg 9.0.2 release named above, published by the FFmpeg project at *https://ffmpeg.org/releases/*, together with *build.sh*, which is the complete build. An SRC release carries the same archive beside its download, because section 4 of the LGPL 2.1 asks for the source from the same place as the executable: *LICENSES/THIRD-PARTY-SOURCE.txt* names it, with its SHA-256.

You may replace *ffmpeg.exe* with your own build, or point the `SRC_FFMPEG` environment variable at any FFmpeg executable, which SRC then uses instead of the copy here.

## The release gate

`srcsdk.core.ffmpeg.bundle_problems` reads the executable's `-buildconf` and `-L` and refuses anything that is not LGPL v2.1+ or lacks a component in `REQUIRED`; `srcsdk.tools.rcbuild` refuses a release on any finding, and `srcsdk.tests.test_ffmpeg`, in the project's own repository, runs the same check on the copy here. The other tests this page names are there too.
