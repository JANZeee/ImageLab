#!/usr/bin/env bash
# Cross-compile ImageLab's standalone video helper on Linux or WSL.
# Ubuntu 22.04: build-essential gcc-mingw-w64-x86-64-win32 pkg-config nasm curl xz-utils bzip2
# Run: bash scripts/build_ffmpeg_windows.sh /mnt/d/imagelab-build/ffmpeg
# The source/ directory from the portable archive also works offline as input.
set -euo pipefail
out=$(realpath -m "${1:?Pass an FFmpeg output directory}")
mkdir -p "$out/source"
docs=${MINGW_DOCS:-/usr/share/doc}
cp "$docs/mingw-w64-common/copyright" "$out/mingw-w64.txt"
cp "$docs/gcc-mingw-w64-base/copyright" "$out/gcc-runtime.txt"
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
cd "$scratch"
jobs=${JOBS:-8}

fetch() {
    local file="$out/source/$1" url="$2" hash="$3"
    if [[ ! -f $file ]]; then
        curl --fail --location --retry 3 --proto '=https' -o "$1" "$url"
        echo "$hash  $1" | sha256sum --check -
        cp "$1" "$file"
    fi
    echo "$hash  $file" | sha256sum --check -
    tar -xf "$file"
}
commit=b35605ace3ddf7c1a5d67a2eb553f034aef41d55
fetch x264-b35605ac.tar.bz2 "https://code.videolan.org/videolan/x264/-/archive/$commit/x264-$commit.tar.bz2" \
    6eeb82934e69fd51e043bd8c5b0d152839638d1ce7aa4eea65a3fedcf83ff224
fetch ffmpeg-9.0.2.tar.xz https://ffmpeg.org/releases/ffmpeg-9.0.2.tar.xz \
    8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e

# Only link x264 and Windows system libraries. No external runtime or network I/O.
export SOURCE_DATE_EPOCH=1789699562
export PKG_CONFIG_LIBDIR="$scratch/prefix/lib/pkgconfig"
export PKG_CONFIG_PATH=""
cross=x86_64-w64-mingw32-
cd "x264-$commit"
./configure --host=x86_64-w64-mingw32 --cross-prefix="$cross" --prefix="$scratch/prefix" \
    --enable-static --disable-cli --disable-opencl --disable-avs --disable-lavf --disable-ffms
make -j"$jobs" install-lib-static
cd ../ffmpeg-9.0.2
./configure --target-os=mingw32 --arch=x86_64 --cross-prefix="$cross" --pkg-config=pkg-config \
    --disable-autodetect --disable-network --disable-debug --disable-doc --disable-ffplay --disable-ffprobe \
    --disable-everything --enable-gpl --enable-libx264 --enable-static --extra-ldflags="-static -Wl,--no-insert-timestamp" \
    --enable-protocol=file,pipe,fd --enable-demuxer=mov,matroska,avi,rawvideo,h264,hevc,wav,mp3,aac \
    --enable-muxer=mov,mp4,rawvideo,image2pipe,null --enable-parser=h264,hevc,vp8,vp9,mpeg4video,aac,mpegaudio,opus,vorbis \
    --enable-decoder=h264,hevc,vp8,vp9,mpeg4,mjpeg,rawvideo,aac,mp3,opus,vorbis,pcm_s16le,pcm_f32le \
    --enable-encoder=libx264,rawvideo,aac,pcm_s16le,wrapped_avframe \
    --enable-filter=scale,format,fps,trim,atrim,aresample,aformat,hflip,vflip,transpose,rotate,crop,pad,null,anull
make -j"$jobs" ffmpeg.exe
cp ffmpeg.exe "$out/ffmpeg.exe"
cd "$out"
sha256sum ffmpeg.exe | tee ffmpeg.sha256
