# データモデル定義

- データモデルは、DBGearプロジェクトの初期データを管理するための設定ファイルです。
- テーブル名をファイル名としたYAML形式のファイルで定義され、`DataModel`クラスで表現されます。
- データモデルは、スキーマ名、テーブル名、レイアウト種別、フィールド設定、同期モードなどを含みます。

## フォルダ構成

- *.yamlおよび*.datファイルがマッピングディレクトリに配置されます
  - *.yamlファイルは`{schema_name}@{table_name}.yaml`の形式で命名されます。
  - *.datファイルは`{schema_name}@{table_name}.dat`または`{schema_name}@{table_name}#{segment}.dat`の形式で命名されます。
- また、データソースはYAML以外にCSV、XLSX、Pythonスクリプトなどもサポートします。そのためファイルが存在しない可能性もあります。

```
project-root/
├── project.yaml          # プロジェクト設定ファイル
├── schema.yaml           # スキーマ定義ファイル
├── development/          # 環境ディレクトリ
│   ├── environ.yaml      # 環境設定ファイル
│   ├── schema.yaml       # 環境固有スキーマ（オプション）
│   ├── tenant.yaml       # テナント設定
│   ├── mapping1/         # マッピングディレクトリ
|   |  ├── _mapping.yaml  # マッピング設定
|   |  ├── *.yaml         # データモデル定義ファイル
|   |  ├── *.dat          # データファイル
│   ├── mapping2/         # マッピングディレクトリ
|   |  ├── _mapping.yaml  # マッピング設定
|....
```

## 初期データの投入

### SQL 関数の判定

初期データの値は、原則としてバインド変数で渡します。値の **全体** が次の正規表現に一致する文字列（英字または `_` で始まる関数名 + 括弧）だけは、SQL 関数として INSERT 文に埋め込みます。

```
^[A-Za-z_][A-Za-z0-9_]*\(.*\)$
```

| 値 | 扱い |
|----|------|
| `NOW()` | SQL 関数として埋め込む |
| `CONCAT('a', 'b')` | SQL 関数として埋め込む |
| `abc(def)` | SQL 関数として埋め込む（関数の形をしているため） |
| `株式会社(仮)` | 文字列としてバインドする（関数名が英字でない） |
| `NOW(` | 文字列としてバインドする（括弧で終わらない） |
| `NOW() `（後ろに空白や改行） | 文字列としてバインドする |
| `see NOW()` | 文字列としてバインドする（全体が一致しない） |

- 値は加工せずに判定します。前後の空白は取り除きません。途中に改行がある文字列も一致しません。
- 判定は行ごと・カラムごとに行います。ある行の値は、ほかの行の扱いに影響しません。
- 判定するのは形だけです。括弧の対応や、引数の内容が安全かどうかは検証しません。一致した値はそのまま SQL になるため、初期データには信頼できる値だけを書いてください。

### 値の欠落と null

行にカラムの値（キー）が無い場合と、値に `null` を書いた場合は扱いが異なります。

- **値が無い**: カラムが `nullable` か、`default_value` がある、または `auto_increment` なら、その行の INSERT からカラムを外し、データベースの既定値に任せます。どれにも当たらなければ、何行目（データソース内の 1 始まり）のどのカラムかを示すエラーになります。このエラーは、そのデータソースの行を 1 件も投入しないうちに検出します。
- **`null` を書いた**: `NULL` をバインドします。`default_value` には置き換えません。

`default_value` は SQL の式です。空文字列を既定値にする場合は `''`（引用符 2 文字）を指定します。

生成列（`expression` を指定したカラム）は INSERT に含めません。

### 投入の順序

行は書かれた順に投入します。INSERT に含めるカラムと埋め込む SQL 関数が同じ行が続く区間ごとに、INSERT 文を 1 つ作って実行します。

## クラス構成図

```mermaid
classDiagram

    class DataSource {
        +data : list[dict[str, Any]]
    }

    class YamlDataSource {
        +folder : str
        +environ : str
        +name : str
        +schema_name : str
        +table_name : str
        +segment : str | None

        +\_\_init__(folder: str, environ: str, name: str, schema_name: str, table_name: str, segment: str | None = None)

        +@ filename() : str

        +exists() bool
        +load()
        +save()
        +remove()
    }

    YamlDataSource --|> DataSource

    class XlsxDataSource {
    }

    XlsxDataSource --|> DataSource

    class PythonDataSource {
    }

    PythonDataSource --|> DataSource

    class SettingInfo {
        <<BaseSchema>>
        +setting_type : str
        +width : int | None = None
        +environ : str | None = None
        +schema_name : str | None = None
        +table_name : str | None = None
    }

    class DataParams {
        <<BaseSchema>>
        +layout : str
        +settings : dict[str, SettingInfo]
        +value : str | None = None
        +caption : str | None = None
        +segment : str | None = None
        +x_axis : str | None = None
        +y_axis : str | None = None
        +cells : list[str] | None = None
    }

    DataParams -- SettingInfo : settings

    class DataModel {
        <<BaseSchema>>
        +folder : str % exclude
        +environ : str % exclude
        +map_name : str % exclude
        +schema_name : str % exclude
        +table_name : str % exclude
        +description : str
        +sync_mode : str
        +data_type: str
        +data_path: str | None = None
        +data_args: dict[str, str] | None = None
        +data_params: DataParams | None = None

        +load(folder: str, environ: str, map_name: str, schema_name: str, table_name: str) DataModel$
        +save()
        +delete()
        +@ filename() str
        +@ datasources() Generic~DataSource~
    }

    DataModel -- DataSource : datasources
    DataModel -- DataParams : data_params
```

## DataModelフィールド詳細

### 必須フィールド

#### description
- **型**: 文字列
- **説明**: データモデルの説明文

#### sync_mode（必須）
- **型**: 文字列
- **必須**: はい（デフォルト値なし）
- **取りうる値**:
  - `drop_create`: テーブル再作成時に初期データのみ投入、バックアップ復元なし
  - `manual`: `--all`指定時はスキップ、個別指定時は復元実行（INSERT IGNORE）
  - `update_diff`: `--all`指定時も復元実行、新規レコードのみ追加（INSERT IGNORE）
  - `replace`: `--all`指定時も復元実行、バックアップで既存レコードを上書き（REPLACE INTO）

**動作詳細**:

| sync_mode | --all時 | 初期データ投入 | バックアップ復元 | 復元方式 | patch適用 |
|-----------|---------|--------------|---------------|---------|----------|
| `drop_create` | 初期データのみ | ✓ | ✗ | - | ✗ |
| `manual` | **スキップ** | ✓ | ✓（--patchがない場合） | INSERT IGNORE（新規のみ） | ✓（--patch指定時） |
| `update_diff` | 復元実行 | ✓ | ✓（--patchがない場合） | INSERT IGNORE（新規のみ） | ✓（--patch指定時） |
| `replace` | 復元実行 | ✓ | ✓（--patchがない場合） | REPLACE INTO（更新+新規） | ✓（--patch指定時） |

**復元方式の違い**:
- **INSERT IGNORE**: 既存レコードはスキップ、新規レコードのみ追加。初期データが優先される。
- **REPLACE INTO**: 既存レコードは削除して再挿入、新規レコードも追加。バックアップデータが優先される。

**manualの用途**:
- データ依存関係やトリガーの問題を回避したい場合
- `--all`での一括処理から除外し、手動で個別制御したい場合

**注意**: v0.35.0以降、datamodel自体が定義されていない場合でも、`--patch`または`--restore-backup`オプションを使用することでデータ復元が可能です。

```bash
# datamodelなしでpatch適用（v0.35.0以降）
dbgear apply localhost development --target users --patch users.patch.yaml

# datamodelなしでバックアップ復元（v0.35.0以降）
dbgear apply localhost development --target users --restore-backup
```

#### data_type
- **型**: 文字列
- **説明**: データソースの種類
- **取りうる値**: `yaml`, `csv`, `xlsx`, `python` など

### オプションフィールド

#### data_path
- **型**: 文字列 | None
- **説明**: データファイルのカスタムパス

#### data_args
- **型**: ディクショナリ | None
- **説明**: データソース固有の引数

#### data_params
- **型**: DataParams | None
- **説明**: データレイアウトやセグメント情報

#### dependencies
- **型**: リスト[文字列]
- **説明**: データ投入順序の依存関係（`schema@table`形式）
- **例**: `["main@users", "main@categories"]`
