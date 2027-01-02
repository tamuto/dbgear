---
id: 261216-k8rey
title: mapping 内のスキーマ間の名前の衝突をエラーにする
status: resolved
milestone: 261231-8prc3
tags:
  - schema
areas:
  - packages/dbgear
  - packages/dbgear/dbgear/models/mapping.py
  - packages/dbgear/dbgear/models/schema.py
  - packages/dbgear/dbgear/operations.py
  - packages/dbgear/tests
workstreams:
  dbgear:
    branch: req/261216-k8rey-mapping
lastPreflight: PF-20270101-201631-bae8
workStartedAt: 2027-01-01T21:33:16.014Z
rev: 7
createdAt: 2026-12-16T01:25:53.969Z
updatedAt: 2027-01-01T21:37:34.295Z
updatedBy: ai:antigravity
---

## 背景

mapping の `schemas` に複数のスキーマを並べたとき、別々のスキーマに同名のテーブルがあると、片方が黙って上書きされる（コードレビューでの指摘）。

- `Mapping.build_schema` は `Schema.merge` で、テーブル名をキーにした dict を update するだけ（`packages/dbgear/dbgear/models/schema.py`）
- `operations.insert_data` も `dm.schema_name` を使わず、テーブル名だけでテーブルを引く
- mapping は 1 つの DB なので、同名のテーブルを両方作ることはできない

## 決めたこと

- `build_schema` で **別のスキーマ名** から来たテーブル・ビュー・トリガー・プロシージャの名前が衝突したら **エラー** にする。エラーには名前と、衝突したスキーマ名を両方出す
- 環境の `schema.yaml` が **同じスキーマ名** の定義を上書きするのは、これまでどおり許す（プロジェクトのスキーマ → 環境のスキーマの順で、同じスキーマ名どうしの上書き）
- エラーは DB を変更する前に出る（`apply` は各 mapping で `build_schema` してから DB を変更しているので、その順を保つ）

## 直す場所

- `packages/dbgear/dbgear/models/mapping.py`（`build_schema`）、必要なら `packages/dbgear/dbgear/models/schema.py`（`merge`）

## 完了条件

- 別のスキーマに同名のテーブル（ビュー・トリガー・プロシージャも）があると、名前と両方のスキーマ名を示すエラーになる
- 環境の `schema.yaml` による同じスキーマの上書きは、今までどおり動く
- テストを追加し、既存のテストが通る
