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

# The checks below test patched functions taken from the tree. A check runs when
# the series lists the patch that needs it, or when the patched source has the
# feature: a patch that was renumbered, merged or renamed cannot drop its check,
# and a renamed function fails its check instead of skipping it. Every check is
# listed as "ran" or "not applicable".
ran=' '
listed() { grep -Fqx "patches/$1" "$series_file"; }
feature() { [[ -f "$candidate_root/$1" ]] && grep -Fq -- "$2" "$candidate_root/$1"; }
# run_check NAME SCRIPT [ARGS...]
run_check() {
  local name="$1" script="$2"
  shift 2
  python3 "$script_dir/../tests/$script" "$@" >/dev/null || die "$name check failed"
  printf 'ran             %s\n' "$name"
  ran+="$name "
}
skip_check() { printf 'not applicable  %s\n' "$1"; }

if feature dlls/ntdll/unix/loadorder.c GRAPHICS_ROUTES_PROTOCOL; then
  run_check graphics-routes graphics-route-check.py "$candidate_root"
else skip_check graphics-routes; fi

if feature dlls/dwrite/analyzer.c 'L"Segoe UI Emoji"'; then
  run_check dwrite-emoji-fallback emoji-fallback-check.py "$candidate_root"
else skip_check dwrite-emoji-fallback; fi

# The Steam launch selector: with route preparation, by its own check, which
# also covers the downlevel gate.
if feature dlls/kernelbase/process.c RUNEON_LAUNCH_PREPARE_V1; then
  run_check steam-launch launch-prepare-check.py "$candidate_root"
elif feature dlls/kernelbase/process.c RUNEON_D3D12ON7_GUARD_V1; then
  run_check steam-launch d3d12on7-launch-check.py "$candidate_root"
else skip_check steam-launch; fi

# The x64 handler search bound (0112). Collided unwinds have it from 0121 on;
# only a series with 0112 but without 0121 lacks it there.
if listed runeon/0112-ntdll-seh-dispatch-stack-bounds.patch && ! listed runeon/0121-ntdll-seh-collided-unwind-stack-bounds.patch; then
  run_check seh-stack-bounds seh-dispatch-stack-bounds-check.py "$candidate_root"
elif listed runeon/0112-ntdll-seh-dispatch-stack-bounds.patch || feature dlls/ntdll/signal_x86_64.c is_valid_unwind_rsp; then
  run_check seh-stack-bounds seh-dispatch-stack-bounds-check.py --collided "$candidate_root"
else skip_check seh-stack-bounds; fi

# The context attribute backport changes a winemac function that newer bases no
# longer have, so only the series entry counts.
if listed upstream/0080-wine-11.19-winemac-context-attribs.patch; then
  run_check winemac-context-attribs macdrv-context-attribs-check.py "$candidate_root"
else skip_check winemac-context-attribs; fi

if listed runeon/0115-kernelbase-gb18030-codepage.patch || feature dlls/kernelbase/locale.c 'gb18030_linear('; then
  run_check gb18030-codepage gb18030-codepage-check.py "$candidate_root"
else skip_check gb18030-codepage; fi

if listed runeon/0117-winemac-bptc-2d-decode.patch || feature dlls/winemac.drv/opengl.c RUNEON_GL_BPTC_DECODE; then
  run_check bptc-2d-decode bptc-2d-decode-check.py "$candidate_root"
else skip_check bptc-2d-decode; fi

if listed runeon/0128-mmdevapi-spatial-static-object-order.patch || feature dlls/mmdevapi/spatialaudio.c '{ AudioObjectType_FrontLeft, SPEAKER_FRONT_LEFT }'; then
  run_check spatial-static-map spatial-static-map-check.py "$candidate_root"
else skip_check spatial-static-map; fi

if listed runeon/0171-ntdll-keep-trailing-dots-in-unix-paths.patch || feature dlls/ntdll/unix/file.c 'BOOL keep_dots'; then
  run_check unix-path-trailing-dot unix-path-trailing-dot-check.py "$candidate_root"
else skip_check unix-path-trailing-dot; fi

# The page protections with the self-modifying code policy, and the status
# block check, of CrossOver 27 patch sets (0400, 0403).
if feature dlls/ntdll/unix/virtual.c 'static const BOOL rosetta_smc_step'; then
  run_check memory-policy memory-policy-check.py "$candidate_root"
else skip_check memory-policy; fi

# The TCP connection table handler (0210) and its nsiproxy caller (0211) are
# also checked against the unpatched tree, where their results must not change.
if listed runeon/0210-server-sample-tcp-state-once.patch; then
  run_check tcp-single-sample tcp-connections-single-sample-check.py "$candidate_root" "$input_source_root"
else skip_check tcp-single-sample; fi

# The local name refresh of connected TCP sockets (0230).
if listed runeon/0230-server-refresh-connected-socket-name.patch; then
  run_check connected-socket-name connected-socket-name-check.py "$candidate_root"
else skip_check connected-socket-name; fi

if listed runeon/0215-runeondxgi-wide-display-modes.patch || feature dlls/runeondxgi/driver.c runeon-dxgi-wide-display-modes-1; then
  run_check dxgi-wide-display-modes dxgi-wide-display-modes-check.py "$candidate_root"
else skip_check dxgi-wide-display-modes; fi

if listed runeon/0221-runeon-app-policy-paths.patch || feature include/wine/runeon_app_policy.h RUNEON_APP_POLICY_PATHS_PROTOCOL; then
  run_check app-policy-paths app-policy-paths-check.py "$candidate_root"
else skip_check app-policy-paths; fi

if listed runeon/0487-ntdll-crossarchitecture-directory-list.patch; then
  run_check emulator-routes emulator-route-check.py "$candidate_root"
else skip_check emulator-routes; fi

if feature dlls/ntdll/unix/signal_arm64.c RUNEON_METAL_SHADER_CACHE; then
  run_check metal-shader-cache-expand metal-shader-cache-expand-check.py "$candidate_root"
else skip_check metal-shader-cache-expand; fi

# The .NET assembly search in a program's subfolders (0494).
if listed runeon/0494-mscoree-mono-program-subfolders.patch || feature dlls/mscoree/corruntimehost.c runeon-mono-program-subfolders-1; then
  run_check mono-program-subfolders mono-program-subfolders-check.py "$candidate_root"
else skip_check mono-program-subfolders; fi

# Checks a CrossOver 27 patch set has to run; add one with the patch it tests.
if [[ "$patch_set_id" == cx27p-* ]]; then
  for name in tcp-single-sample app-policy-paths graphics-routes emulator-routes dxgi-wide-display-modes bptc-2d-decode steam-launch gb18030-codepage spatial-static-map connected-socket-name dwrite-emoji-fallback unix-path-trailing-dot memory-policy seh-stack-bounds metal-shader-cache-expand; do
    [[ "$ran" == *" $name "* ]] || die "the $name check did not run for $patch_set_id"
  done
fi

if "$script_dir/apply-series.sh" "$candidate_root" >"$temp_root/reapply.stdout" 2>"$temp_root/reapply.stderr"; then
  die "a second patch application unexpectedly succeeded"
fi
grep -Fq 'patch set is already recorded' "$temp_root/reapply.stderr" \
  || die "reapply failure did not use the explicit patch-set marker gate"

printf 'integration checks passed for %s\n' "$patch_set_id"
