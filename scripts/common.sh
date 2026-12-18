#!/usr/bin/env bash

set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/.." && pwd)"
patchset_definition="${RUNEON_WINE_PATCHSET_DEFINITION:-}"
# Selection order: an explicit definition; the root series of a patch-set
# bundle, which carries exactly one definition; otherwise the newest patch set
# in the repository.
if [[ -z "$patchset_definition" && ! -f "$repo_root/series" ]]; then
  patchset_definition="$(cd "$repo_root" && ls -d patchsets/*/ 2>/dev/null | sort -V | tail -n 1)"
  patchset_definition="${patchset_definition%/}"
fi
if [[ -n "$patchset_definition" ]]; then
  patchset_definition="$(cd "$repo_root" && cd "$(dirname "$patchset_definition")" && pwd)/$(basename "$patchset_definition")"
  patch_manifest="$patchset_definition/manifest.json"
  series_file="$patchset_definition/series"
else
  patch_manifest="$repo_root/patches/manifest.json"
  series_file="$repo_root/series"
fi

die() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

require_command() {
  command -v "$1" >/dev/null 2>&1 || die "required command not found: $1"
}

require_file() {
  [[ -f "$1" ]] || die "required file not found: $1"
}

json_value() {
  local file="$1"
  local expression="$2"

  require_command jq
  jq -er "$expression" "$file"
}

sha256_file() {
  local file="$1"

  if command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$file" | awk '{print $1}'
  elif command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$file" | awk '{print $1}'
  else
    die "shasum or sha256sum is required"
  fi
}

load_base_manifest() {
  require_file "$patch_manifest"
  require_file "$series_file"

  # The selected patch set names its base; there is no default base.
  base_id="$(json_value "$patch_manifest" '.baseId')"
  case "$base_id" in
    */*|.*|'') die "unsafe base ID in $patch_manifest: $base_id" ;;
  esac
  base_manifest="$repo_root/base/$base_id.json"
  require_file "$base_manifest"
  [[ "$(json_value "$base_manifest" '.baseId')" == "$base_id" ]] \
    || die "base definition does not describe $base_id: $base_manifest"
  patch_set_id="$(json_value "$patch_manifest" '.patchSetId')"
  # Empty for a base without a public download (see fetch-source.sh).
  base_source_url="$(jq -r '.sourceUrl // empty' "$base_manifest")"
  base_archive_name="$(json_value "$base_manifest" '.sourceArchiveName')"
  base_archive_sha256="$(json_value "$base_manifest" '.sourceArchiveSha256')"
  base_source_root="$(json_value "$base_manifest" '.sourceRoot')"
  base_wine_version_line="$(json_value "$base_manifest" '.wineVersionLine')"
  upstream_base_tag="$(json_value "$base_manifest" '.upstreamBaseTag')"
  upstream_audit_through="$(json_value "$base_manifest" '.upstreamAuditThrough')"
  # Optional: a filtered backport sweep reviewed newer tags without a full audit.
  upstream_sweep_through="$(jq -r '.upstreamSweepThrough // empty' "$base_manifest")"
  upstream_repository="$(json_value "$base_manifest" '.upstreamRepository')"
  bundle_timestamp="$(json_value "$base_manifest" '.bundleTimestamp')"
}

# Downloads, if needed, and verifies the upstream archive a component
# definition under base/ pins, and prints its path.
fetch_component_archive() {
  local definition="$1"
  local work_root="$2"
  local url name expected archive actual

  require_file "$definition"
  if jq -e 'has("sourceRepository")' "$definition" >/dev/null; then
    fetch_git_source_archive "$definition" "$work_root"
    return
  fi
  url="$(json_value "$definition" '.sourceUrl')"
  name="$(json_value "$definition" '.sourceArchiveName')"
  expected="$(json_value "$definition" '.sourceArchiveSha256')"
  case "$name" in
    */*|.*|'') die "unsafe component archive name: $name" ;;
  esac
  archive="$work_root/downloads/$name"
  mkdir -p "$work_root/downloads"
  if [[ ! -f "$archive" ]]; then
    require_command curl
    printf 'downloading %s\n' "$url" >&2
    curl --fail --location --connect-timeout 30 --speed-limit 1 --speed-time 30 --progress-bar "$url" -o "$archive.part"
    mv "$archive.part" "$archive"
  fi
  actual="$(sha256_file "$archive")"
  [[ "$actual" == "$expected" ]] \
    || die "component archive SHA-256 mismatch for $name: expected $expected, got $actual"
  printf '%s\n' "$archive"
}

# Builds, if needed, the source archive a Git-pinned definition under base/
# describes, verifies it and prints its path. The archive holds the pinned
# commit and its recursive submodules, without the omitted submodules and
# paths and without Git metadata, packed by create_reproducible_tar_gz under the
# definition's own bundleTimestamp, so the same commit always yields the same
# SHA-256. The pinned commit's gitlinks fix every submodule commit, and the
# SHA-256 covers the packed content.
fetch_git_source_archive() {
  local definition="$1"
  local work_root="$2"
  local repository commit name expected root bundle_timestamp archive actual scratch
  local omitted omitted_config=() omitted_paths=()

  require_file "$definition"
  require_command git
  repository="$(json_value "$definition" '.sourceRepository')"
  commit="$(json_value "$definition" '.sourceCommit')"
  name="$(json_value "$definition" '.sourceArchiveName')"
  expected="$(json_value "$definition" '.sourceArchiveSha256')"
  root="$(json_value "$definition" '.sourceRoot')"
  bundle_timestamp="$(json_value "$definition" '.bundleTimestamp')"
  [[ "$commit" =~ ^[0-9a-f]{40}$ ]] || die "source commit must be a full SHA-1: $commit"
  case "$name/$root" in
    */*/*|.*|*/.*|/*|*/) die "unsafe source archive name or root: $name, $root" ;;
  esac
  while IFS= read -r omitted; do
    omitted_config+=(-c "submodule.$omitted.update=none")
  done < <(jq -r '.omittedSubmodules[]?' "$definition")
  while IFS= read -r omitted; do
    case "/$omitted/" in
      //|*/../*|*/./*|//*) die "unsafe omitted path: $omitted" ;;
    esac
    omitted_paths+=("$omitted")
  done < <(jq -r '.omittedPaths[]?' "$definition")
  archive="$work_root/downloads/$name"
  mkdir -p "$work_root/downloads"
  if [[ ! -f "$archive" ]]; then
    scratch="$(mktemp -d "$work_root/downloads/.git-source.XXXXXX")"
    printf 'fetching %s at %s\n' "$repository" "$commit" >&2
    (
      trap 'rm -rf "$scratch"' EXIT
      umask 022
      git init -q "$scratch/$root" || die "git init failed"
      cd "$scratch/$root"
      git fetch -q --depth 1 "$repository" "$commit" || die "could not fetch $commit"
      git -c advice.detachedHead=false checkout -q FETCH_HEAD
      [[ "$(git rev-parse HEAD)" == "$commit" ]] || die "fetched commit differs from $commit"
      git ${omitted_config[@]+"${omitted_config[@]}"} submodule -q update --init --recursive --depth 1 \
        || die "could not fetch the submodules of $commit"
      for omitted in ${omitted_paths[@]+"${omitted_paths[@]}"}; do
        [[ -e "$omitted" ]] || die "omitted path not in the source: $omitted"
        rm -rf "$omitted"
      done
      find . -name .git -prune -exec rm -rf {} +
      create_reproducible_tar_gz "$scratch/$root" "$scratch/$name"
      actual="$(sha256_file "$scratch/$name")"
      [[ "$actual" == "$expected" ]] \
        || die "source archive SHA-256 mismatch for $name: expected $expected, got $actual"
      mv "$scratch/$name" "$archive"
    )
  fi
  actual="$(sha256_file "$archive")"
  [[ "$actual" == "$expected" ]] \
    || die "source archive SHA-256 mismatch for $name: expected $expected, got $actual"
  printf '%s\n' "$archive"
}

require_release_tag_checkout_if_published() {
  local tag_commit head_commit

  require_command git
  if ! tag_commit="$(git -C "$repo_root" rev-parse --verify "refs/tags/$patch_set_id^{commit}" 2>/dev/null)"; then
    return 0
  fi
  head_commit="$(git -C "$repo_root" rev-parse HEAD)"
  [[ "$head_commit" == "$tag_commit" ]] \
    || die "published patch set $patch_set_id must be rebuilt from its immutable tag checkout"
}

create_reproducible_tar_gz() {
  local bundle_root="$1"
  local archive="$2"
  local bundle_parent bundle_name file_list

  require_command gzip
  require_command tar
  bundle_parent="$(cd "$(dirname "$bundle_root")" && pwd)"
  bundle_name="$(basename "$bundle_root")"
  file_list="$bundle_parent/.runeon-archive-files"

  TZ=UTC find "$bundle_root" -exec touch -h -t "$bundle_timestamp" {} +
  (
    cd "$bundle_parent"
    LC_ALL=C find "$bundle_name" -print | LC_ALL=C sort >"$file_list"
  )

  if tar --version 2>/dev/null | grep -qi 'bsdtar'; then
    # Extended attributes, such as macOS provenance, differ between machines.
    COPYFILE_DISABLE=1 tar --no-recursion --uid 0 --gid 0 --uname root --gname root \
      --no-xattrs --no-mac-metadata --no-acls --no-fflags \
      -cf - -C "$bundle_parent" -T "$file_list" | gzip -n >"$archive"
  else
    tar --no-recursion --owner=0 --group=0 --numeric-owner \
      -cf - -C "$bundle_parent" -T "$file_list" | gzip -n >"$archive"
  fi
}

# Checks every source verification marker of a patch manifest against a
# patched tree. A marker with "occurrences" must match exactly that many lines:
# a fix can turn a line into a copy of one that already exists elsewhere in the
# file, and a plain presence check would then pass without the patch.
verify_source_markers() {
  local manifest="$1"
  local root="$2"
  local relative_source marker_text occurrences found

  require_command jq
  while IFS=$'\t' read -r relative_source marker_text occurrences; do
    [[ -n "$relative_source" && -n "$marker_text" ]] \
      || die "invalid source verification marker in $manifest"
    case "$relative_source" in
      /*|../*|*/../*) die "unsafe source verification path: $relative_source" ;;
    esac
    require_file "$root/$relative_source"
    grep -Fq -- "$marker_text" "$root/$relative_source" \
      || die "source verification marker missing in $relative_source: $marker_text"
    if [[ -n "$occurrences" ]]; then
      found="$(grep -Fc -- "$marker_text" "$root/$relative_source" || true)"
      [[ "$found" == "$occurrences" ]] \
        || die "source verification marker in $relative_source found $found times, expected $occurrences: $marker_text"
    fi
  done < <(jq -r '.patches[] | .verification[]? | [.path, .contains, (.occurrences // "" | tostring)] | @tsv' "$manifest")
}

assert_wine_source_root() {
  local source_root="$1"

  [[ -n "$source_root" && "$source_root" != "/" ]] || die "unsafe Wine source root: $source_root"
  require_file "$source_root/VERSION"
  grep -Fxq "$base_wine_version_line" "$source_root/VERSION" \
    || die "Wine source version mismatch at $source_root/VERSION"
  require_file "$source_root/dlls/kernelbase/process.c"
}
