#!/bin/sh
# Build, package and anchor the Tbrowser helper bundle (REQ-115).
#
# The bundle under experiments/cef-browser/target/ is git-ignored and is erased
# by `cargo clean` or disk cleanup. When the main app cannot find it, it falls
# back to the old WebKit workspace — which looks like the code was rolled back.
# So every build also refreshes a stable copy under the data root, which
# resolve_helper_bundle() checks last (a fresh dev build still wins).
set -eu

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
crate_dir="$repo_root/experiments/cef-browser"
data_root="${TLB_DATA_ROOT:-$HOME/.trilobite-dev}"
anchor_root="$data_root/browser-cef"
bundle="$crate_dir/target/c0-bundle/trilobite-cef-c0.app"
anchor="$anchor_root/trilobite-cef-c0.app"

if [ ! -f "$crate_dir/Cargo.toml" ]; then
  echo "找不到 $crate_dir/Cargo.toml" >&2
  exit 1
fi

# The CEF bundler reads Cargo metadata, so it must run from this directory.
cd "$crate_dir"

echo "== 编译全部二进制（跳过这步会把旧浏览器静默打进 bundle）=="
cargo build --locked --bins

echo "== 打包 .app =="
cargo run --locked --bin cef-c0-bundle

echo "== 校验签名与可执行文件 =="
codesign --verify --deep --strict "$bundle"
test -x "$bundle/Contents/MacOS/trilobite-cef-c0"

echo "== 同步稳定副本到数据根 =="
mkdir -p "$anchor_root"
rsync -a --delete "$bundle/" "$anchor/"
revision=$(git -C "$repo_root" rev-parse --short HEAD 2>/dev/null || echo "unknown")
printf '%s\n' "$revision" > "$anchor_root/BUILD_REVISION"

printf '\n打包完成\n  构建产物: %s\n  稳定副本: %s\n  源码版本: %s\n' \
  "$bundle" "$anchor" "$revision"
printf '主应用优先使用开发构建；开发产物被清理后才使用稳定副本。\n'
