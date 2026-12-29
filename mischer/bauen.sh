#!/usr/bin/env bash
# Baut das Audio-Programm. Laedt beim ersten Mal RNNoise und die WebRTC-Header nach ~/mischer-bau (ohne sudo).
set -euo pipefail
cd "$(dirname "$0")"
HIER="$PWD"; BAU="$HOME/mischer-bau"; W="$BAU/libs/usr/include"
RNNOISE_STAND=70f1d256acd4b34a572f999a05c87bf00b67730d
OPT="-O3 -march=x86-64-v3 -Wall -Wextra"
mkdir -p "$BAU"
grep -qw avx2 /proc/cpuinfo || { echo "FEHLER: Dieser Prozessor hat kein AVX2 (noetig: Intel ab 2013, AMD ab 2015)." >&2; exit 1; }

if [ ! -d "$W/webrtc-audio-processing-1" ] || [ ! -d "$W/absl" ]; then
    (cd "$BAU" && apt-get download libwebrtc-audio-processing-dev libabsl-dev && for d in *.deb; do dpkg -x "$d" libs; done)
fi
if [ ! -f "$BAU/librnnoise.a" ]; then
    [ -d "$BAU/rnnoise" ] || git clone -q https://github.com/xiph/rnnoise.git "$BAU/rnnoise"
    cd "$BAU/rnnoise"
    git checkout -q "$RNNOISE_STAND"
    HASH="$(cat model_version)"
    curl -fsSL -o modell.tar.gz "https://media.xiph.org/rnnoise/models/rnnoise_data-$HASH.tar.gz"
    echo "$HASH  modell.tar.gz" | sha256sum -c -
    tar xof modell.tar.gz
    for f in denoise rnn pitch kiss_fft celt_lpc nnet nnet_default parse_lpcnet_weights rnnoise_data rnnoise_tables; do
        gcc -O3 -march=x86-64-v3 -w -Iinclude -Isrc -c "src/$f.c" -o "$BAU/rn_$f.o" &
    done
    wait
    ar rcs "$BAU/librnnoise.a" "$BAU"/rn_*.o
    cd "$HIER"
fi
g++ $OPT -Wno-unused-parameter -std=c++17 -DWEBRTC_LIBRARY_IMPL -DWEBRTC_POSIX \
    -I"$W/webrtc-audio-processing-1" -I"$W" -c aec.cpp -o "$BAU/aec.o"
gcc $OPT -I"$BAU/rnnoise/include" -c mischer.c -o "$BAU/mischer.o"
g++ -o mischer.neu "$BAU/mischer.o" "$BAU/aec.o" "$BAU/librnnoise.a" \
    -l:libwebrtc-audio-processing-1.so.3 -lasound -lm -lpthread
mv mischer.neu mischer
