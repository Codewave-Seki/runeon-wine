# Runeon Wine

[English](README.md) | [Chinese](README.zh-CN.md) | [Japanese](README.ja.md)

> This English document is authoritative. The Chinese and Japanese documents are complete translations for convenience.

Runeon Wine is the public source-maintenance repository for Runeon's Steam Baseline runtime. It holds pinned CrossOver Wine baselines, upstream backports, Runeon patches, and the scripts that rebuild the exact corresponding source of every shipped runtime. It makes no general compatibility promise, and it does not contain the Runeon App, Steam, games or Apple private graphics components.

## Baseline and current release

- `cx27p-*` base: the Wine `11.23` tree of CrossOver Preview 20261211, pinned in [`base/crossover-preview-20261211-wine-11.23.json`](base/crossover-preview-20261211-wine-11.23.json); it has no public download ([BUILDING.md](BUILDING.md))
- `cx26.3-*` base: `crossover-sources-26.3.0.tar.gz`, Wine `11.0`, pinned in [`base/crossover-26.3-wine-11.0.json`](base/crossover-26.3-wine-11.0.json)
<!-- release-facts:current-patch-set -->
- Current stable source: [`cx27p-wine11.23-runeon.1`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx27p-wine11.23-runeon.1), on the Wine 11.23 tree of CrossOver Preview 20261211. Definition in [`patchsets/cx27p-wine11.23-runeon.1`](https://github.com/Codewave-Seki/runeon-wine/blob/cx27p-wine11.23-runeon.1/patchsets/cx27p-wine11.23-runeon.1/manifest.json) at its tag
- Upstream reviewed through: `wine-11.15` (complete audit), `wine-11.23` (filtered sweeps); see [MAINTENANCE.md](MAINTENANCE.md#review-records)

## Repository layout

| Path | Contents |
|---|---|
| `base/` | Pinned source archive URL, SHA-256 and source root |
| `patchsets/<id>/` | `series` and `manifest.json` for one patch set. Scripts use the newest `cx26.3-*` one unless `RUNEON_WINE_PATCHSET_DEFINITION=patchsets/<id>` selects another; `.2`–`.8` exist only at their tags |
| `patches/upstream/`, `patches/runeon/` | WineHQ backports and Runeon patches |
| `release-manifests/` | Commit, Release URL, asset names, sizes, SHA-256 and state of every published Release |
| `tests/`, `scripts/` | Probes and checks; fetch, apply, verify and bundle scripts |
| `docs/` | Upstream review records and patch design notes (English) |

## Scope and boundaries

- No Wine source trees, build output, runtime archives, prefixes, user data or diagnostics are committed.
- `D3DMetal.framework`, `libd3dshared.dylib` and GPTK private overlays are never downloaded, mirrored or distributed.
- A clean apply does not put an upstream commit into a patch set; every commit is reviewed first. Changes to `ntdll`, `server`, `wow64`, the loader, `winemac.drv`, `win32u` or Unix/server protocols are ABI-sensitive and excluded, except single fixes reviewed and decided individually. The exception is upstream fixes for macOS-specific behaviour that apply to Wine code CrossOver keeps unchanged and change no protocol or shared structure; they are carried in reviewed batches (see `CLAUDE.md` §3).
- Runeon patches are opt-in, never match game names or AppIDs, and the exceptions are listed in [MAINTENANCE.md](MAINTENANCE.md#product-patches-without-an-opt-in).
- Every runtime shipped to users has an immutable stable Release with the exact patch-set bundle, complete corresponding source and SHA-256 files. Candidates stay Pre-releases. Tags and Release assets are never moved, replaced or deleted.
- Packaging, signing and distribution of the runtime are done by the Runeon product repository.

## Verify and build

```bash
scripts/static-check.sh
source_root="$(scripts/fetch-source.sh)"
scripts/integration-check.sh "$source_root"
```

`integration-check.sh` applies every patch in order to a temporary copy of the pinned baseline, checks the verification markers, and confirms that the series cannot be applied twice. To build the bundles for a Release:

```bash
export RUNEON_WINE_PATCHSET_DEFINITION=patchsets/cx26.3-wine11.0-runeon.48
source_root="$(scripts/fetch-source.sh)"
scripts/apply-series.sh "$source_root"
scripts/build-source-bundle.sh "$source_root" dist
scripts/build-patchset-bundle.sh dist
```

To rebuild an earlier patch set, select its definition the same way, or check out its tag (required for `.2`–`.8`). The full build procedure is in [BUILDING.md](BUILDING.md).

## Release history

Each Release carries the patch-set bundle, the complete corresponding source and both SHA-256 files; its notes describe what the patch set adds.

| Patch set | State | Status |
|---|---|---|
| [`cx27p-wine11.23-runeon.1`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx27p-wine11.23-runeon.1) | stable, latest | Current |
| [`cx27p-wine11.23-runeon.0`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx27p-wine11.23-runeon.0) | stable | Superseded by `cx27p-wine11.23-runeon.1` |
| [`.54`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.54) | stable | Superseded by `cx27p-wine11.23-runeon.0` |
| [`.53`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.53) | stable | Superseded by `.54` |
| [`.52`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.52) | stable | Superseded by `.53` |
| [`.51`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.51) | stable | Superseded by `.52` |
| [`.50`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.50) | stable | Superseded by `.51` |
| [`.49`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.49) | stable | Superseded by `.50` |
| [`.48`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.48) | stable | Superseded by `.49` |
| [`.47`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.47) | stable | Superseded by `.48` |
| [`.46`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.46) | stable | Superseded by `.47` |
| [`.45`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.45) | stable | Superseded by `.46` |
| [`.44`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.44) | stable | Superseded by `.45` |
| [`.43`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.43) | stable | Superseded by `.44` |
| [`.42`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.42) | stable | Superseded by `.43` |
| [`.41`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.41) | stable | Superseded by `.42` |
| [`.40`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.40) | stable | Superseded by `.41` |
| [`.39`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.39) | stable | Superseded by `.40` |
| [`.38`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.38) | stable | Superseded by `.39` |
| [`.37`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.37) | stable | Superseded by `.38` |
| [`.36`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.36) | stable | Superseded by `.37` |
| [`.35`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.35) | stable | Superseded by `.36` |
| [`.34`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.34) | stable | Superseded by `.35` |
| [`.33`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.33) | stable | Superseded by `.34` |
| [`.32`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.32) | stable | Superseded by `.33` |
| [`.31`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.31) | stable | Superseded by `.32` |
| [`.30`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.30) | stable | Superseded by `.31` |
| [`.29`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.29) | stable | Superseded by `.30` |
| [`.28`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.28) | stable | Superseded by `.29` |
| [`.27`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.27) | stable | Superseded by `.28` |
| [`.26`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.26) | stable | Superseded by `.27` |
| [`.25`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.25) | pre-release | Pre-release candidate, superseded by `.26`, never shipped |
| [`.24`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.24) | stable | Superseded by `.26` |
| [`.23`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.23) | stable | Superseded by `.24` |
| [`.22`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.22) | stable | Superseded by `.23` |
| [`.21`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.21) | stable | Superseded by `.22` |
| [`.20`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.20) | stable | Superseded by `.21` |
| [`.19`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.19) | pre-release | Pre-release candidate, superseded by `.20`, never shipped |
| [`.18`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.18) | stable | Superseded by `.20` |
| [`.17`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.17) | stable | Superseded by `.18` |
| [`.16`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.16) | stable | Superseded by `.17` |
| [`.15`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.15) | stable | Superseded by `.16` |
| [`.14`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.14) | stable | Superseded by `.15` |
| [`.13`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.13) | stable | Superseded by `.14` |
| [`.12`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.12) | pre-release | Pre-release candidate, superseded by `.13`, never shipped |
| [`.11`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.11) | stable | Superseded by `.13` |
| [`.10`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.10) | stable | Superseded by `.11` |
| [`.9`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.9) | stable | Superseded by `.10` |
| [`.8`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.8) | stable | Superseded by `.9` |
| [`.7`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.7) | pre-release | **Does not compile**; never build it (fixed in `.8`) |
| [`.6`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.6) | stable | Superseded by `.8` |
| [`.5`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.5) | stable | Superseded by `.6` |
| [`.2`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.2)–[`.4`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.4) | pre-release | Historical candidates, never shipped |
| [`.1`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.1) | pre-release | First candidate, never shipped |
| [`.0`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.0) | stable | Superseded by `.5` |

## Documentation

- [BUILDING.md](BUILDING.md): building the runtime and the source bundles
- [MAINTENANCE.md](MAINTENANCE.md): upstream review, patch gates, opt-in exceptions and release policy
- [SECURITY.md](SECURITY.md): reporting security issues
- [docs/upstream-reviews.md](docs/upstream-reviews.md) and [docs/patch-notes.md](docs/patch-notes.md): review records and patch design notes

## License

Wine and the modifications derived from Wine/CrossOver Wine in this repository are licensed under LGPL-2.1-or-later. See [`LICENSE`](LICENSE). One patch, `0424`, is licensed by its author under LGPL-2.1-only, as its header says; a build that contains it is therefore under version 2.1. Upstream commits keep their original authorship. This repository does not change the license of the Runeon App.
