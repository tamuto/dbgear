# プロジェクト定義

- DBGearにおけるデータを管理する単位をプロジェクトと定義します。
- プロジェクトは`project.yaml`ファイルで定義され、`Project`クラスで表現されます。
- プロジェクトクラスはフォルダパス、プロジェクト名、説明、およびオプションを含みます。
- プロジェクトは、スキーマおよび環境の管理を行います。

## フォルダ構成

`project.yaml`はプロジェクトのルートディレクトリに配置します。

```
project-root/
├── project.yaml          # プロジェクト設定ファイル（本ファイル）
├── schema.yaml           # スキーマ定義ファイル
├── development/          # 開発環境ディレクトリ
├── test/                 # テスト環境ディレクトリ
└── production/           # 本番環境ディレクトリ
```

## クラス構成図

```mermaid
classDiagram
    direction LR

    class Project {
        <<BaseSchema>>
        +folder : str % exclude
        +project_name : str
        +description : str
        +options : Options
        +schema_file : str | None = None % alias=schema

        +@ schema_path() str

        +load(folder: str) Project$
        +save()

        +@ schemas() SchemaManager
        +@ envs() EnvironManager
    }

    Project -- EnvironManager : envs
    Project -- SchemaManager : schemas
    Project -- Options : options

    class Options {
        <<BaseSchema>>
        +create_foreign_key_constraints : bool = True
    }
```

## プロジェクトサンプル

```yaml
project_name: MyProject
description: Database initial data management
options:
    create_foreign_key_constraints: true
```

## スキーマのファイルの場所（`schema`）

`schema` は任意の項目で、スキーマ定義ファイルの場所を指定します。
別のリポジトリにあるスキーマをそのまま使い、環境とデータだけを手元のプロジェクトに置く場合などに使います。

```yaml
project_name: MyTestProject
description: Test data for another repository's schema
schema: ../../allesc/database/schema.yaml
```

- 書かないときは、今までどおり `<プロジェクトのフォルダ>/schema.yaml` を読みます。
- 相対パスは **プロジェクトのフォルダ（`project.yaml` のあるフォルダ）から** 解決します。実行する場所（カレントディレクトリ）には左右されません。
- 絶対パスも書けます（例: `schema: /srv/shared/database/schema.yaml`）。
- 指定したファイルが無いときは、そのパスを示すエラーになります（プロジェクト直下に `schema.yaml` があっても、そちらは読みません）。
- `apply` と dbgear-doc の `doc`・`svg`・`drawio` は、どれもこの場所のスキーマを使います。ER 図の設定（`diagram.yaml`）は、スキーマの場所ではなくプロジェクトのフォルダから読みます。
- 環境ごとのスキーマ（`<環境>/schema.yaml`）の扱いは変わりません。プロジェクトのフォルダの下の環境ディレクトリから読みます。
- `Project.save()` は `schema` を書いたとおりの文字列で保存します（解決後のパスには書き換えません）。
- 指定は `project.yaml` だけで行い、CLI のオプションはありません。

