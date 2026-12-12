# 音源個別ページの PR 自動作成

[Album page PRs](../../.github/workflows/album-pr.yml) は毎日 06:17 頃（日本時間）に、既定ブランチのコードで実行される。対象は `album-pr` ラベルの付いた open Issue。調査担当はこれまでどおり [調査手順](README.md) に沿ってシートに保存する。Actions はシートを読み取り、1 Issue ごとに独立した通常の PR を作成する。人がレビューしてマージすると `Closes #番号` により対象 Issue が閉じる。既存の master への push でサイトが更新される。

## 初回設定

1. リポジトリの既定ブランチに一式を配置する。既存の `agent_work/album/` のスキーマ・ツールも必要。GitHub の Issues → Labels で `album-pr` を作る。別のラベルを使う場合はリポジトリの Actions Variables に `ALBUM_PR_LABEL` として1つ指定する。
2. Google Cloud で [Sheets API を有効化](https://console.cloud.google.com/apis/library/sheets.googleapis.com) し、専用の[サービスアカウント](https://cloud.google.com/iam/docs/service-accounts-create)を作成する。プロジェクトの編集ロールは付けない。対象スプレッドシートをそのメールアドレスに **閲覧者** として共有する。シートの一般公開は不要。
3. サービスアカウントの[キーを JSON 形式で作成](https://cloud.google.com/iam/docs/keys-create-delete)する。GitHub の Settings → Secrets and variables → Actions → New repository secret で下表の2件を登録する。秘密鍵を含む JSON をコミット、Issue、チャット、実行ログへ貼り付けない。キーの作成が禁止されている環境では、この認証方式は使えない。
4. GitHub の [Settings → Actions → General → Workflow permissions](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository#preventing-github-actions-from-creating-or-approving-pull-requests) で **Allow GitHub Actions to create and approve pull requests** をオンにして保存する。ワークフローは実行時の `GITHUB_TOKEN` を使う。個人の PAT は不要で、自動承認・自動マージはしない。

| Repository secret | 設定値 |
|---|---|
| `ALBUM_SHEET_ID` | スプレッドシート URL の `/d/` と `/edit` の間の ID |
| `ALBUM_GOOGLE_CREDENTIALS` | 上記のサービスアカウントの JSON 全文。ファイル名や Base64 文字列は不可 |

## 最初の1件を試す

1. 対象 Issue に対応する全商品の行を `Albums` に用意し、`issue` に Issue 番号を数値で保存する。複数商品があるときは未完の商品も先に登録する。未登録の商品は自動検出できない。旧データは [年の選択規則](notation.md#曲ごとに保存する年) を再確認する。
2. 対象 Issue にラベルを付ける。**付けた時点で次の定期実行の対象になる**。確認だけで終える場合は手動実行後にラベルを外す。
3. Actions → Album page PRs → Run workflow で既定ブランチを選び、確認のみ（`dry_run`）にチェックを入れて実行する。Summary で番号、商品数、曲数、リンク候補数と保留理由を確認する。シートは本番と同じ方法で取得するが、GitHub への書き込みは行わない。PR 作成権限の確認には次の本実行が必要。
4. チェックを外して再実行するか、定期実行を待つ。同じラベルの全対象を処理する。PR の Files changed を確認し、必要に応じて手で修正してマージする。

## 判定と生成内容

- Issue 一覧はページ送りし、PR を除外する。該当なしなら Google 認証もシート取得もしない。対象があれば閲覧用スコープで一度だけ4表を読み取る。`Jobs` は進捗管理用で、Done は要求しない。シートの更新やラベルの操作はしない。
- 同じ Issue 番号の全商品が `Verify` / `Ready` で、[既存の厳格な検査](tools/README.md)を通った場合だけ進む。練習用の `DEMO-` は拒否する。`NotFound` を許す項目は空欄にする。出典、調査メモ、シート ID は PR に載せない。商品・曲の `notes` と商品リンクは公開対象なので内容を確認する。
- アルバム系の年欄は `published_year` の値をそのまま使い、空欄を別の年で埋めない。作品発売年と異なる場合は確認用に PR 本文に列挙する。サントラ系は年欄なしの9列。複数枚組は DISC ごとに分ける。
- 商品の `dates` の最も早い年を配置先に使う。出力は `docs/<年>/音源個別/<商品名>.md`。2017年以前は `before`。商品日付がない場合や既存ページと同名の場合は保留する。パスに使えない記号等はファイル名だけ置換する。
- 同じフォルダの `音源.md` で第2列が商品名に完全一致する未リンクの行が1行だけあれば、そのセルにリンクを付ける。該当なし・複数候補・表記揺れは人が確認する。年別一覧そのものや楽曲メモは新規作成しない。

## 再実行と復旧

- 基点は実行時の既定ブランチ。Issue ごとに `automation/album-<番号>` を新規作成し、同じ実行の他の Issue の差分を混ぜない。一覧の近い行を別 PR で変更した場合、マージ時の競合は手で調整する。
- 同じブランチの既存 PR があれば、閉じた PR を含めて再作成しない。シート修正を既存 PR に自動反映しない。修正は PR ブランチで行う。誤って閉じた場合は元の PR を再オープンする。
- PR 作成前に停止してブランチだけ残ったとき、基点と生成内容、コミット情報が一致すれば次回は PR 作成から再開する。異なる場合は上書きしない。既存ブランチの差分を調べ、手動で PR を作成するか、他の作業がないことを確認した上で不要なブランチだけを削除して再実行する。
- 未登録・調査中は通常の保留。商品別の検証失敗や API エラーは Summary に記録し、他の Issue も処理した上で実行を失敗として報告する。対象商品を [pull と validate](tools/README.md) で検査する。シートの取得失敗、4表の列不整合・数式など読み取り全体のエラーでは作成前に停止する。GitHub API のレート制限検出時は以降を次回に回す。
- 定期実行を止めるには Actions で Album page PRs を無効にする。対象を個別に外すには Issue のラベルを外す。

## オフラインテスト

リポジトリのルートで実行する。Google / GitHub の資格情報は不要。

~~~bash
python -m pip install -r agent_work/album/tools/requirements.txt
python -m unittest discover -s agent_work/album/tests
~~~
