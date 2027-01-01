---
id: 261216-xv5fn
title: xlsx データソースで文字列セルを数値に変換しない
status: resolved
milestone: 261231-8prc3
tags:
  - data
areas:
  - packages/dbgear
  - packages/dbgear/dbgear/models/datasources/xlsxsource.py
  - packages/dbgear/tests/models/datasources/test_xlsxsource.py
workstreams:
  dbgear:
    branch: req/261216-xv5fn-xlsx
lastPreflight: PF-20270101-220544-274a
workStartedAt: 2027-01-01T22:18:49.432Z
rev: 7
createdAt: 2026-12-16T01:25:54.755Z
updatedAt: 2027-01-01T22:20:54.949Z
updatedBy: ai:antigravity
---

## 背景

xlsx データソース（`packages/dbgear/dbgear/models/datasources/xlsxsource.py` の `_convert_cell_value`）は、**文字列セル** の値が数値に見えると int / float に変換する。そのため文字列として入れた `"007"`・郵便番号・電話番号などの先頭の 0 が消える（コードレビューでの指摘）。

## 決めたこと

- 文字列セルを数値に変換する処理（`'.' in value` なら float、それ以外は int を試す部分）を **やめ**、文字列のまま渡す
- ほかの変換は今のまま残す: 数値セル（整数になる float は int）、日付セル（isoformat）、文字列の前後の空白の除去、`NOW()` / `CURRENT_TIMESTAMP` → `NOW()`、`SYSTEM` / `CURRENT_USER` → `SYSTEM`、`NULL` / 空文字 → None

## 影響（振る舞いが変わる点）

- 文字列セルの `"123"` は文字列 `"123"` として渡る。数値型のカラムには MySQL が暗黙に変換するので、入る値は変わらない
- JSON カラム（ドットで区切った見出しから組み立てる値）の中では、文字列セルの値が数値ではなく文字列になる（例: `1` → `"1"`）

## 直す場所

- `packages/dbgear/dbgear/models/datasources/xlsxsource.py`

## 完了条件

- 文字列セルの `"007"` が `"007"` のまま読める
- 数値セル・日付セル・`NULL` / 空文字・`NOW()` の扱いが今と同じ
- xlsx データソースのテストを追加し（openpyxl は任意の extra なので、無い環境では飛ばす）、既存のテストが通る
