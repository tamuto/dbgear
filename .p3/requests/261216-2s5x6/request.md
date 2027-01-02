---
id: 261216-2s5x6
title: apply の事前チェックと失敗時の復旧方法の表示
status: resolved
milestone: 261231-8prc3
tags:
  - apply
areas:
  - packages/dbgear
  - packages/dbgear/dbgear/operations.py
  - packages/dbgear/tests
workstreams:
  dbgear:
    branch: req/261216-2s5x6-apply
lastPreflight: PF-20270101-215941-95c3
workStartedAt: 2027-01-01T22:04:21.812Z
rev: 7
createdAt: 2026-12-16T01:25:54.413Z
updatedAt: 2027-01-01T22:17:16.219Z
updatedBy: ai:antigravity
---

## 背景

`apply` は、テーブルをすべて作り直した（backup → drop → create）後に初期データを投入する。投入の途中で例外が起きると処理全体が止まり、空のテーブルが残る（コードレビューでの指摘）。

- 例: datamodel に対応するテーブルがスキーマに無いと KeyError（`operations.py` の `insert_data` の `schema.tables[dm.table_name]`）、データソースのファイルが無い・壊れている
- データはバックアップテーブル `bak_<table>_<ymd>` に残っているが、戻すには `<ymd>` を自分で調べて `--restore-only --backup-key` を指定する必要がある

## 決めたこと

- **事前チェック**: DB を変更する前に、投入の対象になる datamodel について次を確かめる。問題があれば全部をログに出し、**何も変更せずに** 止める
  - datamodel に対応するテーブルがスキーマにある
  - データソースを読める（ファイルがある・読み込みと変数の展開ができる）。事前チェックで読んだ結果は投入にそのまま使い、同じファイルを二度読まない
- **復旧方法の表示**: それでも DB を変更した後に失敗したら、例外をそのまま上げる前に、使ったバックアップのキー（`<ymd>`）と、そのキーで戻すための `dbgear apply ... --restore-only --backup-key <ymd>` の実行例（今回の deploy・env・`--database`・`--target` / `--all` を入れたもの）をエラーのログに出す

## 直す場所

- `packages/dbgear/dbgear/operations.py`（`apply`・`insert_data` と事前チェック）

## 関係する要望

- 261216-dnww2（CLI の失敗時に終了コード 1 を返す）: 事前チェックで止まったときの終了コードはそちらの決まりに従う。この要望はそれを待たずに進められる

## 完了条件

- スキーマに無いテーブルの datamodel や読めないデータソースがあると、DB を変更せずに、問題を全部示して止まる
- DB を変更した後に失敗すると、バックアップのキーと復旧のコマンド例がログに出る
- テスト（DB 接続をモックにしたものでよい）を追加し、既存のテストが通る
