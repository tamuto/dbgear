---
id: 261216-8hsvm
title: dryrun で状態を模擬し実行と同じ SQL を出す
status: resolved
milestone: 261231-8prc3
tags:
  - apply
areas:
  - packages/dbgear
  - packages/dbgear/dbgear/operations.py
  - packages/dbgear/dbgear/dbio/
  - packages/dbgear/tests/
workstreams:
  dbgear:
    branch: req/261216-8hsvm-dryrun-sql
lastPreflight: PF-20270101-213236-bcdd
workStartedAt: 2027-01-01T21:39:14.795Z
rev: 7
createdAt: 2026-12-16T01:25:54.193Z
updatedAt: 2027-01-01T21:45:09.247Z
updatedBy: ai:antigravity
---

## 背景

`apply --dryrun` の出力が、実際に実行したときと合わない（コードレビューでの指摘）。存在確認（`is_exist` など）は本物の DB に対して行うのに、作成・削除・バックアップは実行しないため。

- テーブルを作り直す場合、バックアップを実行しないので `is_exist_backup` が偽になり、バックアップの後に行われるはずのリストアの SQL が出力されない（`operations.py` の `insert_data`）
- `--all drop` では、データベースを削除したはずなのにテーブルが残っているものとして、backup・drop・create が出力される（実際は create だけ）

## 決めたこと

- **状態を模擬する**: dryrun の間、作る・消すはずのもの（データベース・テーブル・ビュー・トリガー・プロシージャ・バックアップテーブル）を手元で記録し、存在確認はその記録を優先して答える。記録に無いものは本物の DB に問い合わせる
  - データベースを消したら、その中のものはすべて無いものとして扱う
- 結果として、実際に実行したときと同じ順・同じ内容の SQL が出力される
- dryrun でない実行の動きは変えない

## 直す場所

- `packages/dbgear/dbgear/operations.py`（`Operation` に dryrun の状態を持たせ、存在確認を通す）、必要なら `packages/dbgear/dbgear/dbio/*.py`

## 完了条件

- テーブルを作り直す dryrun で、backup → drop → create → 初期データ → リストアの SQL が出る
- `--all drop` の dryrun で、データベースの drop / create の後はテーブルの create だけが出る
- dryrun でない実行の SQL が変わらない
- テスト（DB 接続をモックにしたものでよい）を追加し、既存のテストが通る
