"""`python3 -m luna_studio` — start the web UI (CLI subcommands arrive in Sprint 7)."""
import argparse
import os
import sys
import webbrowser

from .server import make_server
from .service import StudioService, check_dependencies


def main(argv=None):
    parser = argparse.ArgumentParser(prog="luna_studio", description="Luna Studio：故事 Podcast → YouTube 影片工作站")
    parser.add_argument("--dir", default=os.getcwd(), help="工作根目錄（預設：目前資料夾）")
    parser.add_argument("--host", default="127.0.0.1",
                        help="綁定位址（預設只限本機；要讓區網其他裝置連線請用 0.0.0.0）")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--open", action="store_true", help="啟動後自動開啟瀏覽器")
    args = parser.parse_args(argv)

    check_dependencies()
    service = StudioService(args.dir)
    httpd = make_server(service, args.host, args.port)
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
        service.queue.cancel()
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
