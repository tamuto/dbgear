---
id: 261216-yf6zk
title: 生成列のあるテーブルをバックアップから戻せるようにする
status: resolved
milestone: 261231-8prc3
tags:
  - restore
areas:
  - packages/dbgear
  - packages/dbgear/dbgear/dbio/table.py
  - packages/dbgear/dbgear/dbio/templates/mysql/__init__.py
  - packages/dbgear/tests/dbio/test_template_engine.py
  - packages/dbgear/tests/test_operations_dryrun.py
workstreams:
  dbgear:
    branch: req/261216-yf6zk
lastPreflight: PF-20270101-220812-b24b
workStartedAt: 2027-01-01T22:26:23.533Z
rev: 7
createdAt: 2026-12-16T01:25:54.537Z
updatedAt: 2027-01-01T22:29:47.375Z
updatedBy: ai:antigravity
---

## 背景

バックアップからのリストア（`packages/dbgear/dbgear/dbio/templates/mysql/__init__.py` の `RESTORE_TABLE_TEMPLATE`・`RESTORE_TABLE_UPDATE_TEMPLATE`）は `INSERT IGNORE INTO t SELECT * FROM bak_…`・`REPLACE INTO t SELECT * FROM bak_…` で行っている。生成列（`Column.expression`）にも値を入れようとするので、MySQL が拒否し（エラー 3105）、生成列のあるテーブルはリストアに毎回失敗する（コードレビューでの指摘）。INSERT 側（`table.insert`）は生成列を除いている。

## 決めたこと

- **最小の修正** にする: リストアの 2 つのテンプレートを、`SELECT *` から **列名を明示する形** に変える。列は今のスキーマ定義の列から生成列（`expression` がある列）を除いたもの
  - 例: `INSERT IGNORE INTO env.t (a, b) SELECT a, b FROM env.bak_t_<ymd>`
- バックアップの実際の列を調べて共通の列だけ戻す案は採らない。テーブルのレイアウトが変わっていてエラーで止まる動きは今のまま
- `--patch`（パッチによる復元）は変えない

## 影響

- 生成列のあるテーブルが戻せるようになる（生成列の値は DB が計算し直す）
- 生成列の無いテーブルは結果が変わらない。列の対応が位置から列名に変わるので、列の順番だけを入れ替えた変更でも正しく戻る

## 直す場所

- `packages/dbgear/dbgear/dbio/templates/mysql/__init__.py`（リストアの 2 つのテンプレート）
- `packages/dbgear/dbgear/dbio/table.py`（`restore`・`restore_update` が列名を渡す）

## 完了条件

- リストアの SQL が、生成列を除いた列名を INSERT 側と SELECT 側の両方に並べる
- 生成列の無いテーブルでも列名を並べた SQL になる
- テンプレートのテスト（`tests/dbio/test_template_engine.py` など）を追加・更新し、既存のテストが通る
