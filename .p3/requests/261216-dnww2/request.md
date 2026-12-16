---
id: 261216-dnww2
title: CLI の失敗時に終了コード 1 を返す
status: resolved
milestone: 261216-dve9y
tags:
  - cli
areas:
  - packages/dbgear
  - packages/dbgear/dbgear/main.py
  - packages/dbgear/tests
  - packages/dbgear/README.md
workstreams:
  dbgear:
    branch: req/261216-dnww2-cli-1
lastPreflight: PF-20261216-013051-4eef
workStartedAt: 2026-12-16T01:33:06.270Z
rev: 7
createdAt: 2026-12-16T01:05:41.996Z
updatedAt: 2026-12-16T01:35:50.149Z
updatedBy: ai:claude
---

## 背景

`dbgear` CLI は失敗しても終了コード 0 で終わることがあり、CI やスクリプトから失敗を判別できない（コードレビューでの指摘）。

- `packages/dbgear/dbgear/main.py` の `apply` の引数チェック（`--target` も `--all` も無い、`--backup-key` の誤用・形式不正、`--index-only` / `--restore-backup` の組み合わせ誤り）は `logging.error` を出して `return` するだけで、終了コードは 0 になる
- プラグインコマンドの `plugin.execute(args, project)` の戻り値は無視されている。dbgear-doc の `execute()` は `schema.yaml` が無いときなどに `False` を返すが、終了コードは 0 になる
- 例外で落ちた場合は Python が 1 を返している（これは今のまま）

## 決めたこと

- 失敗時の終了コードは **すべて 1** にする（引数の組み合わせの誤り・プラグインの失敗のどちらも）。種類ごとに分けない。argparse 自身が出す引数エラー（終了コード 2）はこれまでどおり変えない
  - 理由: 呼び出し側は 0 か 0 以外かで判定できれば足り、区別を増やすより単純さを優先する
- 範囲は **終了コードだけ**。例外の表示（トレースバック）の整形は行わない
- プラグインの `execute()` が `False` を返したときを失敗として 1 にする。`True` と `None`（戻り値なし）は成功として 0 にする（戻り値を返さない既存プラグインとの互換のため）

## 直す場所

- `packages/dbgear/dbgear/main.py`: `execute()` が失敗時に終了コード 1 で終わるようにする（例: 失敗時に `sys.exit(1)`、または `execute()` が終了コードを返し、エントリポイント側で `sys.exit` する）
- 必要ならドキュメント（`packages/dbgear/README.md` など）に終了コードの決まりを追記する

## 完了条件

- `apply` の引数チェックで失敗するすべての経路で、終了コードが 1 になる
- プラグインの `execute()` が `False` を返すと終了コードが 1、`True` / `None` なら 0 になる
- 正常に終わったとき・`dbgear` をサブコマンドなしで実行してヘルプを表示したときは、終了コードが 0 のまま
- 上記を確かめるテストを追加し、既存のテストが通る
