---
id: 261216-85yq1
title: project.yaml でスキーマのファイルの場所を指定できるようにする
status: resolved
milestone: 261216-dve9y
tags:
  - schema
areas:
  - packages/dbgear
  - packages/dbgear-doc
  - packages/dbgear/dbgear/models/project.py
  - packages/dbgear-doc/dbgear_doc/command.py
  - packages/dbgear-doc/pyproject.toml
  - packages/dbgear/tests
  - packages/dbgear-doc/tests
  - packages/dbgear/README.md
  - docs/spec_project.md
  - docs/spec_schema.md
workstreams:
  dbgear:
    branch: req/261216-85yq1-project-yaml
lastPreflight: PF-20261216-013243-d956
workStartedAt: 2026-12-16T01:39:54.550Z
rev: 7
createdAt: 2026-12-16T01:32:19.409Z
updatedAt: 2026-12-16T01:42:46.308Z
updatedBy: ai:claude
---

## 背景

- 別のリポジトリ（allesctest。画面の回帰テスト）から、allesc のデータベース（`allesc/database`）と同じスキーマで、テスト用のデータを投入したい。テスト用の環境とデータは allesctest 側に置き、スキーマ（`schema.yaml`）は allesc のものをそのまま使う（写しを持つと、スキーマの変更に追随できなくなるため）
- 今の DBGear は、スキーマを `--project` のフォルダの `schema.yaml` から固定で読む
  - `packages/dbgear/dbgear/models/project.py`: `Project.schemas` が `f'{self.folder}/schema.yaml'` を読む
  - `packages/dbgear-doc/dbgear_doc/command.py`: `Path(project.folder) / 'schema.yaml'` を読む
- 環境（`*/environ.yaml`）は `--project` のフォルダの下を探すので、環境とデータを別のリポジトリに置くこと自体は、そのリポジトリにプロジェクトのフォルダを作ればできる。足りないのはスキーマの場所だけ
- 回避策（シンボリックリンク・写し）は使わず、DBGear に手を入れて単純に対応する（利用者の判断）

## 決めたこと

- `project.yaml` に任意の項目 `schema` を足し、スキーマのファイルの場所を指定できるようにする
  - 例: `schema: ../../allesc/database/schema.yaml`
  - 相対パスは **プロジェクトのフォルダ（project.yaml のあるフォルダ）から** 解決する。理由: 実行する場所（カレントディレクトリ）によって結果が変わらないようにするため
  - 絶対パスも書ける
  - 書かないときは、今と同じ `<プロジェクトのフォルダ>/schema.yaml`（既存のプロジェクトはそのまま動く）
- 指定する場所は **project.yaml だけ** にする。CLI のオプションは足さない。理由: どのスキーマを使うかはプロジェクトの定義で、実行のたびに変わるものではないため
- スキーマのファイルの場所は Project の 1 か所で解決し、dbgear（apply）と dbgear-doc（doc・svg・drawio）の両方がそれを使う
- 環境ごとのスキーマ（`<環境>/schema.yaml`）の扱いは変えない
- `Project.save()` で `schema` の値が消えたり、解決後の絶対パスに書き換わったりしないようにする
- 指定したファイルが無いときは、そのパスを示すエラーにする（dbgear-doc は今の `schema.yaml not found` と同じ扱い）

## 直す場所

- `packages/dbgear/dbgear/models/project.py`: `schema` 項目と、スキーマのファイルの場所の解決
- `packages/dbgear-doc/dbgear_doc/command.py`: 固定の `schema.yaml` をやめ、Project が解決した場所を使う
- ドキュメント（`packages/dbgear/README.md`・`docs` の project.yaml の説明）に `schema` を追記する

## 完了条件

- `schema` を書かないプロジェクトで、apply・doc が今までどおり動く
- `schema` に相対パスを書いたとき、カレントディレクトリに関係なく、プロジェクトのフォルダから解決したスキーマで apply・doc が動く
- 絶対パスでも動く
- 指定したファイルが無いとき、パスを示すエラーになる
- `Project.save()` の後も `schema` の値が書いたとおりに残る
- 上記を確かめるテストを追加し、既存のテストが通る
