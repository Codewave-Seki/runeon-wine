#!/usr/bin/env bash

# Builds icu.dll, icuuc.dll and icuin.dll for i386 and x86_64 from the pinned,
# unmodified upstream Wine source in base/wine-12.0-rc2-icu.json, and takes
# nls/icudtl.dat from the same tree. Nothing else of that tree is built or
# staged, and the patched base tree is not used.
#
# Output, laid out like an installed Wine tree:
#   lib/wine/{i386,x86_64}-windows/{icu,icuuc,icuin}.dll
#   share/wine/nls/icudtl.dat
#   share/wine/licenses/wine-12.0-rc2-icu/<license files of the definition>
#   SHA256SUMS

set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "$script_dir/common.sh"

definition="$repo_root/base/wine-12.0-rc2-icu.json"
work_root="${RUNEON_WINE_WORK_ROOT:-$repo_root/.work}"
jobs="$(sysctl -n hw.ncpu 2>/dev/null || nproc 2>/dev/null || printf '4')"
output_dir=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --work-root)
      [[ $# -ge 2 ]] || die "--work-root requires a path"
      work_root="$2"
      shift 2
      ;;
    --jobs)
      [[ $# -ge 2 ]] || die "--jobs requires a number"
      jobs="$2"
      shift 2
      ;;
    -h|--help)
      printf 'usage: %s [--work-root PATH] [--jobs N] OUTPUT_DIRECTORY\n' "$0"
      exit 0
      ;;
    -*) die "unknown argument: $1" ;;
    *)
      [[ -z "$output_dir" ]] || die "only one output directory may be given"
      output_dir="$1"
      shift
      ;;
  esac
done
[[ -n "$output_dir" ]] || die "usage: $0 [--work-root PATH] [--jobs N] OUTPUT_DIRECTORY"
[[ "$jobs" =~ ^[1-9][0-9]*$ ]] || die "invalid job count: $jobs"
case "$work_root" in
  *" "*) die "work root must not contain spaces; Wine's generated makefiles do not quote paths: $work_root" ;;
esac

if [[ -e "$output_dir" ]]; then
  [[ -d "$output_dir" && -z "$(ls -A "$output_dir")" ]] \
    || die "output directory exists and is not empty: $output_dir"
fi

load_base_manifest
require_command jq
require_command make
require_command tar

component_id="$(json_value "$definition" '.componentId')"
source_root_name="$(json_value "$definition" '.sourceRoot')"
version_line="$(json_value "$definition" '.wineVersionLine')"
case "$component_id/$source_root_name" in
  */*/*|.*|*/.*|*' '*) die "unsafe component definition: $component_id, $source_root_name" ;;
esac

export COPYFILE_DISABLE=1
archive="$(fetch_component_archive "$definition" "$work_root")"
mkdir -p "$work_root"
work_root="$(cd "$work_root" && pwd)"
extract_root="$work_root/extracted/$component_id"
build_root="$work_root/build/$component_id"
source_root="$extract_root/$source_root_name"

rm -rf "$extract_root" "$build_root"
mkdir -p "$extract_root" "$build_root"
tar -xJf "$archive" -C "$extract_root" "$source_root_name"
grep -Fxq "$version_line" "$source_root/VERSION" \
  || die "component source version mismatch at $source_root/VERSION"

# Only Wine's host tools and the PE modules are built. A caller such as a
# runtime build exports its own host compiler and flags; they must not reach
# this configure, so the output depends only on the pinned source and the
# MinGW toolchain. -g -O2 is Wine's default; the path maps keep build paths out
# of the modules.
unset CC CXX CPP CFLAGS CXXFLAGS CPPFLAGS LDFLAGS CROSSCFLAGS CROSSLDFLAGS
(
  cd "$build_root"
  "$source_root/configure" \
    CROSSCFLAGS="-g -O2 -ffile-prefix-map=$source_root=. -ffile-prefix-map=$build_root=." \
    --enable-archs=i386,x86_64 \
    --without-x \
    --without-freetype \
    --without-gstreamer \
    --without-vulkan \
    --without-opencl \
    --without-pcap \
    --without-sdl \
    --without-cups \
    --without-gnutls \
    --without-krb5 \
    --without-netapi \
    --without-usb \
    --without-v4l2 \
    --without-pulse \
    --without-dbus \
    --without-gphoto \
    --without-sane \
    --without-capi \
    --without-coreaudio \
    --without-inotify \
    --without-ffmpeg \
    --disable-tests
) >"$build_root/configure.stdout"

# The ICU modules are enabled only for architectures with a PE C++ compiler;
# without one, make would skip them instead of failing.
cxx_pe_archs="$(sed -n 's/^CXX_PE_ARCHS = //p' "$build_root/Makefile")"
for arch in i386 x86_64; do
  [[ " $cxx_pe_archs " == *" $arch "* ]] \
    || die "configure found no PE C++ compiler for $arch (CXX_PE_ARCHS = $cxx_pe_archs); install a MinGW-w64 g++"
done

make -C "$build_root" -j"$jobs" dlls/icu/all dlls/icuuc/all dlls/icuin/all

mkdir -p "$output_dir"
output_dir="$(cd "$output_dir" && pwd)"
for arch in i386 x86_64; do
  case "$arch" in
    i386) strip_tool=i686-w64-mingw32-strip ;;
    x86_64) strip_tool=x86_64-w64-mingw32-strip ;;
  esac
  require_command "$strip_tool"
  mkdir -p "$output_dir/lib/wine/$arch-windows"
  while IFS= read -r module; do
    built="$build_root/dlls/$module/$arch-windows/$module.dll"
    require_file "$built"
    "$strip_tool" --strip-debug -o "$output_dir/lib/wine/$arch-windows/$module.dll" "$built"
    # wineboot creates prefix placeholders only for modules marked as builtin.
    LC_ALL=C grep -aFq 'Wine builtin DLL' "$output_dir/lib/wine/$arch-windows/$module.dll" \
      || die "$arch $module.dll is not marked as a Wine builtin DLL"
  done < <(jq -r '.modules[]' "$definition")
done

mkdir -p "$output_dir/share/wine/nls"
while IFS= read -r data_file; do
  [[ "$data_file" == nls/* && "$data_file" != *..* ]] || die "unexpected data file: $data_file"
  cp "$source_root/$data_file" "$output_dir/share/wine/$data_file"
done < <(jq -r '.dataFiles[]' "$definition")

license_root="$output_dir/share/wine/licenses/$component_id"
while IFS= read -r license_file; do
  [[ "$license_file" != /* && "$license_file" != *..* ]] || die "unexpected license file: $license_file"
  mkdir -p "$(dirname "$license_root/$license_file")"
  cp "$source_root/$license_file" "$license_root/$license_file"
done < <(jq -r '.licenseFiles[]' "$definition")

(
  cd "$output_dir"
  LC_ALL=C find . -type f -print | sed 's|^\./||' | LC_ALL=C sort | while IFS= read -r file; do
    printf '%s  %s\n' "$(sha256_file "$file")" "$file"
  done
) >"$build_root/SHA256SUMS"
mv "$build_root/SHA256SUMS" "$output_dir/SHA256SUMS"
TZ=UTC find "$output_dir" -exec touch -h -t "$bundle_timestamp" {} +

# The build tree and the extracted source are large and can be recreated from
# the verified archive, which stays in the download cache.
rm -rf "$build_root" "$extract_root"

printf '%s\n' "$output_dir"
