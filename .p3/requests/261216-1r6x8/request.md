---
id: 261216-1r6x8
title: 初期データの SQL 関数の判定を値全体・行ごとにする
status: resolved
milestone: 261231-8prc3
tags:
  - data
areas:
  - packages/dbgear
  - packages/dbgear/dbgear/dbio/table.py
  - packages/dbgear/tests
  - docs/spec_datamodel.md
workstreams:
  dbgear:
    branch: req/261216-1r6x8-sql
lastPreflight: PF-20270101-221120-e4f5
workStartedAt: 2027-01-01T22:30:56.789Z
rev: 7
createdAt: 2026-12-16T01:25:54.303Z
updatedAt: 2027-01-01T22:37:37.139Z
updatedBy: ai:antigravity
---

## 背景

初期データの INSERT（`packages/dbgear/dbgear/dbio/table.py` の `_col_value`）は、値に `(` が含まれていれば SQL 関数とみなして SQL に直接埋め込む。また、この判定を **先頭行 `items[0]` だけ** で行い、結果を全行に使っている（コードレビューでの指摘）。

- `株式会社(仮)` のような普通の文字列が SQL に埋め込まれ、構文エラーになる（値によっては SQL インジェクションになる）
- 先頭行が `NOW()` だと、2 行目以降のそのカラムの値は無視されて `NOW()` になる。逆に 2 行目以降の `NOW()` は文字列 `'NOW()'` として入る
- 先頭行にカラムが無いと、nullable のカラムでも ValueError になる

既存のデータ（`etc/` のテストデータに 72 箇所）は `NOW()` を SQL 関数として埋め込む動きに頼っているので、この仕様は残す。

## 決めたこと

- **判定を厳しくする**（互換を保つ案。関数を `!sql` などで明示させる案は、既存の `NOW()` の書き換えが要るので採らない）
  - 文字列の値の **全体** が `^[A-Za-z_][A-Za-z0-9_]*\(.*\)$`（英字の関数名 + 括弧）に合うときだけ、SQL 関数として埋め込む。それ以外は必ずバインド変数で渡す
  - 判定は **行ごと・カラムごと** に行う
  - 判定結果（埋め込むカラム・入れるカラムの組）が同じ行が **続く区間ごと** に INSERT 文を作って実行する。行の順序は変えない（AUTO_INCREMENT の採番順を保つため）
- 行に値が無いカラムは、nullable か `default_value` がある（または `auto_increment`）なら、その行の INSERT から外して DB の既定値に任せる。どれにも当たらなければ、何行目のどのカラムかを示して ValueError にする
- SQL 関数を埋め込む決まり（上の形のときだけ埋め込む）を `docs/spec_datamodel.md` に書く

## 影響（振る舞いが変わる点）

- 2 行目以降の値は、先頭行に関係なくそれぞれの値で入る（今は先頭行が `NOW()` だと無視されている）。投入されるデータが変わる
- `abc(def)` のように関数呼び出しの形をした普通の文字列は、これまでどおり関数として扱われる

## 直す場所

- `packages/dbgear/dbgear/dbio/table.py`（`_col_value`・`insert`）
- `docs/spec_datamodel.md`

## 完了条件

- `株式会社(仮)` などの値が文字列のまま入る
- `NOW()` などの関数の形の値は、どの行にあってもその行だけ SQL 関数として埋め込まれる
- 行の順序どおりに INSERT される
- 値の無い nullable / default ありのカラムは DB の既定値になり、それ以外は行とカラムを示すエラーになる
- 上記のテストを追加し、既存のテストが通る
