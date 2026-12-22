"""Thin HTTP adapter over StudioService. No business logic here."""
import json
import mimetypes
import os
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Dict, Tuple

from .scripts import find_script_dirs
from .service import StudioService

WEB_DIR = os.path.join(os.path.dirname(__file__), "web")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1"}


class HttpError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class Request:
    def __init__(self, handler: "Handler", path: str, query: dict):
        self.handler = handler
        self.path = path
        self.query = query
        self.headers = handler.headers
        self._body = None
        self._stream_used = False

    @property
    def length(self) -> int:
        return int(self.headers.get("Content-Length") or 0)

    @property
    def stream(self):
        self._stream_used = True
        return self.handler.rfile

    def finish(self):
        """Never leave request bytes on a keep-alive connection: they would be read as the start of the
        next request (the browser then got 501 "Unsupported method ('{}GET')")."""
        if self._stream_used:
            self.handler.close_connection = True  # a raw-stream route may not have read everything
        elif self._body is None and self.length:
            self.handler.rfile.read(self.length)

    def json(self) -> dict:
        if self._body is None:
            raw = self.stream.read(self.length) if self.length else b"{}"
            try:
                self._body = json.loads(raw.decode("utf-8") or "{}")
            except ValueError:
                raise HttpError(400, "JSON 格式錯誤")
        return self._body


Route = Callable[[StudioService, Request], object]


class Router:
    def __init__(self):
        self.routes: Dict[Tuple[str, str], Route] = {}

    def add(self, method: str, path: str):
        def deco(fn):
            self.routes[(method, path)] = fn
            return fn
        return deco

    def find(self, method: str, path: str):
        return self.routes.get((method, path))


router = Router()


# ---- routes ---------------------------------------------------------------
@router.add("GET", "/api/workdirs")
def _workdirs(svc, req):
    return svc.workdirs()


@router.add("POST", "/api/workdir")
def _set_workdir(svc, req):
    svc.set_workdir(req.json().get("path", ""))
    return svc.workdirs()


@router.add("GET", "/api/board")
def _board(svc, req):
    return svc.board()


@router.add("POST", "/api/row")
def _row(svc, req):
    body = req.json()
    svc.update_row(body.get("id", ""), body.get("patch") or {})
    return {"success": True}


@router.add("POST", "/api/role")
def _role(svc, req):
    body = req.json()
    svc.set_role(body.get("file", ""), body.get("role"))
    return {"success": True}


@router.add("POST", "/api/folder")
def _folder(svc, req):
    svc.update_folder(req.json().get("patch") or {})
    return svc.state().folder()


@router.add("POST", "/api/render")
def _render(svc, req):
    return {"task_ids": svc.enqueue_render(req.json().get("ids") or [])}


@router.add("POST", "/api/manual")
def _manual(svc, req):
    b = req.json()
    return {"task_ids": svc.enqueue_manual(b.get("image"), b.get("audios") or [],
                                           b.get("intro") or None, b.get("outro") or None)}


@router.add("GET", "/api/jobs")
def _jobs(svc, req):
    return {"tasks": svc.queue.snapshot(), "busy": svc.queue.is_busy()}


@router.add("POST", "/api/jobs/cancel")
def _cancel(svc, req):
    svc.queue.cancel(req.json().get("id"))
    return {"success": True}


@router.add("POST", "/api/jobs/clear")
def _clear(svc, req):
    svc.queue.clear_finished()
    return {"success": True}


@router.add("GET", "/api/settings")
def _settings(svc, req):
    return svc.settings.get()


@router.add("POST", "/api/settings")
def _update_settings(svc, req):
    svc.settings.update(req.json().get("patch") or {})
    return svc.settings.get()


@router.add("POST", "/api/upload")
def _upload(svc, req):
    name = urllib.parse.unquote(req.headers.get("X-File-Name") or "")
    if not name:
        raise HttpError(400, "缺少 X-File-Name")
    return {"success": True, "filename": svc.save_upload(name, req.stream, req.length)}


@router.add("POST", "/api/delete")
def _delete(svc, req):
    svc.delete_file(req.json().get("filename", ""))
    return {"success": True}


@router.add("GET", "/api/script-dirs")
def _script_dirs(svc, req):
    return {"dirs": find_script_dirs(svc.workspace.root)}


@router.add("GET", "/api/scripts")
def _scripts(svc, req):
    feature = svc.extensions["scripts"]
    directory = feature.directory(svc)
    return {"dir": svc.state().folder().get("scripts_dir", ""), "resolved": bool(directory),
            "scripts": svc.list_scripts(), "prompts": svc.settings.get()["notebooklm_prompts"],
            "series": svc.state().folder().get("series_name", ""),
            "active": svc.active_script().get("rel", "")}


@router.add("GET", "/api/script")
def _script(svc, req):
    return svc.read_script(req.query.get("rel", ""))


@router.add("GET", "/api/seasons")
def _seasons(svc, req):
    return {"seasons": svc.season_choices()}


@router.add("POST", "/api/season")
def _create_season(svc, req):
    return svc.create_season(req.json().get("dir", ""))


@router.add("POST", "/api/quota/resume")
def _quota_resume(svc, req):
    return {"queued": len(svc.resume_deferred()), "quota": svc.quota_status()}


@router.add("POST", "/api/schedule")
def _schedule(svc, req):
    body = req.json()
    if body.get("clear"):
        svc.clear_schedule(list(body.get("ids") or []))
        return {"success": True}
    return svc.schedule_rows(list(body.get("ids") or []), body.get("start"), body.get("every_days"))


@router.add("GET", "/api/theme-prompt")
def _theme_prompt(svc, req):
    rel = req.query.get("rel", "")
    return {"text": svc.theme_song_prompt(rel)}


@router.add("POST", "/api/script-active")
def _script_active(svc, req):
    svc.mark_script_active(req.json().get("rel", ""))
    return {"success": True}


@router.add("POST", "/api/script-sent")
def _script_sent(svc, req):
    body = req.json()
    svc.mark_script_sent(body.get("rel", ""), bool(body.get("sent")))
    return {"success": True}


@router.add("GET", "/api/downloads")
def _downloads(svc, req):
    s = svc.settings.get()
    return {"dir": s["downloads_dir"], "days": s["import_days"], "items": svc.scan_downloads()}


@router.add("POST", "/api/import")
def _import(svc, req):
    return {"imported": svc.import_downloads(req.json().get("items") or [])}


@router.add("GET", "/api/providers")
def _providers(svc, req):
    from .narration import available_providers
    return {"providers": available_providers(svc.settings.get())}


@router.add("GET", "/api/youtube/status")
def _yt_status(svc, req):
    status = svc.youtube.auth.status()
    if status["authorized"] and status["channel"] is None:
        try:
            status["channel"] = svc.youtube.backend_factory().channel()
        except Exception as exc:
            status["auth_error"] = f"無法讀取頻道：{exc}"
    return status


@router.add("POST", "/api/youtube/client-secret")
def _yt_secret(svc, req):
    if req.length > 64 * 1024:
        raise HttpError(400, "檔案過大")
    svc.youtube.auth.save_client_secret(req.stream.read(req.length))
    return svc.youtube.auth.status()


@router.add("POST", "/api/youtube/auth")
def _yt_auth(svc, req):
    svc.youtube.auth.start_auth()
    return svc.youtube.auth.status()


@router.add("POST", "/api/youtube/disconnect")
def _yt_disconnect(svc, req):
    svc.youtube.auth.disconnect()
    return svc.youtube.auth.status()


@router.add("GET", "/api/youtube/playlists")
def _yt_playlists(svc, req):
    return {"playlists": svc.youtube.backend_factory().playlists()}


@router.add("GET", "/api/meta")
def _meta(svc, req):
    row_id = req.query.get("id", "")
    return {"computed": svc.preview_metadata(row_id), "overrides": svc.find_row(row_id).get("meta", {})}


@router.add("GET", "/api/pack")
def _pack(svc, req):
    return svc.publish_pack(req.query.get("id", ""))


@router.add("POST", "/api/pack")
def _create_pack(svc, req):
    return svc.create_publish_pack(req.json().get("id", ""))


@router.add("POST", "/api/pack/published")
def _pack_published(svc, req):
    body = req.json()
    svc.record_published(body.get("id", ""), body.get("url") or "")
    return {"success": True}


@router.add("POST", "/api/publish")
def _publish(svc, req):
    body = req.json()
    ids, force = body.get("ids") or [], bool(body.get("force"))
    if body.get("render"):
        return {"task_ids": svc.enqueue_render_and_upload(ids, force=force)}
    return {"task_ids": svc.enqueue_upload(ids, force=force)}


# ---- handler --------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    service: StudioService = None
    local_only = True
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    def _send(self, status, body: bytes, content_type: str, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if status >= 400:
            # The request body may be unread; never reuse this keep-alive connection.
            self.close_connection = True
            self.send_header("Connection", "close")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, data, status=200):
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _host_ok(self) -> bool:
        if not self.local_only:
            return True
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0] if not (self.headers.get("Host") or "").startswith("[") \
            else (self.headers.get("Host") or "").split("]")[0] + "]"
        return host in LOCAL_HOSTS

    def _dispatch(self, method):
        url = urllib.parse.urlparse(self.path)
        path = url.path
        if not self._host_ok():
            return self.send_json({"error": "Host 不允許"}, 403)
        if method == "POST" and self.headers.get("X-Luna-Studio") != "1":
            return self.send_json({"error": "缺少 X-Luna-Studio 標頭"}, 403)
        try:
            if method == "GET" and (path == "/" or path.startswith("/static/")):
                return self._serve_static("index.html" if path == "/" else path[len("/static/"):])
            if method == "GET" and path.startswith("/files/"):
                return self._serve_file(urllib.parse.unquote(path[len("/files/"):]))
            if method == "GET" and path in ("/download-file", "/script-file"):
                query = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
                return self._serve_extra(path, query)
            route = router.find(method, path)
            if route is None:
                return self.send_json({"error": "Not Found"}, 404)
            query = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
            req = Request(self, path, query)
            result = route(self.service, req)
            req.finish()
            return self.send_json(result)
        except HttpError as e:
            self.send_json({"error": str(e)}, e.status)
        except (ValueError, FileNotFoundError) as e:
            self.send_json({"error": str(e)}, 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # last resort: report, keep serving
            self.send_json({"error": f"{e.__class__.__name__}: {e}"}, 500)

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    # ---- static & media ---------------------------------------------------
    def _serve_static(self, name):
        path = os.path.realpath(os.path.join(WEB_DIR, name))
        if not path.startswith(os.path.realpath(WEB_DIR) + os.sep) or not os.path.isfile(path):
            return self.send_json({"error": "Not Found"}, 404)
        with open(path, "rb") as f:
            body = f.read()
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self._send(200, body, ctype)

    def _serve_extra(self, path, query):
        """Preview files from the Downloads folder, or download a story script as an attachment."""
        try:
            if path == "/script-file":
                target = self.service.extensions["scripts"].resolve(self.service, query.get("rel", ""))
                return self._serve_path(target, attachment=os.path.basename(target))
            name = query.get("name", "")
            entries = {e["name"] for e in self.service.scan_downloads()}
            if os.path.basename(name) != name or name not in entries:
                raise ValueError("not found")
            return self._serve_path(os.path.join(self.service.settings.get()["downloads_dir"], name))
        except (ValueError, FileNotFoundError):
            return self.send_json({"error": "檔案不存在"}, 404)

    def _serve_file(self, name):
        try:
            path = self.service.file_path(name)
        except (ValueError, FileNotFoundError):
            return self.send_json({"error": "檔案不存在"}, 404)
        return self._serve_path(path)

    def _serve_path(self, path, attachment=None):
        size = os.path.getsize(path)
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if ctype == "audio/mp4a-latm":
            ctype = "audio/mp4"
        start, end, status = 0, size - 1, 200
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            first, _, last = rng[6:].split(",")[0].partition("-")
            try:
                if first:
                    start = int(first)
                    end = int(last) if last else size - 1
                else:
                    start = max(0, size - int(last))
            except ValueError:
                start, end = 0, size - 1
            end = min(end, size - 1)
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            status = 206
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if attachment:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + urllib.parse.quote(attachment))
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    chunk = f.read(min(256 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass


def make_server(service: StudioService, host: str = "127.0.0.1", port: int = 8080) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"service": service,
                                                "local_only": host in ("127.0.0.1", "localhost", "::1")})
    httpd = ThreadingHTTPServer((host, port), handler)
    httpd.daemon_threads = True
    return httpd
