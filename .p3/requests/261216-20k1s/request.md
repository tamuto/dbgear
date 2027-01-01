---
id: 261216-20k1s
title: MySQL に無いトリガー・Index の指定を扱う
status: resolved
milestone: 261231-8prc3
tags:
  - schema
areas:
  - packages/dbgear
  - packages/dbgear/dbgear/dbio/templates/mysql/__init__.py
  - packages/dbgear/dbgear/operations.py
  - packages/dbgear/tests
  - docs/spec_schema.md
workstreams:
  dbgear:
    branch: req/261216-20k1s-mysql-index
lastPreflight: PF-20270101-220336-d566
workStartedAt: 2027-01-01T22:21:20.724Z
rev: 7
createdAt: 2026-12-16T01:25:54.977Z
updatedAt: 2027-01-01T22:25:39.235Z
updatedBy: ai:antigravity
---

## 背景

MySQL に無い指定が、そのまま SQL に出力されて失敗する（コードレビューでの指摘）。

- トリガーの `condition`: `CREATE_TRIGGER_TEMPLATE` が `WHEN (...)` を出す。これは PostgreSQL / SQLite の書き方で、MySQL には無い
- トリガーの `timing` の `INSTEAD OF`: MySQL には無い（BEFORE / AFTER だけ）
- Index の `partial_condition`: `CREATE_INDEX_TEMPLATE` が `WHERE ...` を出す。MySQL には部分インデックスが無い

## 決めたこと

- トリガーの `condition` は、本体を IF で囲んで実現する:
  ```sql
  CREATE TRIGGER env.name BEFORE INSERT ON env.table
  FOR EACH ROW
  BEGIN
    IF (<condition>) THEN
      <body>
    END IF;
  END
  ```
  `body` の末尾に `;` が無ければ補う。`condition` が無いときの出力は今のまま
- `timing` が `INSTEAD OF` のトリガーと、`partial_condition` のある Index は **エラー** にする。エラーは **DB を変更する前**（`apply` でデータベースやテーブルを作る前）に、対象のスキーマ全体を確かめて出し、どのトリガー・どのテーブルのどの Index かを示す。何も変更せずに止める

## 直す場所

- `packages/dbgear/dbgear/dbio/templates/mysql/__init__.py`（`CREATE_TRIGGER_TEMPLATE`）
- `packages/dbgear/dbgear/operations.py`（DB を変更する前の確認）
- 必要なら `docs/spec_schema.md` に、MySQL で使えない指定を書く

## 完了条件

- `condition` のあるトリガーが、IF で囲んだ本体の SQL になる
- `INSTEAD OF` のトリガー・`partial_condition` のある Index があると、DB を変更する前にエラーで止まる
- テストを追加・更新し、既存のテストが通る
