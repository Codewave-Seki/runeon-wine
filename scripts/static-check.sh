#!/usr/bin/env bash

set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "$script_dir/common.sh"

load_base_manifest
require_command jq
require_command perl
require_file "$repo_root/LICENSE"

jq -e . "$base_manifest" "$patch_manifest" >/dev/null
[[ "$(json_value "$patch_manifest" '.baseId')" == "$base_id" ]] \
  || die "base ID differs between base and patch manifests"
[[ "$(json_value "$patch_manifest" '.patchSetId')" == "$patch_set_id" ]] \
  || die "patch-set ID differs between base and patch manifests"

series_paths="$(sed -e '/^[[:space:]]*#/d' -e '/^[[:space:]]*$/d' "$series_file")"
manifest_paths="$(jq -r '.patches | sort_by(.order)[] | .path' "$patch_manifest")"
[[ "$series_paths" == "$manifest_paths" ]] || die "series and patch manifest order differ"

while IFS= read -r relative_patch || [[ -n "$relative_patch" ]]; do
  [[ -n "$relative_patch" ]] || continue
  patch_file="$repo_root/$relative_patch"
  require_file "$patch_file"
  expected_sha256="$(jq -er --arg path "$relative_patch" '.patches[] | select(.path == $path) | .sha256' "$patch_manifest")"
  [[ "$(sha256_file "$patch_file")" == "$expected_sha256" ]] \
    || die "patch SHA-256 mismatch: $relative_patch"
done <<<"$series_paths"

while IFS=$'\t' read -r component_id relative_definition relative_build; do
  require_file "$repo_root/$relative_definition"
  require_file "$repo_root/$relative_build"
  jq -e --arg id "$component_id" '(.componentId == $id)
    and (.sourceArchiveSha256 | test("^[0-9a-f]{64}$"))
    and (.upstreamCommit | test("^[0-9a-f]{40}$"))
    and (.modules | length > 0)' "$repo_root/$relative_definition" >/dev/null \
    || die "invalid component definition or id mismatch: $relative_definition"
done < <(jq -r '.components[]? | [.id, .definition, .build] | @tsv' "$patch_manifest")

# Git-pinned sources are rebuilt from these fields by fetch_git_source_archive.
for definition in "$repo_root"/base/*.json; do
  jq -e 'has("sourceRepository") | not' "$definition" >/dev/null && continue
  jq -e '(.sourceCommit | test("^[0-9a-f]{40}$"))
    and (.sourceArchiveSha256 | test("^[0-9a-f]{64}$"))
    and (.sourceArchiveName | test("^[A-Za-z0-9][A-Za-z0-9._-]*\\.tar\\.gz$"))
    and (.sourceRoot | test("^[A-Za-z0-9][A-Za-z0-9._-]*$"))
    and (.bundleTimestamp | test("^[0-9]{12}$"))
    and ([.omittedSubmodules[]? | type == "string" and length > 0] | all)' "$definition" >/dev/null \
    || die "invalid Git-pinned source definition: $definition"
  # Patches a build applies on top of the pinned source, each at its recorded SHA-256.
  while IFS=$'\t' read -r relative_patch expected_sha256; do
    require_file "$repo_root/$relative_patch"
    [[ "$(sha256_file "$repo_root/$relative_patch")" == "$expected_sha256" ]] \
      || die "patch SHA-256 mismatch: $relative_patch"
  done < <(jq -r '.patches[]? | [.path, .sha256] | @tsv' "$definition")
done

for shell_script in "$repo_root"/scripts/*.sh; do
  bash -n "$shell_script"
done

# Tests keep up with the patches. Every file under tests/ is named by a script,
# a document or a patch set, and a CrossOver 27 patch either names a check that
# exists or says that it is run by the maintainer or not tested automatically.
# This sees whether a test is recorded, not whether it finds the defect.
python3 - "$repo_root" "$patch_manifest" <<'PY' || die "test records do not match tests/"
import json, pathlib, re, sys

root, manifest = pathlib.Path(sys.argv[1]), json.loads(pathlib.Path(sys.argv[2]).read_text())
tests = {path.name for path in (root / "tests").iterdir() if path.is_file()}
places = [*(root / "scripts").glob("*.sh"), *root.glob("*.md"), *(root / "docs").glob("*.md"),
          *root.glob("patchsets/*/manifest.json"), *root.glob("patches/manifest.json")]
text = "\n".join(path.read_text() for path in places)
bad = [f"tests/{name} is not named anywhere" for name in sorted(tests) if name not in text]
if manifest["patchSetId"].startswith("cx27"):
    for patch in manifest["patches"]:
        strategy = patch.get("testStrategy", "")
        named = {name.rstrip(".") for name in re.findall(r"(?<![\w/])tests/([\w.-]+)", strategy)}
        bad += [f"{patch['path']} names tests/{name}, which does not exist" for name in sorted(named - tests)]
        if not named and "run by the maintainer" not in strategy and not strategy.startswith("Not tested automatically."):
            bad.append(f"{patch['path']} names no test and gives no reason")
print("\n".join(bad), file=sys.stderr)
sys.exit(bool(bad))
PY

# Documents are a fixed set: review records and patch notes are sections of the
# two files under docs/, in English. Only the README is translated.
for root_document in "$repo_root"/*.md; do
  case "$(basename "$root_document")" in
    README.md|README.zh-CN.md|README.ja.md|BUILDING.md|MAINTENANCE.md|SECURITY.md|CLAUDE.md|AGENTS.md) ;;
    *) die "unexpected root document (add a section to a docs/ file instead): $root_document" ;;
  esac
done
while IFS= read -r docs_document; do
  case "${docs_document#"$repo_root"/}" in
    docs/upstream-reviews.md|docs/patch-notes.md) ;;
    *) die "unexpected document under docs/ (add a section instead): $docs_document" ;;
  esac
done < <(find "$repo_root/docs" -name '*.md')

readme_names=(README.md README.zh-CN.md README.ja.md)
for readme in "${readme_names[@]}"; do
  require_file "$repo_root/$readme"
  for name in "${readme_names[@]}"; do
    grep -Fq "($name)" "$repo_root/$readme" \
      || die "README language link is missing $name: $readme"
  done
done

while IFS= read -r english_document; do
  if perl -CSD -ne '$found ||= /\p{Han}|\p{Hiragana}|\p{Katakana}/; END { exit($found ? 0 : 1) }' "$english_document"; then
    die "English documentation contains Chinese or Japanese text: $english_document"
  fi
done < <(find "$repo_root" -maxdepth 1 -name '*.md' ! -name '*.zh-CN.md' ! -name '*.ja.md'; find "$repo_root/docs" -name '*.md')
perl -CSD -ne '$found ||= /\p{Han}/; END { exit($found ? 0 : 1) }' "$repo_root/README.zh-CN.md" \
  || die "Chinese README does not contain Chinese text"
perl -CSD -ne '$found ||= /\p{Hiragana}|\p{Katakana}/; END { exit($found ? 0 : 1) }' "$repo_root/README.ja.md" \
  || die "Japanese README does not contain Japanese text"

for release_manifest in "$repo_root"/release-manifests/*.source-archive.json; do
  require_file "$release_manifest"
  [[ "$(json_value "$release_manifest" '.repositoryVisibility')" == "public" ]] \
    || die "release manifest must record repositoryVisibility=public: $release_manifest"
  [[ "$(json_value "$release_manifest" '.availability')" == "public-release" ]] \
    || die "release manifest must record availability=public-release: $release_manifest"
  [[ "$(json_value "$release_manifest" '.retention')" == "permanent" ]] \
    || die "release manifest must record retention=permanent: $release_manifest"
  release_state="$(json_value "$release_manifest" '.releaseState')"
  [[ "$release_state" == "stable" || "$release_state" == "prerelease" ]] \
    || die "release manifest must record stable or prerelease state: $release_manifest"
  release_url="$(json_value "$release_manifest" '.releaseURL')"
  [[ "$release_url" == "https://github.com/Codewave-Seki/runeon-wine/releases/tag/"* ]] \
    || die "release manifest must use the canonical public GitHub release URL: $release_manifest"
done

# The marked README line names the current stable source: the newest patch set
# whose release manifest is stable.
current_stable_id="$(for manifest in "$repo_root"/release-manifests/*.source-archive.json; do
  [[ "$(json_value "$manifest" '.releaseState')" == "stable" ]] && json_value "$manifest" '.patchSetID'
done | sort -V | tail -n 1)"
for readme in "$repo_root"/README.md "$repo_root"/README.zh-CN.md "$repo_root"/README.ja.md; do
  marker_count="$(grep -cF '<!-- release-facts:current-patch-set -->' "$readme" || true)"
  [[ "$marker_count" == "1" ]] \
    || die "README must carry exactly one release-facts:current-patch-set marker: $readme"
  current_source_line="$(grep -A1 -F '<!-- release-facts:current-patch-set -->' "$readme" | tail -n 1)"
  grep -Fq "$current_stable_id" <<<"$current_source_line" \
    || die "README current source must name $current_stable_id: $readme"
  stale_patch_set_ids="$(grep -oE 'cx[0-9]+\.[0-9]+-wine[0-9]+\.[0-9]+-runeon\.[0-9]+' <<<"$current_source_line" \
    | grep -Fxv "$current_stable_id" || true)"
  [[ -z "$stale_patch_set_ids" ]] \
    || die "README current source also names another patch set: $readme"
done

python3 "$repo_root/tests/verification-marker-check.py" >/dev/null \
  || die "verification marker self-test failed: tests/verification-marker-check.py"

printf 'static checks passed for %s\n' "$patch_set_id"
