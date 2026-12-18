"""Daily GitHub Actions entry point. Only creates new refs and pull requests."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from grid import unpack
from pages import Pending, existing, plain_text, propose, ready
from pr_sources import with_sources
from sheets import GoogleSheets, NoRedirect

BOT = {"name": "github-actions[bot]",
       "email": "41898282+github-actions[bot]@users.noreply.github.com"}


class ApiError(Exception):
    pass


class Limited(ApiError):
    pass


def report(message):
    print(message, flush=True)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            print("- " + message, file=out)


class GitHub:
    def __init__(self, repo, token):
        self.owner = repo.split("/")[0]
        self.url = "https://api.github.com/repos/" + repo
        self.headers = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
                        "Content-Type": "application/json", "X-GitHub-Api-Version": "2026-03-10"}

    def api(self, endpoint, data=None):
        payload = None
        if data is not None:
            time.sleep(1)  # Space out mutations. Never automatically replay a POST.
            payload = json.dumps(data, ensure_ascii=False).encode()
        request = Request(self.url + endpoint, data=payload, headers=self.headers)
        try:
            with build_opener(NoRedirect).open(request, timeout=60) as response:
                return json.load(response)
        except HTTPError as e:
            if e.code == 404 and endpoint.startswith("/git/ref/heads/"):
                return None
            if e.code == 429 or (e.code == 403 and (
                    e.headers.get("Retry-After") or e.headers.get("X-RateLimit-Remaining") == "0"
                    or b"rate limit" in e.read().lower())):
                raise Limited from None
            raise ApiError(f"GitHub {request.method} {endpoint.split('?')[0]} HTTP {e.code}") from None
        except (OSError, ValueError):
            raise ApiError("GitHub API 通信失敗") from None

    def targets(self, label):
        numbers = set()
        page = 1
        while True:
            query = urlencode(dict(state="open", labels=label, per_page=100,
                                   sort="created", direction="asc", page=page))
            items = self.api("/issues?" + query)
            numbers.update(i["number"] for i in items if "pull_request" not in i)
            if len(items) < 100:
                return sorted(numbers)
            page += 1


def read_sheet():
    # Defer both authentication and the single Sheets GET until after discovery.
    from google.auth.transport.requests import Request as GoogleRequest
    from google.oauth2.service_account import Credentials

    info = json.loads(os.environ["ALBUM_GOOGLE_CREDENTIALS"])
    credentials = Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    credentials.refresh(GoogleRequest())
    os.environ["GOOGLE_SHEETS_ACCESS_TOKEN"] = credentials.token
    snapshot = GoogleSheets(os.environ["ALBUM_SHEET_ID"]).snapshot()
    return unpack(snapshot)[0]


def description(number, docs, linked):
    lines = [f"Closes #{number}", "", f"検証済み {len(docs)} 商品。年別一覧のリンク追加 {linked} 件。",
             "年欄は調査時の published_year を使用しています。", ""]
    for i, doc in enumerate(docs, 1):
        tracks = doc["tracks"]
        missing = sum(len(g["fields"]) for r in [doc["album"], *tracks]
                      for g in r["gaps"] if g["status"] == "NotFound")
        diffs = [f'D{t["disc"]} 収録順{t["position"]} ({t["published_year"]}/{t["work_year"]})'
                 for t in tracks if t["work_year"] and t["published_year"]
                 and t["work_year"] != t["published_year"]]
        lines.append(f"- 商品{i}　{len(tracks)} 曲、調査後も未判明 {missing} 項目")
        if diffs:
            lines.append("  - 採用年と作品年が異なる曲（採用年/作品年） " + "、".join(diffs))
    lines.extend(["", "マージ前に Issue の全商品が含まれるか、版・年・空欄・注記・一覧リンクをご確認ください。"])
    return with_sources("\n".join(lines), docs)


def blob_id(content):
    raw = content.encode()
    return hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()


def matches(commit, files, message, base):
    # A prior run might have been interrupted between creating the ref and the PR.
    items = commit["files"]
    return (commit["commit"]["message"] == message
            and commit["commit"]["author"]["email"] == BOT["email"]
            and [p["sha"] for p in commit["parents"]] == [base]
            and len(items) == len(files)
            and {f["filename"]: f["sha"] for f in items}
            == {path: blob_id(content) for path, content in files.items()})


def publish(gh, number, base, tree, branch, files, body, dry_run, label, *, album_title):
    head = f"automation/album-{number}"
    query = urlencode(dict(head=f"{gh.owner}:{head}", state="all", per_page=1))
    pulls = gh.api("/pulls?" + query)
    if pulls:
        return f"既存 PR #{pulls[0]['number']} を維持"
    # Keep the commit message stable for recovery of a branch without a PR.
    message = f"音源個別ページを追加 (#{number})"
    ref = gh.api("/git/ref/heads/" + head)
    if ref:
        commit = gh.api("/commits/" + ref["object"]["sha"])
        if not matches(commit, files, message, base):
            raise ApiError("既存ブランチの内容または基点が異なります。手動確認が必要です")
    if dry_run:
        return "作成可能（確認のみ）"
    current = gh.api(f"/issues/{number}")
    if current["state"] != "open" or label.casefold() not in {
            item["name"].casefold() for item in current["labels"]}:
        raise Pending("対象から外れました")
    title = album_title or current["title"]
    if not ref:
        items = [dict(path=path, mode="100644", type="blob", content=content)
                 for path, content in files.items()]
        new_tree = gh.api("/git/trees", {"base_tree": tree, "tree": items})
        commit = gh.api("/git/commits", dict(message=message, tree=new_tree["sha"],
                                              parents=[base], author=BOT, committer=BOT))
        gh.api("/git/refs", {"ref": "refs/heads/" + head, "sha": commit["sha"]})
    pr = gh.api("/pulls", dict(title=title, head=head, base=branch, body=body))
    return f"PR #{pr['number']} を作成"


def run(gh, root, base, tree, branch, label, dry_run):
    if not label.strip() or "," in label:
        raise ValueError("invalid label")
    numbers = gh.targets(label)
    report(f"対象の open Issue {len(numbers)} 件" + ("（確認のみ）" if dry_run else ""))
    if not numbers:
        return 0
    try:
        tables = read_sheet()
    except Exception as exc:
        report(f"シート取得失敗 ({type(exc).__name__})。Google 認証・共有先・シート ID・4表の構造を確認")
        return 1
    taken = existing(root)
    failed = False
    for idx, number in enumerate(numbers):
        try:
            docs = ready(tables, number)
            files, names, linked = propose(root, docs, taken)
            titles = {plain_text(doc["album"]["title"]) for doc in docs}
            result = publish(gh, number, base, tree, branch, files,
                             description(number, docs, linked), dry_run, label,
                             album_title=next(iter(titles)) if len(titles) == 1 else None)
            taken.update(names)
            count = sum(len(doc["tracks"]) for doc in docs)
            report(f"#{number} {result}。{len(docs)} 商品、{count} 曲、一覧リンク候補 {linked} 件")
        except Pending as exc:
            report(f"#{number} 保留。{exc}")
        except Limited:
            report(f"GitHub API 制限。#{number} 以降の {len(numbers)-idx} 件は次回再照合")
            return 1
        except ApiError as exc:
            report(f"#{number} {exc}")
            failed = True
        except (ValueError, TypeError, KeyError, IndexError, RecursionError, OverflowError):
            # Validation diagnostics may contain private sheet values.
            report(f"#{number} 検証失敗。対象商品の変換、strict 検査、リンク、ファイル名を確認")
            failed = True
    return int(failed)


def main():
    env = os.environ
    root = Path(__file__).resolve().parents[3]
    branch = env["BASE_BRANCH"]
    base, tree = subprocess.check_output(
        ["git", "rev-parse", "HEAD", "HEAD^{tree}"], text=True, cwd=root).split()
    if base != env["GITHUB_SHA"] or env["GITHUB_REF"] != "refs/heads/" + branch:
        report("既定ブランチと checkout の基点を確認してください")
        return 1
    gh = GitHub(env["GITHUB_REPOSITORY"], env["GH_TOKEN"])
    return run(gh, root, base, tree, branch, env["ALBUM_PR_LABEL"], env.get("DRY_RUN") != "false")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        # Suppress response bodies, spreadsheet data and credential diagnostics.
        report(f"実行失敗 ({type(exc).__name__})。GitHub 権限、Google 認証、4表の構造を確認")
        sys.exit(1)
