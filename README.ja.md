# Runeon Wine

[English](README.md) | [Chinese](README.zh-CN.md) | [Japanese](README.ja.md)

> 英語版が正です。中国語版と日本語版は参考用の完全な翻訳です。

Runeon Wine は、Runeon の Steam Baseline runtime のソースを公開で管理するリポジトリです。固定した CrossOver Wine のベースライン、上流からのバックポート、Runeon のパッチ、そして出荷したすべての runtime の対応ソースを再構築するスクリプトを含みます。一般的な互換性を約束するものではなく、Runeon App、Steam、ゲーム、Apple の非公開グラフィックス コンポーネントは含みません。

## ベースラインと現行版

- `cx27p-*` のベース：CrossOver Preview 20261211 の Wine `11.23` ソースツリー。[`base/crossover-preview-20261211-wine-11.23.json`](base/crossover-preview-20261211-wine-11.23.json) で固定。公開ダウンロードはありません（[BUILDING.md](BUILDING.md) を参照）
- `cx26.3-*` のベース：`crossover-sources-26.3.0.tar.gz`、Wine `11.0`。[`base/crossover-26.3-wine-11.0.json`](base/crossover-26.3-wine-11.0.json) で固定
<!-- release-facts:current-patch-set -->
- 現在の正式ソース：[`cx27p-wine11.23-runeon.1`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx27p-wine11.23-runeon.1)。CrossOver Preview 20261211 の Wine 11.23 ソースツリーがベース。定義はそのタグの [`patchsets/cx27p-wine11.23-runeon.1`](https://github.com/Codewave-Seki/runeon-wine/blob/cx27p-wine11.23-runeon.1/patchsets/cx27p-wine11.23-runeon.1/manifest.json)
- 上流のレビュー範囲：完全な監査は `wine-11.15` まで、絞り込みスイープは `wine-11.23` まで。[MAINTENANCE.md](MAINTENANCE.md#review-records) を参照

## リポジトリ構成

| パス | 内容 |
|---|---|
| `base/` | 固定したソースアーカイブの URL、SHA-256、ソースルート |
| `patchsets/<id>/` | 1 つのパッチセットの `series` と `manifest.json`。スクリプトは最新の `cx26.3-*` を使い、`RUNEON_WINE_PATCHSET_DEFINITION=patchsets/<id>` で別のものを選べます。`.2`–`.8` は各タグにのみ存在 |
| `patches/upstream/`、`patches/runeon/` | WineHQ からのバックポートと Runeon のパッチ |
| `release-manifests/` | 公開した各 Release のコミット、Release URL、アセット名、サイズ、SHA-256、状態 |
| `tests/`、`scripts/` | プローブとチェック。取得、適用、検証、バンドル用スクリプト |
| `docs/` | 上流レビューの記録とパッチの設計メモ（英語） |

## 範囲と境界

- Wine ソースツリー、ビルド出力、runtime アーカイブ、prefix、ユーザーデータ、診断情報はコミットしません。
- `D3DMetal.framework`、`libd3dshared.dylib`、GPTK の非公開オーバーレイはダウンロード、ミラー、配布しません。
- きれいに適用できても、上流コミットはレビューを経るまでパッチセットに入りません。`ntdll`、`server`、`wow64`、ローダー、`winemac.drv`、`win32u`、Unix/server プロトコルの変更は ABI に影響しうるため、個別にレビューして判断した単独の修正を除き取り込みません。例外は macOS 固有の動作を修正する上流の修正で、CrossOver が変更していない Wine のコードだけを変え、プロトコルや共有構造体を変えないものは、レビューを経てまとめて取り込みます（`CLAUDE.md` §3 参照）。
- Runeon のパッチは呼び出し側が明示的に有効にするもので、ゲーム名や AppID では判定しません。例外は [MAINTENANCE.md](MAINTENANCE.md#product-patches-without-an-opt-in) に記載しています。
- ユーザーに出荷した runtime には、同一のパッチセットバンドル、完全な対応ソース、SHA-256 ファイルを含む不変の正式版 Release があります。候補はプレリリースのままです。タグと Release アセットは移動、差し替え、削除しません。
- runtime のパッケージ化、署名、配布は Runeon の製品リポジトリが行います。

## 検証とビルド

```bash
scripts/static-check.sh
source_root="$(scripts/fetch-source.sh)"
scripts/integration-check.sh "$source_root"
```

`integration-check.sh` は固定ベースラインの一時コピーにすべてのパッチを順に適用し、検証マーカーを確認し、同じ series を二重に適用できないことを確かめます。Release 用のバンドルをビルドするには：

```bash
export RUNEON_WINE_PATCHSET_DEFINITION=patchsets/cx26.3-wine11.0-runeon.48
source_root="$(scripts/fetch-source.sh)"
scripts/apply-series.sh "$source_root"
scripts/build-source-bundle.sh "$source_root" dist
scripts/build-patchset-bundle.sh dist
```

以前のパッチセットを再構築するには、同じようにその定義を選ぶか、タグをチェックアウトします（`.2`–`.8` はタグのチェックアウトが必要）。ビルド手順の全体は [BUILDING.md](BUILDING.md) にあります。

## リリース履歴

各 Release にはパッチセットバンドル、完全な対応ソース、2 つの SHA-256 ファイルが含まれ、そのパッチセットで追加された内容は Release ノートに記載しています。

| パッチセット | 状態 | 説明 |
|---|---|---|
| [`cx27p-wine11.23-runeon.1`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx27p-wine11.23-runeon.1) | 正式版、latest | 現行版 |
| [`cx27p-wine11.23-runeon.0`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx27p-wine11.23-runeon.0) | 正式版 | `cx27p-wine11.23-runeon.1` で置き換え済み |
| [`.54`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.54) | 正式版 | `cx27p-wine11.23-runeon.0` で置き換え済み |
| [`.53`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.53) | 正式版 | `.54` で置き換え済み |
| [`.52`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.52) | 正式版 | `.53` で置き換え済み |
| [`.51`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.51) | 正式版 | `.52` で置き換え済み |
| [`.50`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.50) | 正式版 | `.51` で置き換え済み |
| [`.49`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.49) | 正式版 | `.50` で置き換え済み |
| [`.48`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.48) | 正式版 | `.49` で置き換え済み |
| [`.47`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.47) | 正式版 | `.48` で置き換え済み |
| [`.46`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.46) | 正式版 | `.47` で置き換え済み |
| [`.45`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.45) | 正式版 | `.46` で置き換え済み |
| [`.44`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.44) | 正式版 | `.45` で置き換え済み |
| [`.43`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.43) | 正式版 | `.44` で置き換え済み |
| [`.42`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.42) | 正式版 | `.43` で置き換え済み |
| [`.41`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.41) | 正式版 | `.42` で置き換え済み |
| [`.40`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.40) | 正式版 | `.41` で置き換え済み |
| [`.39`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.39) | 正式版 | `.40` で置き換え済み |
| [`.38`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.38) | 正式版 | `.39` で置き換え済み |
| [`.37`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.37) | 正式版 | `.38` で置き換え済み |
| [`.36`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.36) | 正式版 | `.37` で置き換え済み |
| [`.35`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.35) | 正式版 | `.36` で置き換え済み |
| [`.34`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.34) | 正式版 | `.35` で置き換え済み |
| [`.33`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.33) | 正式版 | `.34` で置き換え済み |
| [`.32`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.32) | 正式版 | `.33` で置き換え済み |
| [`.31`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.31) | 正式版 | `.32` で置き換え済み |
| [`.30`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.30) | 正式版 | `.31` で置き換え済み |
| [`.29`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.29) | 正式版 | `.30` で置き換え済み |
| [`.28`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.28) | 正式版 | `.29` で置き換え済み |
| [`.27`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.27) | 正式版 | `.28` で置き換え済み |
| [`.26`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.26) | 正式版 | `.27` で置き換え済み |
| [`.25`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.25) | プレリリース | プレリリース候補。`.26` で置き換え済み、未出荷 |
| [`.24`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.24) | 正式版 | `.26` で置き換え済み |
| [`.23`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.23) | 正式版 | `.24` で置き換え済み |
| [`.22`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.22) | 正式版 | `.23` で置き換え済み |
| [`.21`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.21) | 正式版 | `.22` で置き換え済み |
| [`.20`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.20) | 正式版 | `.21` で置き換え済み |
| [`.19`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.19) | プレリリース | プレリリース候補。`.20` で置き換え済み、未出荷 |
| [`.18`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.18) | 正式版 | `.20` で置き換え済み |
| [`.17`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.17) | 正式版 | `.18` で置き換え済み |
| [`.16`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.16) | 正式版 | `.17` で置き換え済み |
| [`.15`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.15) | 正式版 | `.16` で置き換え済み |
| [`.14`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.14) | 正式版 | `.15` で置き換え済み |
| [`.13`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.13) | 正式版 | `.14` で置き換え済み |
| [`.12`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.12) | プレリリース | プレリリース候補。`.13` で置き換え済み、未出荷 |
| [`.11`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.11) | 正式版 | `.13` で置き換え済み |
| [`.10`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.10) | 正式版 | `.11` で置き換え済み |
| [`.9`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.9) | 正式版 | `.10` で置き換え済み |
| [`.8`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.8) | 正式版 | `.9` で置き換え済み |
| [`.7`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.7) | プレリリース | **コンパイルできません**。ビルドしないでください（`.8` で修正） |
| [`.6`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.6) | 正式版 | `.8` で置き換え済み |
| [`.5`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.5) | 正式版 | `.6` で置き換え済み |
| [`.2`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.2)–[`.4`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.4) | プレリリース | 過去の候補。未出荷 |
| [`.1`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.1) | プレリリース | 最初の候補。未出荷 |
| [`.0`](https://github.com/Codewave-Seki/runeon-wine/releases/tag/cx26.3-wine11.0-runeon.0) | 正式版 | `.5` で置き換え済み |

## ドキュメント

- [BUILDING.md](BUILDING.md)：runtime とソースバンドルのビルド
- [MAINTENANCE.md](MAINTENANCE.md)：上流レビュー、パッチの受け入れ条件、opt-in の例外、リリース方針
- [SECURITY.md](SECURITY.md)：セキュリティ問題の報告
- [docs/upstream-reviews.md](docs/upstream-reviews.md) と [docs/patch-notes.md](docs/patch-notes.md)：レビュー記録とパッチの設計メモ

## ライセンス

このリポジトリの Wine と、Wine/CrossOver Wine に由来する変更は LGPL-2.1-or-later でライセンスされています。[`LICENSE`](LICENSE) を参照してください。パッチ `0424` だけは作者が LGPL-2.1 のみでライセンスしており（パッチのヘッダーを参照）、これを含むビルドにはバージョン 2.1 が適用されます。上流のコミットは元の作者情報を保持します。このリポジトリは Runeon App のライセンスを変更しません。
