#!/bin/sh
# Build SRC's FFmpeg from an unpacked, unmodified FFmpeg source tree.
#
#     sh build.sh SOURCE_DIR OUTPUT_EXE
#
# Run it in an MSYS2 UCRT64 shell with the packages make, diffutils, pkgconf,
# mingw-w64-ucrt-x86_64-gcc and mingw-w64-ucrt-x86_64-nasm. Both paths must be
# ASCII-only: native build tools fail on other characters. acquire.py beside
# this file downloads the source, checks its SHA-256, and runs this script.
#
# The configuration is LGPL v2.1 or later: no --enable-gpl, --enable-nonfree
# or --enable-version3, and no external library at all (--disable-autodetect).
# Only what SRC uses is enabled; srcsdk/core/ffmpeg.py lists it as REQUIRED.
# The same source and toolchain give the same bytes, in any folder: the PE
# header's time stamp is the only clock in the executable, and
# --no-insert-timestamp keeps the linker from writing it while
# SOURCE_DATE_EPOCH=0 keeps strip from writing it again (measured 2026-10-23:
# two builds in two folders differed in that field and its checksum alone).
set -e
export SOURCE_DATE_EPOCH=0
src=$1
out=$2
if [ -z "$src" ] || [ -z "$out" ]; then
    echo "usage: sh build.sh SOURCE_DIR OUTPUT_EXE" >&2
    exit 2
fi
export PATH=/ucrt64/bin:/usr/bin
cd "$src"
./configure \
  --disable-everything --disable-gpl --disable-nonfree --disable-version3 \
  --disable-autodetect --enable-w32threads \
  --disable-programs --enable-ffmpeg --disable-doc --disable-network \
  --disable-avdevice --disable-debug \
  --enable-static --disable-shared \
  --extra-ldflags="-static -Wl,--no-insert-timestamp" \
  --extra-version=srcsdk-lgpl \
  --enable-protocol=pipe,file \
  --enable-decoder=wmav1,wmav2,wmapro,wmalossless,atrac3,atrac3al,atrac3p,atrac3pal,xma1,xma2,ac3,pcm_s16le,wmv3,vc1,mpeg2video \
  --enable-encoder=pcm_s16le,pam \
  --enable-demuxer=asf,asf_o,wav,ac3,spdif,mpegvideo \
  --enable-muxer=wav,image2pipe,ac3,mp4,matroska,null \
  --enable-parser=ac3,vc1,xma,mpegvideo \
  --enable-bsf=null \
  --enable-filter=thumbnail,scale,format,null,trim,aresample,aformat,anull,atrim
make -j"$(nproc)" ffmpeg.exe
strip -o "$out" ffmpeg.exe
