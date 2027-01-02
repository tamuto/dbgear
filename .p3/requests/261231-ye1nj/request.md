---
id: 261231-ye1nj
title: ER図の関連テーブル探索を幅優先探索にし、指定階層内の取りこぼしを防ぐ
status: resolved
milestone: 261231-8prc3
tags:
  - er-diagram
areas:
  - packages/dbgear-doc
  - packages/dbgear-doc/dbgear_doc/er_diagram.py
  - packages/dbgear-doc/tests/
workstreams:
  dbgear:
    branch: req/261231-ye1nj-er
lastPreflight: PF-20261231-003455-53e2
workStartedAt: 2026-12-31T00:38:16.591Z
rev: 7
createdAt: 2026-12-31T00:32:14.757Z
updatedAt: 2026-12-31T00:40:30.056Z
updatedBy: ai:antigravity
---

## 背景

`packages/dbgear-doc/dbgear_doc/er_diagram.py` の `collect_related_tables`（20〜78 行目）は、中心テーブルから `references`（参照先）または `referenced_by`（参照元）を `level` 階層たどる際に、単一の `visited: set[str]` を共有した再帰の深さ優先探索（DFS）を行っている。

`level >= 2` のときに、あるテーブル `C` へ中心テーブル `A` から **長い経路（残り `level` が小さい）** と **短い経路（残り `level` が大きい）** の両方で到達できる場合、DFS が先に長い経路で `C` を訪問すると `C` が `visited` に入り、残り `level == 0` などで `C` の先の探索が打ち切られる。その後、短い経路から `C` に到達しても `start_qkey in visited`（`referenced_by` ではさらに `qkey in visited`）でスキップされるため、`C` の参照先・参照元（本来は `A` から `level` 以内で到達可能なテーブル）が取りこぼされる。また、結果が `table.relations` や `all_tables` の並び順に依存する。

- **確かさ**: 再現した（`uv run python -c ...` で `collect_related_tables` を直接実行して確認）
  - `direction='references'`, `level=2`（`A -> B`, `A -> C`, `B -> C`, `C -> D`、期待結果: `['s.A', 's.B', 's.C', 's.D']`）
    - `A` のリレーション順が `[B, C]` のとき: `['s.A', 's.B', 's.C']`（`s.D` が欠落）
    - `A` のリレーション順が `[C, B]` のとき: `['s.A', 's.B', 's.C', 's.D']`
  - `direction='referenced_by'`, `level=2`（`B -> A`, `C -> A`, `C -> B`, `D -> C`、期待結果: `['s.A', 's.B', 's.C', 's.D']`）
    - `all_tables` で `B` が `C` より前のとき: `['s.A', 's.B', 's.C']`（`s.D` が欠落）
    - `all_tables` で `C` が `B` より前のとき: `['s.A', 's.B', 's.C', 's.D']`

## 決めたこと

- `collect_related_tables` の探索方式を再帰 DFS から **幅優先探索（BFS、`collections.deque`）** に変更する
  - 各テーブルに必ず最短ホップ数で最初に到達するため、指定された `level` 以内にある参照先（`references`）・参照元（`referenced_by`）のテーブルを、リレーションやテーブルの定義順に依存せずすべて収集できる
  - 自己参照や循環参照があっても無限ループしない
- `collect_related_tables(all_tables, start_qkey, direction, level, visited=None) -> set[str]` の関数シグネチャと境界条件の振る舞いは維持する
  - `level < 0` のときは何も追加せず `visited`（`None` なら空集合）を返す
  - `level == 0` のときは `start_qkey` を `visited` に含めて返す（既に `visited` に含まれていればそのまま返す）
  - `visited` が渡された場合はその集合を更新して返す（呼び出し時に既に `visited` に入っているテーブルは既訪問としてスキップする）
- 対象は `collect_related_tables` の探索不具合の修正に限定し、CLI オプションの仕様や複数中心テーブル指定時の挙動は変えない

## 直す場所

- `packages/dbgear-doc/dbgear_doc/er_diagram.py`（`collect_related_tables`）
- `packages/dbgear-doc/tests/`（`collect_related_tables` のユニットテストを追加）

## 完了条件

- `references`・`referenced_by` の両方で、長い経路と短い経路が合流するグラフ（ダイヤモンド・ショートカット構造）に対して `level >= 2` で指定階層内のテーブルが欠落せず収集される
- リレーションや `all_tables` の並び順を変えても同じテーブル集合が返る
- 自己参照・循環参照、`level == 0`、`level < 0`、クロススキーマ参照、`all_tables` に存在しない参照先が正しく扱われる
- 上記を確かめるテストを追加し、`packages/dbgear-doc` の既存テストと lint がすべて通る
