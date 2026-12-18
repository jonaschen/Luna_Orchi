"""Per-folder project state stored in `.luna_studio.json` (overrides, roles, upload records)."""
import contextlib
import copy
import fcntl
import json
import os
import threading

STATE_FILE = ".luna_studio.json"
ROLES = ("narration", "music", "ignore")
AUTO_MUSIC = ("outro", "intro", "both", "none")

DEFAULT_FOLDER = {
    "series_name": "",
    "scripts_dir": "",
    "default_image": None,
    "default_intro": None,
    "default_outro": None,
    "auto_music": "outro",
    "playlist_id": "",
    "tags": "",
    "title_template": "",
    "description_template": "",
    "narration_provider": "notebooklm",
}


class ProjectState:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        self._mtime = None
        self._data = self._load()

    # ---- persistence ------------------------------------------------------
    def _empty(self):
        return {"version": 1, "folder": {}, "rows": {}, "roles": {}, "scripts_sent": {}, "imported": [],
                "active_script": {}, "deferred_uploads": {}}

    def _file_mtime(self):
        try:
            return os.stat(self.path).st_mtime_ns
        except OSError:
            return None

    def _load(self):
        data = self._empty()
        self._mtime = self._file_mtime()
        if os.path.exists(self.path):
            try:
                with open(self.path, encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    data.update(loaded)
            except (ValueError, OSError):
                os.replace(self.path, self.path + ".bak")
        return data

    def _refresh(self):
        """Pick up writes from other processes (web UI and CLI share this file)."""
        if self._file_mtime() != self._mtime:
            self._data = self._load()

    @contextlib.contextmanager
    def _mutation(self):
        """Cross-process read-modify-write: lock, reload, mutate, save."""
        with self._lock:
            with open(self.path + ".lock", "a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                try:
                    self._data = self._load()
                    yield self._data
                    self.save()
                finally:
                    fcntl.flock(lock, fcntl.LOCK_UN)

    def save(self):
        with self._lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
            self._mtime = self._file_mtime()

    def snapshot(self) -> dict:
        with self._lock:
            self._refresh()
            data = copy.deepcopy(self._data)
        data["folder"] = dict(DEFAULT_FOLDER, **data.get("folder", {}))
        return data

    # ---- folder settings --------------------------------------------------
    def folder(self) -> dict:
        with self._lock:
            self._refresh()
            return dict(DEFAULT_FOLDER, **self._data["folder"])

    def update_folder(self, patch: dict):
        unknown = set(patch) - set(DEFAULT_FOLDER)
        if unknown:
            raise ValueError(f"未知的資料夾設定: {', '.join(sorted(unknown))}")
        if "auto_music" in patch and patch["auto_music"] not in AUTO_MUSIC:
            raise ValueError(f"auto_music 必須是 {AUTO_MUSIC}")
        patch = {k: ("" if v is None and isinstance(DEFAULT_FOLDER[k], str) else v) for k, v in patch.items()}
        with self._mutation() as data:
            data["folder"].update(patch)

    # ---- rows -------------------------------------------------------------
    def row(self, row_id: str) -> dict:
        with self._lock:
            self._refresh()
            return copy.deepcopy(self._data["rows"].get(row_id, {}))

    def update_row(self, row_id: str, patch: dict):
        with self._mutation() as data:
            row = data["rows"].setdefault(row_id, {})
            for key, value in patch.items():
                if value is None:
                    row.pop(key, None)
                elif key == "meta" and isinstance(value, dict):
                    meta = row.setdefault("meta", {})
                    for mk, mv in value.items():
                        if mv is None:
                            meta.pop(mk, None)
                        else:
                            meta[mk] = mv
                    if not meta:
                        row.pop("meta")
                else:
                    row[key] = value
            if not row:
                data["rows"].pop(row_id, None)

    def rename_row(self, old_id: str, new_id: str):
        with self._mutation() as data:
            if old_id in data["rows"]:
                data["rows"][new_id] = data["rows"].pop(old_id)

    # ---- roles ------------------------------------------------------------
    def roles(self) -> dict:
        with self._lock:
            self._refresh()
            return dict(self._data["roles"])

    def set_role(self, filename: str, role):
        if role is not None and role not in ROLES:
            raise ValueError(f"角色必須是 {ROLES}")
        with self._mutation() as data:
            if role is None:
                data["roles"].pop(filename, None)
            else:
                data["roles"][filename] = role

    # ---- misc collections -------------------------------------------------
    def set_script_sent(self, script_path: str, sent: bool):
        with self._mutation() as data:
            if sent:
                data["scripts_sent"][script_path] = True
            else:
                data["scripts_sent"].pop(script_path, None)

    def set_active_script(self, script_path: str, at: float):
        """The episode the user is currently working on (last copied script/prompt)."""
        with self._mutation() as data:
            data["active_script"] = {"rel": script_path, "at": float(at)}

    def set_deferred(self, row_id: str, deferred: bool, since: str = ""):
        """Uploads postponed by the daily YouTube quota (S13-3)."""
        with self._mutation() as data:
            data.setdefault("deferred_uploads", {})
            if deferred:
                data["deferred_uploads"].setdefault(row_id, since)
            else:
                data["deferred_uploads"].pop(row_id, None)

    def add_imported(self, fingerprint: str):
        with self._mutation() as data:
            if fingerprint not in data["imported"]:
                data["imported"].append(fingerprint)
                data["imported"] = data["imported"][-2000:]
