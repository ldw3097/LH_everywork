#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export PATH="$PWD/.build-tools/llvm-mingw-20261215-ucrt-macos-universal/bin:$PATH"
export CC_x86_64_pc_windows_gnullvm=x86_64-w64-mingw32-clang
export AR_x86_64_pc_windows_gnullvm=x86_64-w64-mingw32-ar
export CARGO_TARGET_X86_64_PC_WINDOWS_GNULLVM_LINKER=x86_64-w64-mingw32-clang
mkdir -p target/static-win
cp "$(dirname "$(command -v x86_64-w64-mingw32-clang)")/../x86_64-w64-mingw32/lib/libunwind.a" target/static-win/
export CARGO_TARGET_X86_64_PC_WINDOWS_GNULLVM_RUSTFLAGS="-L native=$PWD/target/static-win -C link-arg=-static"
cargo build --offline --locked -p everywork --release --target x86_64-pc-windows-gnullvm
