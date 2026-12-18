"""Command-line interface over StudioService — the entry point for scripts and the story skill.

    python3 -m luna_studio [serve] [--port 8080] ...        # web UI (default)
    python3 -m luna_studio board   --workdir 季資料夾 [--json]
    python3 -m luna_studio render  --workdir W (IDS... | --pending) [--json]
    python3 -m luna_studio publish --workdir W IDS... [--render] [--force]
    python3 -m luna_studio import  --workdir W [--file NAME --label EP05 --title 標題 --role music]
    python3 -m luna_studio scripts --workdir W
    python3 -m luna_studio meta    --workdir W ID
    python3 -m luna_studio folder  --workdir W [--set key=value ...]
    python3 -m luna_studio folders
    python3 -m luna_studio providers                         # narration providers
    python3 -m luna_studio daily   --workdir W SCRIPT.md [--provider command:x] [--publish-at ISO]
    python3 -m luna_studio chatgpt-import --zip 匯出.zip [--out 資料夾] [--rules 關鍵字.json] [--all]
    python3 -m luna_studio sync    [--dry-run]     # story DB ↔ Google Drive (rclone bisync)
    python3 -m luna_studio backup                  # guard + tests → push tool code to GitHub
    python3 -m luna_studio guard   (--staged | --tree | --install-hooks)   # public-repo guard
    python3 -m luna_studio bible   [--db 故事資料庫] [--log 摘要 --line 故事線 [--source 檔案] | --check 稿件]

Exit codes: 0 ok, 1 a task failed, 2 bad input, 3 waiting for a manual step (e.g. NotebookLM),
            4 rendered but the upload waits for the daily YouTube quota (the server resumes it).
"""
import argparse
import json
import os
import sys
import threading
import time
import webbrowser

from .config import SettingsStore
from .service import StudioService, check_dependencies

COMMANDS = ("serve", "board", "render", "publish", "import", "scripts", "meta", "folder", "folders",
            "providers", "daily", "bible", "chatgpt-import", "guard", "sync", "backup")


def _service(args) -> StudioService:
    svc = StudioService(args.root, SettingsStore())
    if getattr(args, "workdir", None) is not None:
        svc.workspace.set_dir(args.workdir)  # no persistence: CLI must not move the UI's folder
    return svc


def _emit(args, data, text_lines=None):
    if args.json or text_lines is None:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print("\n".join(text_lines))


def _wait(svc, task_ids, quiet):
    last = None
    while True:
        tasks = [t for t in svc.queue.snapshot() if t["id"] in task_ids]
        if not quiet:
            line = " | ".join(f"{t['label']} {t['status']} {t['progress']:.0f}%" for t in tasks)
            if line != last:
                print(line, file=sys.stderr)
                last = line
        if all(t["status"] in ("done", "failed", "cancelled", "skipped") for t in tasks):
            return tasks
        time.sleep(0.5)


def _wait_or_cancel(svc, task_ids, args):
    """Wait for tasks; on Ctrl-C cancel them (kills ffmpeg, removes .partial files) and exit 130."""
    try:
        return _wait(svc, task_ids, args.json)
    except KeyboardInterrupt:
        print("\n取消中…", file=sys.stderr)
        svc.queue.cancel()
        svc.queue.wait_idle(30)
        return None


def _report_tasks(args, tasks):
    if tasks is None:
        return 130
    _emit(args, {"tasks": tasks}, [f"{t['status']:9} {t['label']}" + (f"  ← {t['error']}" if t["error"] else "")
                                   for t in tasks])
    return 0 if all(t["status"] == "done" for t in tasks) else 1


# ---- commands -------------------------------------------------------------
def serve(args):
    check_dependencies()
    from .server import make_server
    service = StudioService(args.root)
    httpd = make_server(service, args.host, args.port)
    stop_watch = threading.Event()   # S13-3: uploads deferred by the YouTube quota resume after the reset
    threading.Thread(target=service.watch_quota, args=(stop_watch,), daemon=True).start()
    url = f"http://localhost:{args.port}"
    print("\n" + "=" * 56)
    print("🎙️  Luna Studio 已啟動")
    print(f"🔗  {url}")
    print(f"📂  工作根目錄：{service.workspace.root}")
    if args.host not in ("127.0.0.1", "localhost"):
        print(f"⚠️  綁定 {args.host}：區網內其他裝置也能存取")
    print("=" * 56 + "\n按 Ctrl+C 結束")
    if args.open:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n關閉中…")
        stop_watch.set()
        service.queue.cancel()
        httpd.server_close()
    return 0


def cmd_board(args):
    board = _service(args).board()
    board.pop("files", None)
    lines = []
    for r in board["stories"] + board["music"]:
        yt = (r.get("youtube") or {}).get("url", "")
        lines.append(f"{r['kind']:5} {r['ep'] or '----':6} {r['render_status']:5} {r['id']}"
                     f"  img={r['image'] or '-'} intro={r.get('intro') or '-'} outro={r.get('outro') or '-'} {yt}")
    _emit(args, board, lines)
    return 0


def _pending_ids(svc):
    board = svc.board()
    return [r["id"] for r in board["stories"] + board["music"] if not r["hidden"] and r["render_status"] != "done"]


def cmd_render(args):
    svc = _service(args)
    ids = _pending_ids(svc) if args.pending else args.ids
    if args.dry_run:
        _emit(args, {"ids": ids}, ids)
        return 0
    if not ids:
        _emit(args, {"tasks": []}, ["沒有需要渲染的集數"])
        return 0
    return _report_tasks(args, _wait_or_cancel(svc, svc.enqueue_render(ids), args))


def cmd_publish(args):
    svc = _service(args)
    task_ids = (svc.enqueue_render_and_upload(args.ids, force=args.force) if args.render
                else svc.enqueue_upload(args.ids, force=args.force))
    return _report_tasks(args, _wait_or_cancel(svc, task_ids, args))


def cmd_import(args):
    svc = _service(args)
    if args.downloads:
        svc.settings._data["downloads_dir"] = args.downloads  # one-off override, not persisted
    if not args.file:
        items = svc.scan_downloads()
        _emit(args, {"items": items}, [f"{i['role']:9} {i['label'] or '----':6} {i['name']}" for i in items])
        return 0
    done = svc.import_downloads([{"name": args.file, "label": args.label or "", "title": args.title or "",
                                  "role": args.role, "action": "copy" if args.copy else "move"}])
    _emit(args, {"imported": done}, done)
    return 0


def cmd_scripts(args):
    scripts = _service(args).list_scripts()
    _emit(args, {"scripts": scripts}, [f"{s['ep']:6} {'✓' if s['has_narration'] else ' '} {s['title']}  ({s['rel']})"
                                       for s in scripts])
    return 0


def cmd_meta(args):
    meta = _service(args).preview_metadata(args.id)
    _emit(args, meta, [f"{k}: {v}" for k, v in meta.items()])
    return 0


def cmd_folder(args):
    svc = _service(args)
    if args.set:
        patch = {}
        for item in args.set:
            key, sep, value = item.partition("=")
            if not sep:
                raise ValueError(f"--set 需要 key=value：{item}")
            patch[key] = value or None
        svc.update_folder(patch)
    folder = svc.state().folder()
    _emit(args, folder, [f"{k}: {v}" for k, v in folder.items()])
    return 0


def cmd_folders(args):
    data = _service(args).workdirs()
    _emit(args, data, data["dirs"])
    return 0


def cmd_providers(args):
    from .narration import available_providers
    providers = available_providers(_service(args).settings.get())
    _emit(args, {"providers": providers}, [f"{p['id']:24} {'自動' if p['automatic'] else '手動'}  {p['name']}"
                                           for p in providers])
    return 0


def cmd_daily(args):
    svc = _service(args)
    try:
        result = svc.run_daily(args.script, provider_id=args.provider, publish_at=args.publish_at,
                               privacy=args.privacy)
    except KeyboardInterrupt:
        svc.queue.cancel()
        svc.queue.wait_idle(30)
        return 130
    _emit(args, result, [f"{k}: {v}" for k, v in result.items()])
    return {"published": 0, "already_published": 0, "needs_narration": 3, "deferred_quota": 4}.get(result["status"], 1)


def cmd_bible(args):
    import datetime
    from . import bible
    db = args.db or os.path.join(args.root, bible.DEFAULT_DIRNAME)
    if args.log is not None:
        memory = os.path.join(db, bible.MEMORY_FILE)
        if not os.path.isfile(memory):
            raise FileNotFoundError(f"找不到 {memory}")
        date = args.date or datetime.date.today().isoformat()
        bible.append_canon_log(memory, date, args.line or "", args.log, args.source or "")
        _emit(args, {"ok": True, "memory": memory, "date": date}, [f"已記入正典紀錄：{memory}"])
        return 0
    index = bible.build_index(db)
    if args.check:
        path = os.path.realpath(args.check)
        if not path.startswith(index["root"] + os.sep) or not os.path.isfile(path):
            raise ValueError(f"稿件必須是故事資料庫內的檔案：{args.check}")
        with open(path, encoding="utf-8", errors="replace") as f:
            result = bible.check_script(index, os.path.relpath(path, index["root"]), f.read())
        _emit(args, result, [("✓ 可交給 Luna Studio" if result["ok"] else "✗ 需要修正") +
                             f"：{result['label'] or '?'} {result['title']}"]
              + [f"  錯誤：{e}" for e in result["errors"]] + [f"  提醒：{w}" for w in result["warnings"]])
        return 0 if result["ok"] else 2
    _emit(args, index, bible.summary_lines(index))
    return 0


def cmd_chatgpt_import(args):
    from . import chatgpt_export as cx
    out = args.out or os.path.join(args.root, cx.DEFAULT_DIRNAME)
    rules_path = args.rules or os.path.join(out, cx.RULES_FILE)
    if not os.path.isfile(rules_path):
        raise FileNotFoundError(f"找不到分類關鍵字檔：{rules_path}（格式：{{\"故事線\": [\"關鍵字\", …], …}}，最後一組是通用）")
    with open(rules_path, encoding="utf-8") as f:
        rules = json.load(f)
    if not isinstance(rules, dict) or not all(isinstance(v, list) for v in rules.values()):
        raise ValueError("分類關鍵字檔格式錯誤")
    if not os.path.isfile(args.zip):
        raise FileNotFoundError(f"找不到匯出檔：{args.zip}")
    report = cx.export(args.zip, out, rules, include_unmatched=args.all)
    by_line = "、".join(f"{k} {v}" for k, v in report["by_line"].items())
    _emit(args, dict(report, out=out), [
        f"共 {report['total']} 個對話，整理 {report['exported']} 個，略過 {report['skipped']} 個",
        f"分類：{by_line or '（無）'}",
        f"新增 {report['new']}、更新 {report['updated']}、未變 {report['unchanged']}、"
        f"保留你改過的 {report['kept_edited']}；附件 {report['attachments']}（缺 {report['attachments_missing']}）",
        f"索引：{os.path.join(out, cx.INDEX)}"])
    return 0


def cmd_guard(args):
    from . import gitguard
    if args.install_hooks:
        result = gitguard.install_hooks(args.root)
        _emit(args, result, [f"已安裝：{'、'.join(result['installed']) or '（無）'}"] +
              ([f"略過（已有別的 hook，未覆寫）：{'、'.join(result['skipped'])}"] if result["skipped"] else []))
        return 0
    problems = gitguard.scan_tree(args.root) if args.tree else gitguard.scan_staged(args.root)
    lines = [f"✗ {path}：{'；'.join(reasons)}" for path, reasons in problems]
    _emit(args, {"ok": not problems, "problems": [{"path": p, "reasons": r} for p, r in problems]},
          lines + ([f"公開 repo 防護：擋下 {len(problems)} 個檔案（用 git restore --staged <檔案> 移除）"]
                   if problems else ["公開 repo 防護：通過"]))
    return 1 if problems else 0


def cmd_sync(args):
    from . import bible, workstation
    db = args.db or os.path.join(args.root, bible.DEFAULT_DIRNAME)
    result = workstation.sync(db, args.remote, dry_run=args.dry_run)
    lines = ["同步完成" + ("（試跑，未實際變更）" if args.dry_run else "") if result["ok"]
             else f"同步失敗（rclone 代碼 {result['code']}）；若提示需要 --resync，請先確認兩邊內容再手動處理"]
    if result["ok"]:
        lines += bible.summary_lines(bible.build_index(db))
    _emit(args, result, lines)
    return 0 if result["ok"] else 1


def cmd_backup(args):
    import shlex
    from . import workstation
    result = workstation.backup(args.root, shlex.split(args.test_cmd) if args.test_cmd else None)
    if not result["ok"]:
        lines = {"guard": ["✗ 公開 repo 防護擋下："] + [f"  {p}：{'；'.join(r)}" for p, r in result["problems"]],
                 "tests": ["✗ 測試沒有全部通過，未推送"],
                 "push": [f"✗ 推送失敗：{result.get('error', '')}"]}[result["stage"]]
    else:
        lines = [f"已推送 {result['pushed']} 個 commit 到 GitHub" if result["pushed"] else "沒有需要推送的 commit"]
        if result["uncommitted"]:
            lines.append("尚未提交（不會備份）：" + "、".join(result["uncommitted"][:10]))
    _emit(args, dict(result, problems=[{"path": p, "reasons": r} for p, r in result["problems"]]), lines)
    return 0 if result["ok"] else 1


# ---- parser ---------------------------------------------------------------
def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=os.getcwd(), help="工作根目錄（預設：目前資料夾）")
    common.add_argument("--json", action="store_true", help="以 JSON 輸出")
    folder = argparse.ArgumentParser(add_help=False)
    folder.add_argument("--workdir", default=None, help="根目錄下的子資料夾（預設：上次在介面選的）")

    parser = argparse.ArgumentParser(prog="luna_studio", description="Luna Studio：故事 Podcast → YouTube 影片工作站",
                                     parents=[common])
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("serve", parents=[common], help="啟動網頁介面（預設）")
    p.add_argument("--host", default="127.0.0.1", help="預設只限本機；區網使用請設 0.0.0.0")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--open", action="store_true", help="啟動後開啟瀏覽器")
    p.add_argument("--dir", dest="root", help="（舊參數）同 --root")
    p.set_defaults(func=serve)

    sub.add_parser("board", parents=[common, folder], help="列出集數配對狀態").set_defaults(func=cmd_board)

    p = sub.add_parser("render", parents=[common, folder], help="渲染指定集數並等待完成")
    p.add_argument("ids", nargs="*")
    p.add_argument("--pending", action="store_true", help="渲染所有尚未渲染／素材已變更的集數")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("publish", parents=[common, folder], help="上傳到 YouTube（--render 先渲染）")
    p.add_argument("ids", nargs="+")
    p.add_argument("--render", action="store_true")
    p.add_argument("--force", action="store_true", help="已上傳過也重傳")
    p.set_defaults(func=cmd_publish)

    p = sub.add_parser("import", parents=[common, folder], help="列出或匯入下載資料夾的檔案")
    p.add_argument("--downloads")
    p.add_argument("--file")
    p.add_argument("--label", help="集數，例如 EP05 或 'Part2 EP05'")
    p.add_argument("--title")
    p.add_argument("--role", choices=["narration", "music", "image"])
    p.add_argument("--copy", action="store_true", help="複製而不是移動")
    p.set_defaults(func=cmd_import)

    sub.add_parser("scripts", parents=[common, folder], help="列出故事稿").set_defaults(func=cmd_scripts)

    p = sub.add_parser("meta", parents=[common, folder], help="預覽某集的 YouTube 資訊")
    p.add_argument("id")
    p.set_defaults(func=cmd_meta)

    p = sub.add_parser("folder", parents=[common, folder], help="檢視或修改系列設定")
    p.add_argument("--set", action="append", metavar="KEY=VALUE")
    p.set_defaults(func=cmd_folder)

    sub.add_parser("folders", parents=[common], help="列出可用的工作資料夾").set_defaults(func=cmd_folders)
    sub.add_parser("providers", parents=[common], help="列出旁白產生方式").set_defaults(func=cmd_providers)

    p = sub.add_parser("daily", parents=[common, folder], help="每日一集：稿件→旁白→渲染→上傳")
    p.add_argument("script", help="故事稿：相對於故事稿資料夾、相對於根目錄或絕對路徑（須位於故事稿資料夾內）")
    p.add_argument("--provider", help="旁白產生方式（預設：系列設定）")
    p.add_argument("--publish-at", help="排程公開時間，ISO 格式，例如 2026-12-20T20:00:00+08:00")
    p.add_argument("--privacy", choices=["private", "unlisted", "public"])
    p.set_defaults(func=cmd_daily)

    p = sub.add_parser("bible", parents=[common], help="故事世界聖經索引／記錄正典變更")
    p.add_argument("--db", help="故事資料庫資料夾（預設：根目錄下的 故事資料庫_Story_Projects）")
    p.add_argument("--log", metavar="摘要", help="在 PROJECT_MEMORY.md 的正典紀錄加一行")
    p.add_argument("--line", help="故事線名稱（搭配 --log）")
    p.add_argument("--source", help="依據的檔案（搭配 --log）")
    p.add_argument("--date", help="日期，預設今天（搭配 --log）")
    p.add_argument("--check", metavar="稿件", help="檢查新稿：檔名與標題集數、重複集數、跳號")
    p.set_defaults(func=cmd_bible)

    p = sub.add_parser("chatgpt-import", parents=[common], help="把 ChatGPT 匯出資料整理成 Markdown（依故事線分類）")
    p.add_argument("--zip", required=True, help="ChatGPT「匯出資料」寄來的 zip")
    p.add_argument("--out", help="輸出資料夾（預設：根目錄下的 ChatGPT_舊資料）")
    p.add_argument("--rules", help="分類關鍵字 JSON（預設：輸出資料夾內的 分類關鍵字.json）")
    p.add_argument("--all", action="store_true", help="與故事無關的對話也一併匯出到「未分類」")
    p.set_defaults(func=cmd_chatgpt_import)

    p = sub.add_parser("guard", parents=[common], help="公開 repo 防護：擋下非程式碼、媒體、大檔與金鑰")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--staged", action="store_true", help="檢查暫存區（pre-commit）")
    mode.add_argument("--tree", action="store_true", help="檢查 HEAD 的整棵樹（pre-push）")
    mode.add_argument("--install-hooks", action="store_true", help="安裝 pre-commit／pre-push hook")
    p.set_defaults(func=cmd_guard)

    p = sub.add_parser("sync", parents=[common], help="故事資料庫與 Google Drive 雙向同步（rclone bisync）")
    p.add_argument("--db", help="故事資料庫資料夾（預設：根目錄下的 故事資料庫_Story_Projects）")
    p.add_argument("--remote", default="gdrive:故事資料庫_Story_Projects")
    p.add_argument("--dry-run", action="store_true", help="只列出會變更的內容")
    p.set_defaults(func=cmd_sync)

    p = sub.add_parser("backup", parents=[common], help="防護檢查＋測試通過後，把程式碼推送到 GitHub")
    p.add_argument("--test-cmd", help="自訂測試指令（預設：unittest discover）")
    p.set_defaults(func=cmd_backup)
    return parser


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv in (["-h"], ["--help"]):
        build_parser().print_help()
        return 0
    # Legacy: `podcast_ui.py --port 8080` (no subcommand) still starts the web UI.
    if not any(a in COMMANDS for a in argv if not a.startswith("-")):
        argv = ["serve"] + [("--root" if a == "--dir" else a) for a in argv]
    else:
        argv = [("--root" if a == "--dir" else a) for a in argv]
    # global options may come before the subcommand; move them after it for argparse
    command_index = next(i for i, a in enumerate(argv) if a in COMMANDS)
    argv = [argv[command_index]] + argv[:command_index] + argv[command_index + 1:]
    args = build_parser().parse_args(argv)
    if args.root is None:
        args.root = os.getcwd()
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError) as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 2
