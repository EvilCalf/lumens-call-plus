#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p native
cd native
checkout() {
    local path=$1 url=$2 sha=$3
    if [[ ! -d "$path/.git" ]]; then
        git init -q "$path"
        git -C "$path" remote add origin "$url"
    fi
    if [[ "$(git -C "$path" rev-parse HEAD 2>/dev/null || true)" != "$sha" ]]; then
        git -C "$path" fetch --depth 1 origin "$sha"
        git -C "$path" checkout --detach "$sha"
    fi
}
checkout core https://github.com/edo9300/ygopro-core.git e7f3e9b461c09c1aca63a291883bb33ac21d6f58
checkout scripts https://github.com/ProjectIgnis/CardScripts.git ea5b45a459a494dfca113ead81d98c5e9cc03b61
git -C core submodule update --init --depth 1 lua/src
cd core
shopt -s nullglob
sources=(*.cpp RNG/*.cpp)
for file in lua/src/*.c; do
    case "${file##*/}" in
        lbitlib.c|lcorolib.c|ldblib.c|linit.c|loadlib.c|loslib.c|ltests.c|lua.c|luac.c|lutf8lib.c|onelua.c) continue ;;
    esac
    sources+=("$file")
done
"${CXX:-g++}" -O2 -std=c++17 -fPIC -shared -fno-rtti -DNDEBUG -DOCGCORE_EXPORT_FUNCTIONS \
    -I lua/src -include lua/luaconf-customize.h -Wl,--no-undefined -x c++ "${sources[@]}" -o ../libocgcore.so
cd ../..
python3 native_play.py --pool basic --games 2 --start 900000 --check
