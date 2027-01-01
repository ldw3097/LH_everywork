#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export PATH="$PWD/.build-tools/wasm-bindgen-0.2.131-aarch64-apple-darwin:$PATH"
cargo build --offline --locked -p lh-wasm --target wasm32-unknown-unknown --release
wasm-bindgen target/wasm32-unknown-unknown/release/lh_wasm.wasm --target web --out-dir web/pkg --no-typescript
