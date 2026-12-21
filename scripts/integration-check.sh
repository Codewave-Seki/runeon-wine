#!/usr/bin/env bash

set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "$script_dir/common.sh"

[[ $# -eq 1 ]] || die "usage: $0 UNPATCHED_WINE_SOURCE_ROOT"
input_source_root="$(cd "$1" && pwd)"

load_base_manifest
assert_wine_source_root "$input_source_root"

temp_parent="${TMPDIR:-/tmp}"
temp_root="$(mktemp -d "$temp_parent/runeon-wine-integration.XXXXXX")"
candidate_root="$temp_root/wine"
cleanup() {
  rm -rf "$temp_root"
}
trap cleanup EXIT INT TERM

if command -v ditto >/dev/null 2>&1; then
  ditto "$input_source_root" "$candidate_root"
else
  cp -a "$input_source_root" "$candidate_root"
fi

"$script_dir/apply-series.sh" "$candidate_root"
"$script_dir/verify-source.sh" "$candidate_root"

# The route parser check compiles the patched function itself, so it runs
# only for a patch set that carries it.
if grep -Fq 'GRAPHICS_ROUTES_PROTOCOL' "$candidate_root/dlls/ntdll/unix/loadorder.c"; then
  python3 "$script_dir/../tests/graphics-route-check.py" "$candidate_root" >/dev/null \
    || die "graphics route parser check failed"
fi

# Likewise for the dwrite emoji fallback entries.
if grep -Fq 'L"Segoe UI Emoji"' "$candidate_root/dlls/dwrite/analyzer.c"; then
  python3 "$script_dir/../tests/emoji-fallback-check.py" "$candidate_root" >/dev/null \
    || die "dwrite emoji fallback check failed"
fi

# The Steam launch selector is checked from the patched functions: with route
# preparation, by its own check, which also covers the downlevel gate.
if grep -Fq 'RUNEON_LAUNCH_PREPARE_V1' "$candidate_root/dlls/kernelbase/process.c"; then
  python3 "$script_dir/../tests/launch-prepare-check.py" "$candidate_root" >/dev/null \
    || die "Steam launch preparation check failed"
elif grep -Fq 'RUNEON_D3D12ON7_GUARD_V1' "$candidate_root/dlls/kernelbase/process.c"; then
  python3 "$script_dir/../tests/d3d12on7-launch-check.py" "$candidate_root" >/dev/null \
    || die "Steam downlevel selector check failed"
fi

# The x64 handler search bound is checked from the patched dispatcher. Gate on
# the series entry so a renamed helper fails the check instead of skipping it.
if grep -Fqx 'patches/runeon/0112-ntdll-seh-dispatch-stack-bounds.patch' "$series_file"; then
  seh_bounds_flag=''
  if grep -Fqx 'patches/runeon/0121-ntdll-seh-collided-unwind-stack-bounds.patch' "$series_file"; then
    seh_bounds_flag='--collided'
  fi
  python3 "$script_dir/../tests/seh-dispatch-stack-bounds-check.py" ${seh_bounds_flag:+"$seh_bounds_flag"} "$candidate_root" >/dev/null \
    || die "x64 SEH dispatch stack bounds check failed"
fi

# The winemac context attribute backport is checked from the patched function.
if grep -Fqx 'patches/upstream/0080-wine-11.19-winemac-context-attribs.patch' "$series_file"; then
  python3 "$script_dir/../tests/macdrv-context-attribs-check.py" "$candidate_root" >/dev/null \
    || die "winemac context attribute check failed"
fi

# Code page 54936 is checked from the patched conversion helpers.
if grep -Fqx 'patches/runeon/0115-kernelbase-gb18030-codepage.patch' "$series_file"; then
  python3 "$script_dir/../tests/gb18030-codepage-check.py" "$candidate_root" >/dev/null \
    || die "GB18030 code page check failed"
fi

# Two-dimensional BPTC decoding is checked from the patched helper.
if grep -Fqx 'patches/runeon/0117-winemac-bptc-2d-decode.patch' "$series_file"; then
  python3 "$script_dir/../tests/bptc-2d-decode-check.py" "$candidate_root" >/dev/null \
    || die "BPTC decode check failed"
fi

# Spatial audio static objects are checked from the patched channel mapping.
if grep -Fqx 'patches/runeon/0128-mmdevapi-spatial-static-object-order.patch' "$series_file"; then
  python3 "$script_dir/../tests/spatial-static-map-check.py" "$candidate_root" >/dev/null \
    || die "spatial audio static object map check failed"
fi

# Unix path conversion is checked from the patched collapse_path().
if grep -Fqx 'patches/runeon/0171-ntdll-keep-trailing-dots-in-unix-paths.patch' "$series_file"; then
  python3 "$script_dir/../tests/unix-path-trailing-dot-check.py" "$candidate_root" >/dev/null \
    || die "Unix path trailing dot check failed"
fi

# The TCP connection table handler (0210) and its nsiproxy caller (0211) are
# checked from the patched tree, and against the unpatched one where their
# results must not change.
if grep -Fqx 'patches/runeon/0210-server-sample-tcp-state-once.patch' "$series_file"; then
  python3 "$script_dir/../tests/tcp-connections-single-sample-check.py" "$candidate_root" "$input_source_root" >/dev/null \
    || die "TCP connection table check failed"
fi

# The local name refresh of connected TCP sockets (0230) is checked from the
# patched functions.
if grep -Fqx 'patches/runeon/0230-server-refresh-connected-socket-name.patch' "$series_file"; then
  python3 "$script_dir/../tests/connected-socket-name-check.py" "$candidate_root" >/dev/null \
    || die "connected socket name check failed"
fi

# The runeondxgi wide display mode filter (0215) is checked from the patched
# functions.
if grep -Fqx 'patches/runeon/0215-runeondxgi-wide-display-modes.patch' "$series_file"; then
  python3 "$script_dir/../tests/dxgi-wide-display-modes-check.py" "$candidate_root" >/dev/null \
    || die "DXGI wide display mode check failed"
fi

# The image path table lookup shared by the policy readers (0221) is checked
# from the patched header.
if grep -Fqx 'patches/runeon/0221-runeon-app-policy-paths.patch' "$series_file"; then
  python3 "$script_dir/../tests/app-policy-paths-check.py" "$candidate_root" >/dev/null \
    || die "image path table check failed"
fi

if "$script_dir/apply-series.sh" "$candidate_root" >"$temp_root/reapply.stdout" 2>"$temp_root/reapply.stderr"; then
  die "a second patch application unexpectedly succeeded"
fi
grep -Fq 'patch set is already recorded' "$temp_root/reapply.stderr" \
  || die "reapply failure did not use the explicit patch-set marker gate"

printf 'integration checks passed for %s\n' "$patch_set_id"
