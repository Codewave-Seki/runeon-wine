# Runeon Wine

[English](README.md) | [Chinese](README.zh-CN.md) | [Japanese](README.ja.md)

> 英文版为准，中文与日文为完整译本，仅供参考。

Runeon Wine 是 Runeon Steam Baseline runtime 的公开源码维护仓库，包含固定的 CrossOver Wine 基线、上游回移、Runeon 补丁，以及能为每个已发布 runtime 重建完全对应源码的脚本。本仓库不作通用兼容承诺，也不包含 Runeon App、Steam、游戏或 Apple 私有图形组件。

## 基线与当前版本

- `cx27p-*` 基线：CrossOver Preview 20261211 的 Wine `11.23` 源码树，固定于 [`base/crossover-preview-20261211-wine-11.23.json`](base/crossover-preview-20261211-wine-11.23.json)；没有公开下载地址（见 [BUILDING.md](BUILDING.md)）
- `cx26.3-*` 基线：`crossover-sources-26.3.0.tar.gz`，Wine `11.0`，固定于 [`base/crossover-26.3-wine-11.0.json`](base/crossover-26.3-wine-11.0.json)
<!-- release-facts:current-patch-set -->
- 当前正式源码：[`cx27p-wine11.23-runeon.1`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx27p-wine11.23-runeon.1)，基于 CrossOver Preview 20261211 的 Wine 11.23 源码树。定义见其 tag 中的 [`patchsets/cx27p-wine11.23-runeon.1`](https://github.com/Codewave-Seki/runeon-wine/blob/cx27p-wine11.23-runeon.1/patchsets/cx27p-wine11.23-runeon.1/manifest.json)
- 上游审查范围：完整审计至 `wine-11.15`，筛选回移至 `wine-11.23`；见 [MAINTENANCE.md](MAINTENANCE.md#review-records)

## 仓库结构

| 路径 | 内容 |
|---|---|
| `base/` | 固定源码包的 URL、SHA-256 与源码根目录 |
| `patchsets/<id>/` | 单个补丁集的 `series` 与 `manifest.json`。脚本默认使用最新的 `cx26.3-*` 补丁集，可用 `RUNEON_WINE_PATCHSET_DEFINITION=patchsets/<id>` 选择其他；`.2`–`.8` 只存在于各自的 tag |
| `patches/upstream/`、`patches/runeon/` | WineHQ 回移与 Runeon 补丁 |
| `release-manifests/` | 每个已发布 Release 的提交、Release URL、附件名、大小、SHA-256 与状态 |
| `tests/`、`scripts/` | 探针与检查；获取、应用、校验与打包脚本 |
| `docs/` | 上游审查记录与补丁设计说明（英文） |

## 范围与边界

- 不提交 Wine 源码树、构建产物、runtime 归档、prefix、用户数据或诊断信息。
- 从不下载、镜像或分发 `D3DMetal.framework`、`libd3dshared.dylib` 与 GPTK 私有 overlay。
- 能干净应用不等于进入补丁集，每个上游提交都先经审查。改动 `ntdll`、`server`、`wow64`、loader、`winemac.drv`、`win32u` 或 Unix/server 协议属于 ABI 敏感，除经单独审查并逐个决定的个别修复外不纳入。例外是针对 macOS 专属行为的上游修复：只改 CrossOver 原样保留的 Wine 代码、不改任何协议或共享结构的，按批审查后纳入（见 `CLAUDE.md` §3）。
- Runeon 补丁须由调用方显式开启，从不按游戏名或 AppID 匹配；例外列在 [MAINTENANCE.md](MAINTENANCE.md#product-patches-without-an-opt-in)。
- 每个已向用户发布的 runtime 都有不可变的正式版 Release，含完全一致的补丁集包、完整对应源码与 SHA-256 文件。候选保持预发布。tag 与 Release 附件从不移动、替换或删除。
- runtime 的打包、签名与分发由 Runeon 产品仓库负责。

## 校验与构建

```bash
scripts/static-check.sh
source_root="$(scripts/fetch-source.sh)"
scripts/integration-check.sh "$source_root"
```

`integration-check.sh` 把全部补丁按顺序应用到固定基线的临时副本，检查校验标记，并确认同一 series 不能重复应用。为 Release 构建源码包：

```bash
export RUNEON_WINE_PATCHSET_DEFINITION=patchsets/cx26.3-wine11.0-runeon.48
source_root="$(scripts/fetch-source.sh)"
scripts/apply-series.sh "$source_root"
scripts/build-source-bundle.sh "$source_root" dist
scripts/build-patchset-bundle.sh dist
```

重建更早的补丁集时，同样选择它的定义，或检出它的 tag（`.2`–`.8` 必须检出 tag）。完整构建步骤见 [BUILDING.md](BUILDING.md)。

## 版本历史

每个 Release 都附有补丁集包、完整对应源码与两个 SHA-256 文件，说明中写有该补丁集新增的内容。

| 补丁集 | 状态 | 说明 |
|---|---|---|
| [`cx27p-wine11.23-runeon.1`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx27p-wine11.23-runeon.1) | 正式版，latest | 当前版本 |
| [`cx27p-wine11.23-runeon.0`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx27p-wine11.23-runeon.0) | 正式版 | 已被 `cx27p-wine11.23-runeon.1` 接替 |
| [`.54`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.54) | 正式版 | 已被 `cx27p-wine11.23-runeon.0` 接替 |
| [`.53`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.53) | 正式版 | 已被 `.54` 接替 |
| [`.52`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.52) | 正式版 | 已被 `.53` 接替 |
| [`.51`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.51) | 正式版 | 已被 `.52` 接替 |
| [`.50`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.50) | 正式版 | 已被 `.51` 接替 |
| [`.49`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.49) | 正式版 | 已被 `.50` 接替 |
| [`.48`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.48) | 正式版 | 已被 `.49` 接替 |
| [`.47`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.47) | 正式版 | 已被 `.48` 接替 |
| [`.46`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.46) | 正式版 | 已被 `.47` 接替 |
| [`.45`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.45) | 正式版 | 已被 `.46` 接替 |
| [`.44`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.44) | 正式版 | 已被 `.45` 接替 |
| [`.43`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.43) | 正式版 | 已被 `.44` 接替 |
| [`.42`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.42) | 正式版 | 已被 `.43` 接替 |
| [`.41`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.41) | 正式版 | 已被 `.42` 接替 |
| [`.40`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.40) | 正式版 | 已被 `.41` 接替 |
| [`.39`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.39) | 正式版 | 已被 `.40` 接替 |
| [`.38`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.38) | 正式版 | 已被 `.39` 接替 |
| [`.37`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.37) | 正式版 | 已被 `.38` 接替 |
| [`.36`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.36) | 正式版 | 已被 `.37` 接替 |
| [`.35`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.35) | 正式版 | 已被 `.36` 接替 |
| [`.34`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.34) | 正式版 | 已被 `.35` 接替 |
| [`.33`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.33) | 正式版 | 已被 `.34` 接替 |
| [`.32`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.32) | 正式版 | 已被 `.33` 接替 |
| [`.31`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.31) | 正式版 | 已被 `.32` 接替 |
| [`.30`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.30) | 正式版 | 已被 `.31` 接替 |
| [`.29`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.29) | 正式版 | 已被 `.30` 接替 |
| [`.28`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.28) | 正式版 | 已被 `.29` 接替 |
| [`.27`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.27) | 正式版 | 已被 `.28` 接替 |
| [`.26`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.26) | 正式版 | 已被 `.27` 接替 |
| [`.25`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.25) | 预发布 | 预发布候选，已被 `.26` 接替，未发布 |
| [`.24`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.24) | 正式版 | 已被 `.26` 接替 |
| [`.23`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.23) | 正式版 | 已被 `.24` 接替 |
| [`.22`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.22) | 正式版 | 已被 `.23` 接替 |
| [`.21`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.21) | 正式版 | 已被 `.22` 接替 |
| [`.20`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.20) | 正式版 | 已被 `.21` 接替 |
| [`.19`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.19) | 预发布 | 预发布候选，已被 `.20` 接替，未发布 |
| [`.18`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.18) | 正式版 | 已被 `.20` 接替 |
| [`.17`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.17) | 正式版 | 已被 `.18` 接替 |
| [`.16`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.16) | 正式版 | 已被 `.17` 接替 |
| [`.15`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.15) | 正式版 | 已被 `.16` 接替 |
| [`.14`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.14) | 正式版 | 已被 `.15` 接替 |
| [`.13`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.13) | 正式版 | 已被 `.14` 接替 |
| [`.12`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.12) | 预发布 | 预发布候选，已被 `.13` 接替，未发布 |
| [`.11`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.11) | 正式版 | 已被 `.13` 接替 |
| [`.10`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.10) | 正式版 | 已被 `.11` 接替 |
| [`.9`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.9) | 正式版 | 已被 `.10` 接替 |
| [`.8`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.8) | 正式版 | 已被 `.9` 接替 |
| [`.7`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.7) | 预发布 | **无法编译**，切勿构建（`.8` 已修正） |
| [`.6`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.6) | 正式版 | 已被 `.8` 接替 |
| [`.5`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.5) | 正式版 | 已被 `.6` 接替 |
| [`.2`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.2)–[`.4`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.4) | 预发布 | 历史候选，未发布 |
| [`.1`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.1) | 预发布 | 首个候选，未发布 |
| [`.0`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.0) | 正式版 | 已被 `.5` 接替 |

## 文档

- [BUILDING.md](BUILDING.md)：构建 runtime 与源码包
- [MAINTENANCE.md](MAINTENANCE.md)：上游审查、补丁准入、免开关例外与发布政策
- [SECURITY.md](SECURITY.md)：安全问题报告
- [docs/upstream-reviews.md](docs/upstream-reviews.md) 与 [docs/patch-notes.md](docs/patch-notes.md)：审查记录与补丁设计说明

## 许可

本仓库中的 Wine 及源自 Wine/CrossOver Wine 的修改以 LGPL-2.1-or-later 授权，见 [`LICENSE`](LICENSE)。其中补丁 `0424` 由其作者仅以 LGPL-2.1 授权（见补丁头），因此包含它的构建适用 2.1 版。上游提交保留原作者信息。本仓库不改变 Runeon App 的许可。
