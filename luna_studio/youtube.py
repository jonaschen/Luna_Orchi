"""YouTube Data API: OAuth (installed-app flow) and resumable uploads.

Google libraries are optional and imported lazily. The uploader depends on a small
backend interface (service / media / is_retriable) so it is testable without network.
"""
import json
import os
import threading
import time
from typing import Callable, Optional

SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube"]
RETRIABLE_STATUS = (500, 502, 503, 504)
MAX_RETRIES = 8


def libs_available() -> bool:
    try:
        import googleapiclient.discovery  # noqa: F401
        import google_auth_oauthlib.flow  # noqa: F401
        return True
    except ImportError:
        return False


def _write_private(path: str, data: bytes):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


class _CaptureUrl(str):
    """run_local_server() prints the auth URL via .format(url=...); capture it for the UI."""

    def __new__(cls, sink):
        obj = super().__new__(cls, "請在瀏覽器開啟以下網址完成授權：{url}")
        obj.sink = sink
        return obj

    def format(self, *args, **kwargs):
        self.sink["auth_url"] = kwargs.get("url")
        return str.format(str(self), *args, **kwargs)


class YouTubeAuth:
    def __init__(self, config_dir: str):
        self.client_secret_path = os.path.join(config_dir, "client_secret.json")
        self.token_path = os.path.join(config_dir, "youtube_token.json")
        self._lock = threading.Lock()
        self._flow_state = {"auth_in_progress": False, "auth_url": None, "auth_error": None}
        self._channel = None

    # ---- setup ------------------------------------------------------------
    def save_client_secret(self, raw: bytes):
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise ValueError("不是有效的 JSON 檔")
        info = data.get("installed") if isinstance(data, dict) else None
        if not info or not info.get("client_id") or not info.get("client_secret"):
            raise ValueError("需要「電腦版應用程式 (Desktop app)」類型的 OAuth 用戶端 JSON")
        _write_private(self.client_secret_path, raw)

    def status(self) -> dict:
        with self._lock:
            state = dict(self._flow_state)
        authorized = False
        if libs_available() and os.path.exists(self.token_path):
            try:
                authorized = self.credentials() is not None
            except Exception as exc:  # expired/revoked refresh token
                state["auth_error"] = f"授權已失效，請重新連結：{exc}"
        return dict(state, libs_installed=libs_available(), client_secret=os.path.exists(self.client_secret_path),
                    client_secret_path=self.client_secret_path, authorized=authorized, channel=self._channel)

    # ---- oauth ------------------------------------------------------------
    def credentials(self):
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        if not os.path.exists(self.token_path):
            return None
        creds = Credentials.from_authorized_user_file(self.token_path, SCOPES)
        if not creds.valid and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            _write_private(self.token_path, creds.to_json().encode("utf-8"))
        return creds if creds.valid else None

    def start_auth(self):
        if not libs_available():
            raise ValueError("尚未安裝 Google API 套件，請執行：.venv/bin/pip install -r requirements.txt")
        if not os.path.exists(self.client_secret_path):
            raise ValueError("請先提供 OAuth 用戶端 JSON（client_secret.json）")
        with self._lock:
            if self._flow_state["auth_in_progress"]:
                return
            self._flow_state.update(auth_in_progress=True, auth_url=None, auth_error=None)
        threading.Thread(target=self._run_flow, daemon=True, name="youtube-oauth").start()

    def _run_flow(self):
        from google_auth_oauthlib.flow import InstalledAppFlow
        try:
            flow = InstalledAppFlow.from_client_secrets_file(self.client_secret_path, SCOPES)
            creds = flow.run_local_server(port=0, open_browser=True, timeout_seconds=600,
                                          authorization_prompt_message=_CaptureUrl(self._flow_state),
                                          success_message="授權完成，可以關閉此視窗回到 Luna Studio。",
                                          # Always show the account + brand-channel picker; otherwise Google
                                          # silently reuses the account's default channel.
                                          prompt="select_account consent")
            _write_private(self.token_path, creds.to_json().encode("utf-8"))
            self._channel = None
            with self._lock:
                self._flow_state.update(auth_in_progress=False, auth_url=None)
        except Exception as exc:
            with self._lock:
                self._flow_state.update(auth_in_progress=False, auth_error=str(exc))

    def disconnect(self):
        if os.path.exists(self.token_path):
            os.remove(self.token_path)
        self._channel = None


class GoogleBackend:
    """Production backend for YouTubeUploader."""

    def __init__(self, auth: YouTubeAuth):
        self.auth = auth

    def service(self):
        from googleapiclient.discovery import build
        creds = self.auth.credentials()
        if creds is None:
            raise RuntimeError("尚未連結 YouTube 帳號（設定 → YouTube）")
        return build("youtube", "v3", credentials=creds, cache_discovery=False)

    def media(self, path, mimetype, resumable):
        from googleapiclient.http import MediaFileUpload
        return MediaFileUpload(path, mimetype=mimetype, resumable=resumable,
                               chunksize=8 * 1024 * 1024 if resumable else -1)

    def is_retriable(self, exc) -> bool:
        from googleapiclient.errors import HttpError
        if isinstance(exc, HttpError):
            return exc.resp.status in RETRIABLE_STATUS
        return isinstance(exc, (ConnectionError, TimeoutError, OSError))

    def channel(self) -> Optional[dict]:
        if self.auth._channel is None:
            items = self.service().channels().list(part="snippet", mine=True).execute().get("items", [])
            self.auth._channel = {"id": items[0]["id"], "title": items[0]["snippet"]["title"]} if items else {}
        return self.auth._channel

    def playlists(self) -> list:
        service, out, token = self.service(), [], None
        while True:
            resp = service.playlists().list(part="snippet", mine=True, maxResults=50, pageToken=token).execute()
            out += [{"id": p["id"], "title": p["snippet"]["title"]} for p in resp.get("items", [])]
            token = resp.get("nextPageToken")
            if not token:
                return out


def _error_text(exc) -> str:
    content = getattr(exc, "content", None)
    if content:
        try:
            err = json.loads(content.decode("utf-8")).get("error", {})
            return f"{err.get('code')} {err.get('message')}"
        except (ValueError, AttributeError):
            pass
    return str(exc) or exc.__class__.__name__


class YouTubeUploader:
    def __init__(self, backend, sleep: Callable[[float], None] = time.sleep):
        self.backend = backend
        self.sleep = sleep

    def _with_retries(self, call, check_cancel):
        attempt = 0
        while True:
            check_cancel()
            try:
                return call()
            except Exception as exc:
                if not self.backend.is_retriable(exc):
                    raise
                attempt += 1
                if attempt > MAX_RETRIES:
                    raise RuntimeError(f"上傳多次重試仍失敗：{_error_text(exc)}")
                self.sleep(min(2 ** attempt, 60))

    def upload(self, video_path: str, meta: dict, thumbnail_path: Optional[str],
               on_progress: Callable[[float], None], check_cancel: Callable[[], None]) -> dict:
        service = self.backend.service()
        status = {"privacyStatus": meta["privacy"], "selfDeclaredMadeForKids": bool(meta["made_for_kids"])}
        if meta.get("publish_at"):
            status["publishAt"] = meta["publish_at"]
        body = {
            "snippet": {"title": meta["title"], "description": meta["description"], "tags": meta["tags"],
                        "categoryId": meta["category_id"], "defaultLanguage": meta["language"],
                        "defaultAudioLanguage": meta["language"]},
            "status": status,
        }
        request = service.videos().insert(part="snippet,status", body=body,
                                          media_body=self.backend.media(video_path, "video/mp4", True),
                                          notifySubscribers=bool(meta.get("notify_subscribers")))
        response = None
        while response is None:
            progress, response = self._with_retries(request.next_chunk, check_cancel)
            if progress is not None:
                on_progress(round(progress.progress() * 100, 1))
        video_id = response["id"]
        warnings = []
        if thumbnail_path:
            try:
                service.thumbnails().set(videoId=video_id, media_body=self.backend.media(
                    thumbnail_path, "image/jpeg", False)).execute()
            except Exception as exc:
                warnings.append(f"縮圖設定失敗（頻道可能尚未驗證電話）：{_error_text(exc)}")
        if meta.get("playlist_id"):
            try:
                service.playlistItems().insert(part="snippet", body={"snippet": {
                    "playlistId": meta["playlist_id"],
                    "resourceId": {"kind": "youtube#video", "videoId": video_id}}}).execute()
            except Exception as exc:
                warnings.append(f"加入播放清單失敗：{_error_text(exc)}")
        return {"video_id": video_id, "url": f"https://youtu.be/{video_id}", "warnings": warnings}
