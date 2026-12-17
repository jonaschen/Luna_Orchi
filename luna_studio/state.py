"""Per-folder project state stored in `.luna_studio.json` (overrides, roles, upload records)."""
import copy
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
        self._data = self._load()

    # ---- persistence ------------------------------------------------------
    def _empty(self):
        return {"version": 1, "folder": {}, "rows": {}, "roles": {}, "scripts_sent": {}, "imported": []}

    def _load(self):
        data = self._empty()
        if os.path.exists(self.path):
            try:
                with open(self.path, encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    data.update(loaded)
            except (ValueError, OSError):
                os.replace(self.path, self.path + ".bak")
        return data

    def save(self):
        with self._lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)

    def snapshot(self) -> dict:
        with self._lock:
            data = copy.deepcopy(self._data)
        data["folder"] = dict(DEFAULT_FOLDER, **data.get("folder", {}))
        return data

    # ---- folder settings --------------------------------------------------
    def folder(self) -> dict:
        with self._lock:
            return dict(DEFAULT_FOLDER, **self._data["folder"])

    def update_folder(self, patch: dict):
        unknown = set(patch) - set(DEFAULT_FOLDER)
        if unknown:
            raise ValueError(f"未知的資料夾設定: {', '.join(sorted(unknown))}")
        if "auto_music" in patch and patch["auto_music"] not in AUTO_MUSIC:
            raise ValueError(f"auto_music 必須是 {AUTO_MUSIC}")
        with self._lock:
            self._data["folder"].update(patch)
            self.save()

    # ---- rows -------------------------------------------------------------
    def row(self, row_id: str) -> dict:
        with self._lock:
            return copy.deepcopy(self._data["rows"].get(row_id, {}))

    def update_row(self, row_id: str, patch: dict):
        with self._lock:
            row = self._data["rows"].setdefault(row_id, {})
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
                else:
                    row[key] = value
            if not row:
                self._data["rows"].pop(row_id, None)
            self.save()

    def rename_row(self, old_id: str, new_id: str):
        with self._lock:
            if old_id in self._data["rows"]:
                self._data["rows"][new_id] = self._data["rows"].pop(old_id)
                self.save()

    # ---- roles ------------------------------------------------------------
    def roles(self) -> dict:
        with self._lock:
            return dict(self._data["roles"])

    def set_role(self, filename: str, role):
        if role is not None and role not in ROLES:
            raise ValueError(f"角色必須是 {ROLES}")
        with self._lock:
            if role is None:
                self._data["roles"].pop(filename, None)
            else:
                self._data["roles"][filename] = role
            self.save()

    # ---- misc collections -------------------------------------------------
    def set_script_sent(self, script_path: str, sent: bool):
        with self._lock:
            if sent:
                self._data["scripts_sent"][script_path] = True
            else:
                self._data["scripts_sent"].pop(script_path, None)
            self.save()

    def add_imported(self, fingerprint: str):
        with self._lock:
            if fingerprint not in self._data["imported"]:
                self._data["imported"].append(fingerprint)
                self._data["imported"] = self._data["imported"][-2000:]
                self.save()
