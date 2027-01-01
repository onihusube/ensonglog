# 調査結果の受け渡し

商品ごとに UTF-8 の JSON オブジェクトを1件返す（ファイル名の例: `A009.json`）。正確な型と列挙値は [JSON Schema](schema/album.schema.json) を参照する。完成例は [1曲入りの音源](examples/complete.json)、再開例は [複数枚組の調査途中](examples/partial.json) にある。

## 商品全体のデータ

| キー | 内容 |
|---|---|
| `schema_version` | `1` 固定 |
| `album_id` / `issue` | 安定した商品 ID と Issue 番号。例えば `A010-1` と `A010-2`。Issue がない場合は番号を null にする |
| `phase` / `state` | 今回の工程と終了時点の判定。[判定条件](verification.md) に従う |
| `album` | 商品の各項目、根拠、未確定項目 |
| `tracks` | ディスク、掲載順に並べたトラックの配列 |
| `sources` | この商品内で参照する資料の一覧。同じ URL でも確認箇所が違えば別 ID にできる |
| `review` | 再確認した範囲、修正点、検証結果、任意のリンク候補を短く記録する文字列の配列 |
| `next` | 再開先を記した文字列の配列。共有シートで作業するときは先頭要素に [担当記録](selection.md) を1文字列で入れる。完了時（`Ready`）は担当記録も含めて空配列 `[]` にする |

`album` の調査項目は `title`、`brand`、`media`、`catalog`、`dates`、`track_counts` である。`layout` は表示形式として `album` または `soundtrack` を選び、判定前は null とする。`track_counts` は公称曲数を示し、`total` に総数、`by_disc` に DISC 1 から順に各盤の曲数を入れる。総数だけ判明していれば `by_disc` を空配列とし、内訳だけ判明していれば `total` を null とする。公称数自体がなければ `track_counts` は null とする。

`published_year` は[用途に応じて選んだ年](notation.md#曲ごとに保存する年)を保存する欄である。シートにもこの値を転記し、ページ生成時に年を選び直さない。

`tracks` の各行は `disc` と `position` で一意に識別する。`raw_title` には資料から転記した文字列を入れる。調査項目は `number`、`title`、`version`、`vocals`、`work`、`category`、`lyricists`、`composers`、`arrangers`、`published_year`、`work_year`、`version_year`、`duration` である。`duration` はアルバム系では任意であり省略できるが、それ以外の調査項目は値がなくてもキーを置く。

`album` と各曲の `notes` には追加情報を、`album.links` には購入・試聴・公式案内などの配列を入れる（空なら `[]`）。各要素に出典 ID を付ける。商品・曲の構造上の判断は `review` に補足できる。

### 書式の補足

- 文字列は前後の不要な空白を取り除く。`number` は文字列、`disc`・`position`・年は整数とする。`media`、`catalog`、`vocals`、`lyricists`、`composers`、`arrangers` は1件だけでも文字列の配列にする。
- `dates` は `{"event":"先行頒布","date":"2025-10-26"}` のような配列とする。日が不明なら YYYY-MM、月も不明なら YYYY までの形式にし、実在する日付か確認する。
- `notes` は `{"text":"Guitar：担当者名","refs":["S1"]}`、`links` は `{"label":"試聴","url":"https://example.org/preview","refs":["S2"]}` のように書く。例示用の名前・URL は本番に含めない。
- `kind` は `web`、`issue`、`image`、`video`、`pdf`、`repo`、`input`、`audio` のいずれかを選ぶ。提供ファイルのパスは依頼時の資料ルートを基準とする（練習例では `agent_work/album/` が資料ルート）。
- `NotFound`・`Conflicting`・`Inaccessible` の最小要素数はスキーマで確認する。判断の妥当性、全項目の網羅、引用箇所は検証工程で別途確かめる。

## 出典と未確定項目

商品の情報・曲の情報・注記・商品リンクに採用した `refs` の参照先は、[新規 PR 本文の採用根拠](automation.md#pr-本文の採用根拠) に掲載される。公開できる恒久 URL かリポジトリ相対パスを `ref` に記録し、確認位置や説明は `locator` と `finding` に分ける。共有シートの URL、認証情報、期限付き URL は書かない。

`sources` の各要素には一意の `id`、`kind`、`ref`、`locator`、`finding` を書く。`ref` は公開 URL、提供されたファイル名、またはリポジトリ相対パスとする。`locator` は担当曲・見出し・ページ・画像の位置・動画の時刻などを示す。`finding` にはそこで確認した事実を短く要約する。資料を開けなかったときは理由を `gaps` に書き、確認済みの資料には加えない。

**調査項目は商品・各曲ごとに次のどちらかへ必ず一度だけ割り当てる。**

- 値がある場合は `basis` に記録し、状態は `Confirmed` とみなす。`fields` に項目名、`refs` に根拠の ID を書く。同じ根拠で裏付けられる項目はまとめてよい。必要なら `note` に採用理由を記し、配列の要素ごとに根拠が異なる場合は `note` で対応を示す。
- 値がない場合は値を `null` とし、理由を `gaps` に記録する。`fields`、`status`、`reason` を書き、調査経路は `attempts` に記録する。実際に開いた資料の `refs` も記載できる。空文字、「不明」、推測値で穴埋めしない。

| `status` | いつ使うか |
|---|---|
| `Unsearched` | 未着手・途中。残っている調査を書く |
| `NotApplicable` | その項目が成立しない。理由を書く。例は明示された無歌唱版のボーカル |
| `NotFound` | 複数経路の調査と再検索を尽くした。`attempts` には各経路の検索語・確認先・結果を残す |
| `Conflicting` | 候補を決められない。`refs` に対立する根拠を、`reason` に具体的な候補を書く |
| `Inaccessible` | 判断に必要な資料や機能を利用できない。失敗した URL 等、代替調査、再試行方法を残す |

`attempts` は調査の事実を短く記録する。思考過程の記録は不要。`number` や `version` が資料上で設定されていない場合は、その資料で確認した範囲を示して `NotApplicable` としてよい。資料を読めていない場合は使わない。

## 値と根拠は一緒に更新する

例えば調査の結果 `published_year` が確定したら、年を整数で入れ、出典を `sources` に追加して `basis` から参照する。元の `gaps` からは確定した項目だけを取り除き、空になった `gaps` の要素は残さない。同じ `gaps` 要素に含まれていた他の未確定項目や、別の確定項目の根拠は維持する。

調査前と調査後の該当部分を抜粋して示す。出典 S1 と S2 は既に登録されているものとする。

~~~json
{
  "published_year": null,
  "work_year": null,
  "basis": [{"fields":["title"],"refs":["S1"]}],
  "gaps": [{"fields":["published_year","work_year"],"status":"Unsearched","reason":"周年記念曲の発表と製品情報を調べる"}]
}
~~~

~~~json
{
  "published_year": 2015,
  "work_year": null,
  "basis": [
    {"fields":["title"],"refs":["S1"]},
    {"fields":["published_year"],"refs":["S2"],"note":"ゲーム発売後の周年記念曲を2015年に初披露"}
  ],
  "gaps": [{"fields":["work_year"],"status":"Unsearched","reason":"該当版の製品情報を調べる"}]
}
~~~

## 分割実行とスプレッドシート

全体を返せるときは常に商品全体の JSON を返す。曲の範囲だけの更新を依頼された場合は、同じ形式の `tracks` の対象行、参照する `sources`、`album_id`、`review`、`next` だけを **更新分** と明示して返してよい。更新分は単独では商品全体のスキーマを満たさない。範囲外の曲を消さずに統合し、再検証してから完了とする。

| シートを使う場合の例 | 識別子 | 保存する情報 |
|---|---|---|
| Albums | album_id | issue、album、phase、state、review、next |
| Tracks | album_id + disc + position | 曲の全項目、basis、gaps、notes |
| Evidence | album_id + id | sources の各要素 |
| Jobs | 依頼側のジョブ ID | 商品 ID、工程、対象範囲、進捗、再開先 |

シートの使用は任意である。既存の4表に保存するときは [変換ツール](tools/README.md) で検査済みの全体データを変換する。必須列が不足している場合は更新を保留し、JSON を引き渡す。行の対応を特定できなければ変更せず更新分を返す。同じ資料の同じ箇所には既存の ID を維持し、別の資料に既存の ID を使い回さない。新しい資料は例えば `D2T05-S01` のように作業範囲ごとに区別する。人の修正や他の実行との競合を検出したら上書きしない。

ジョブの完了と商品の調査完了は別に扱う。保存先がある場合は書き込み後に読み直し、ID、行数、欠落、文字化けを確認してからそのジョブを完了とする。

### シートと JSON の型

| 対象 | シート上の表現 |
|---|---|
| issue、schema_version、disc、position、3種類の年、Jobs.attempts | 数値セルの整数 |
| number、duration、ID、曲名など | 文字列セル。例は `01`、`3:45`。先頭のゼロも保存 |
| 配列、オブジェクト | JSON 文字列。例は `["CD"]`。空配列も `[]` と記録 |
| null | 空セル。文字列の `null` は入力しない |
| アルバムで省略した duration | 空セルで、basis と gaps のどちらにも含めない。明示した null は gaps に含める |

`Jobs.status` は Pending / Running / Waiting / Done / Failed、`Albums.state` は Working / NeedsReview / Ready のいずれかとする。工程は両方とも Extract / Research / Verify を使う。ジョブの実行回数に曲数を入れない。`Jobs.memo` は依頼者が編集する。
