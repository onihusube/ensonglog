# 調査 JSON の検証と Google スプレッドシートの更新

既存の [v1 スキーマ](../schema/album.schema.json) と [出力仕様](../output.md) を使う。特定のモデルや GitHub の認証には依存せず、Python 3.10 以上と jsonschema 4 系があればクラウドの実行環境でも動かせる。保存後のページ生成と PR 作成については [GitHub Actions の設定と運用](../automation.md) を参照する。

## 最初の確認

以下のコマンドはリポジトリのルートから実行する（実行例は Bash 用）。作業ファイルは一時ディレクトリに置く。

~~~bash
cd agent_work/album
python3 -m pip install -r tools/requirements.txt
python3 -m unittest discover -s tests
python3 tools/validate.py --strict examples/*.json
python3 tools/sheets.py pack examples/variants.json |
  python3 tools/sheets.py unpack - DEMO-3 |
  python3 tools/validate.py --ready --strict -
~~~

以降は `agent_work/album` ディレクトリから実行する。上のテスト・検証・変換には Google への接続は不要である。最後のコマンドでは10曲分の往復変換を確認する。練習用の DEMO- で始まる商品 ID はオンライン送信を禁止している。

## AI に渡す指示の例

~~~text
agent_work/album/README.md に従って指定の Issue を調べ、全商品の調査 JSON を商品別に作成する。
分割調査では未変更部分も含む全体へ統合する。出典 ID は商品内で一意にする。
各 JSON を tools/validate.py で検査し、エラーを直す。Ready 候補は --ready --strict も通す。
保存指定があれば tools/sheets.py plan で差分を確認する。人の変更を上書きしない。
書き込みの範囲は依頼に従う。保存後は読み戻して確認できた商品 ID、曲数、出典数、残件を報告する。
ツールを使えない場合は、JSON と未実施の工程を返す。認証情報を求めたり出力したりしない。
~~~

## 検査の意味

- `validate.py FILE...` は成功で終了コード 0、検査失敗で 1 を返す。`--json` を付けるとファイル単位の診断配列を返す。入力に `-` を指定すると標準入力から読み込む。配列のパスは0始まりである。
- まずスキーマで構造・型・列挙値・状態条件を確認する。構造が正しければ、項目と basis / gaps の一対一対応、値と null の整合、出典 ID の一意性と参照先、日付、曲長、曲の重複・順序・曲数を検査する。
- 途中調査での欠番や公称曲数との差は警告とし、Ready ではエラーとする。総数と内訳の矛盾や重複行は常にエラーとする。未調査の曲を架空の値で埋めない。
- 版欄の「提供曲」などは警告とする。原文を照合して意味を判断する。`--strict` は警告も失敗扱いとし、`--ready` は Ready 以外を拒否する。Ready の保存計画は常に厳格に検査する。原資料の正しさ、独立した出典か、再検索の十分性は [Verify](../verification.md) で別に判断する。
- 途中で止める場合も `next` に再開先を書き、検査に通る Working または NeedsReview の商品全体を出力する。検査に通らなければシートを変更しない。

## 変換するデータ

`pack` が出力する JSON は表名をキー、ヘッダーを含む二次元配列を値とする。配列とオブジェクトは各セル内で JSON 文字列にする。空セルは二次元配列内の null、配列の空値は文字列の `[]` で表す。`unpack` は商品 ID を指定して逆変換する。既存の4表の列は [tables.py](tables.py) の HEADERS に定義されている。

| シート | 範囲 | 照合キー | 更新方法 |
|---|---|---|---|
| Albums | A:R | album_id | 商品と検証結果 |
| Tracks | A:T | album_id, disc, position | 変更曲の該当セルだけ |
| Evidence | A:F | album_id, id | 商品内の出典。ID を別 URL に付け替えない |
| Jobs | A:I | job_id | 既定で変更なし。指定時のみ読み戻し後に status を更新 |

Jobs は商品 JSON の外にある実行管理情報なので pack / unpack の対象に含めない。新規ジョブの登録・実行中への変更・実行回数の加算は呼び出し元が行う。ジョブを使わずに3表へ保存してもよい。

## 既存シートを読む

以下の2通りから選ぶ。実運用ではスナップショットを調査開始時に取得し、他の利用者が書き換えた値と区別できるようにする。スナップショット、作業 JSON、計画は公開リポジトリに追加しない。

**認証済みの実行環境で Sheets API を使う場合**

実行環境のシークレット管理から Google の短期 OAuth アクセストークンを環境変数 `GOOGLE_SHEETS_ACCESS_TOKEN` に設定する。読み取りには spreadsheets.readonly、書き込みには spreadsheets 相当のスコープと対象シートへの権限が必要である。トークンの発行・更新は実行環境側で行う。シート ID は URL の /d/ と /edit の間の部分を使う。認証情報をソース、チャット、引数、ログに残さない。

~~~bash
work=$(mktemp -d)
sheet_id='対象のスプレッドシートID'
python3 tools/sheets.py snapshot "$sheet_id" > "$work/before.json"
python3 tools/sheets.py pull "$work/before.json" A009 > "$work/album.json"
~~~

新規商品の場合は pull を省き、調査 JSON を `$work/album.json` に保存する。既存データに根拠の漏れがある場合は `pull --draft` で修復用データを取得できる。ヘッダー異常・重複キー・セルの型違い・壊れた JSON があると復元前に停止する。その場合は元資料と突き合わせて対象を特定する。

**AI のシート連携を使う場合**

連携側で4表をそれぞれ A1 から上表の列幅で全データ行まで読み込み、[spreadsheets.get](https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets/get) の GridData 形式で before.json に保存する。各表を1ブロックにまとめ、行の空きを詰めない。必要なデータは spreadsheetId、各シートの properties（sheetId、title、gridProperties.rowCount）、data の startRow、startColumn、rowData.values の userEnteredValue と effectiveValue である。表示文字列だけの取得は不可とする。以降は pull / plan / verify が使える。連携で全体を取得できなければ書き込みは保留する。

## 差分を確認する

~~~bash
python3 tools/validate.py "$work/album.json"
python3 tools/sheets.py plan "$work/before.json" "$work/album.json" > "$work/plan.json"
~~~

plan は外部と通信しない。出力の cells は変更番地、overwrites は既存セルの変更前後、clears は空欄になる番地、requests は本体3表の [batchUpdate](https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets/batchUpdate) 用のリクエスト配列である。apply_token は対象シートと差分を照合するためのハッシュであり、認証には使えない。

- 列名を基準に対応付ける。管理範囲内の列の並べ替えには対応するが、未知列・不足・重複は拒否する。行は最終使用行の次に追加する。容量不足なら書式付きの行を追加して再取得する。
- 既存の曲や出典が更新後の JSON に含まれない場合は停止する。行の削除は行わない。セルの空欄化が意図した修正か確認できた場合のみ、plan と push の両方に `--allow-clear` を付ける。権限や承認による制限を優先する。
- 出典の並び順や JSON セルの空白・オブジェクトのキー順だけの差は無視する。数式を持つ管理範囲は保護のため拒否する。文字列は stringValue で保存し、先頭が = でも式を作らない。
- 既存の実行中ジョブも完了させるときは、plan と push の両方に `--job-id JOB_ID` を付ける。商品 ID が一致する Running の行だけを Done にし、既に Done なら維持する。memo と attempts は変えない。

## 保存と読み戻し

**書き込みを依頼されている場合のみ**、確認した計画を使う。API で直接保存する場合は次のコマンドを実行する。

~~~bash
python3 tools/sheets.py push "$sheet_id" "$work/album.json" --apply '確認したapply_token'
~~~

push は書き込みの直前にシートを再取得し、差分を再計算する。対象の4表・送信先・計画のいずれかが変わっていれば停止する。計画ファイル内のリクエストを直接実行しない。保存後に再度取得して、元の JSON と一致するかを確認する。Jobs の完了を指定した場合は、その後に status を別送して再確認する。読み取りから書き込みまでの間に競合する余地があるため、定期実行では書き込みを直列化する。通信エラー時は自動再送せず、最新の状態を確認する。

AI のシート連携を使う場合は、実行直前に同一範囲を再取得し、同じオプションで作り直した計画の apply_token が一致することを確認する。一致したら、同じシートに対して再計算済みの requests を一括で送信する（空配列の場合は送信を省く）。練習用データは送信しない。保存後の全表を after.json に取得し、以下の比較が成功した場合のみ連携側で対象ジョブの完了を記録する。連携側で同等の処理ができない場合は、JSON と未保存の状態を引き渡す。

~~~bash
python3 tools/sheets.py verify "$work/after.json" "$work/album.json"
~~~

完了判定は商品ごとに行う。ジョブが Done でも商品が Working や NeedsReview の間はページ生成に進まない。
