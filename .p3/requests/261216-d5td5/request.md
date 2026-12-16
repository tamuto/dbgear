---
id: 261216-d5td5
title: 開発ツールを poetry から uv に移行する
status: done
milestone: 261216-dve9y
tags:
  - tooling
areas:
  - pyproject.toml
  - packages/dbgear
  - packages/dbgear-doc
  - etc/usecases
workstreams:
  dbgear:
    branch: req/261216-d5td5-poetry-uv
workStartedAt: 2026-12-16T03:06:18.403Z
rev: 6
createdAt: 2026-12-16T03:06:06.617Z
updatedAt: 2026-12-16T03:12:20.583Z
updatedBy: human:web
---

## 背景

- 開発ツールは poetry（各パッケージの `pyproject.toml` と `poetry.lock`、taskipy のタスクは `poetry run ...`）
- この開発環境の Python は 3.15 しか無く、poetry の venv が 3.15 で作られる。lock で固定した pydantic-core 2.33.2・cffi 1.17.1 が 3.15 でビルドできず、`poetry install` が失敗して既存テストも実行できない（要望 261216-dnww2・261216-85yq1 の作業で確認）
- uv は `.python-version` で決めた Python を自動で取得して venv を作るので、入っている Python の版に左右されなくなる

## 決めたこと（ユーザーと決めた選択）

- 開発ツールを poetry から uv に変える。poetry は使わない（`poetry.lock` は消す）
- リポジトリ直下に uv の **ワークスペース** を作り、`packages/dbgear`・`packages/dbgear-doc`・`etc/usecases` をメンバーにして、**1 つの `uv.lock`** にまとめる。パッケージ間の参照（dbgear-doc → dbgear、usecases → dbgear）はワークスペースの参照（`[tool.uv.sources] dbgear = { workspace = true }`）にする
  - 理由: 直下で一度 `uv sync` すれば全部入り、lock も 1 つで済む
- 開発の Python は **3.12**（直下の `.python-version`）。理由: `requires-python` の下限と同じで、3.12 で全テストが通ることを確かめている
- ビルドの仕組み（build-backend）は **hatchling** にする。理由: 今の配置のまま使え、poetry への依存が無くなる
- **taskipy はやめる**。テスト・リントは `uv run python -m unittest discover tests/ -v`・`uv run flake8 ...` を README に直接書く。理由: 依存を減らす
- `packages/dbgear/pyproject.toml` は `[tool.poetry]` の書き方から `[project]`（PEP 621）に書き直す（依存・extras `xlsx`・`[project.scripts]` の `dbgear`）。`[tool.poetry]` の項目はすべての pyproject から無くす
- 開発用の依存は `[dependency-groups] dev` にする
- パッケージの名前・版・実行時の依存・CLI のエントリポイント・プラグインのエントリポイント（`dbgear.commands`）は変えない
- 公開の作業（PyPI への公開）は含めない。公開の手順を書いている文書があれば `uv build` / `uv publish` に直す

## 直す場所

- 直下: `pyproject.toml`（ワークスペースの定義）・`.python-version`・`uv.lock` を追加。`.gitignore` の `!poetry.lock` を直す
- `packages/dbgear/pyproject.toml`・`packages/dbgear-doc/pyproject.toml`・`etc/usecases/pyproject.toml`
- `packages/dbgear/poetry.lock`・`packages/dbgear-doc/poetry.lock`・`etc/usecases/poetry.lock` を消す
- 文書: 直下の `README.md`（開発の節）・`packages/dbgear/README.md`（開発の節）・`packages/dbgear-doc/README.md`（Poetry の記載）

## 完了条件

- Python 3.15 しか入っていない環境で、直下の `uv sync` が成功し、Python 3.12 の venv に全メンバーと開発用の依存が入る
- `uv run` で、packages/dbgear と packages/dbgear-doc のテストが全部通る
- `uv run dbgear` で CLI が動き、dbgear-doc のサブコマンド（doc・svg・drawio）が出る
- `uv build` で dbgear と dbgear-doc の wheel・sdist が作れ、中身（パッケージのファイル・エントリポイント・依存）が移行前と同じ
- リポジトリに poetry の設定・lock・`poetry run` の記載が残っていない（`.p3` の記録は除く）
