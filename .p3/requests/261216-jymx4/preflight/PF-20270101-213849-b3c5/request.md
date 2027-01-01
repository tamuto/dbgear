# 261216-jymx4 新しく作ったテーブルのトリガーも作る（--target 指定時）

## 背景

`--target` で、まだ DB に無いテーブルを指定して `apply` すると、そのテーブルに紐づくトリガーが作られない（コードレビューでの指摘）。

- `packages/dbgear/dbgear/operations.py` の `create_table` は、テーブルが無ければ作成して `continue` するので、紐づくトリガーを作る処理に進まない
- その後のトリガーのループも `target != tr.trigger_name` で飛ばす
- テーブルがあった（drop & create した）場合はトリガーも作り直すので、2 つの経路で動きが違う

## 決めたこと

- テーブルを新しく作ったときも、作り直したときと同じように、そのテーブルに紐づくトリガー（`tr.table_name == tbl.table_name`）を作る。作ったトリガーは `recreated_triggers` に記録し、後のトリガーのループで二重に作らない

## 直す場所

- `packages/dbgear/dbgear/operations.py`（`create_table`）

## 完了条件

- `--target <新しいテーブル>` で、そのテーブルのトリガーも作られる
- `--all` のときにトリガーが二重に作られない
- テスト（DB 接続をモックにしたものでよい）を追加し、既存のテストが通る