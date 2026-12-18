"""Story-script and Downloads-import use-cases (mixed into StudioService)."""
import os
import time
import shutil

from . import bible, importer, seasons
from .naming import EpisodeKey
from .scripts import parse_script_meta
from .matching import suggest_episode
from .metadata import fill_template
from .narration_text import clean_script_for_narration, synopsis


def unique_name(directory: str, name: str) -> str:
    stem, ext = os.path.splitext(name)
    candidate, n = name, 2
    while os.path.exists(os.path.join(directory, candidate)):
        candidate = f"{stem} ({n}){ext}"
        n += 1
    return candidate


class LibraryMixin:
    """Requires: extensions['scripts'], state, board, settings, workspace."""

    # ---- story scripts (NotebookLM prep) -------------------------------------
    def list_scripts(self) -> list:
        feature = self.extensions["scripts"]
        sent = self.state().snapshot().get("scripts_sent", {})
        board = self.board()
        narrated = [EpisodeKey.from_id(r["key"]) for r in board["stories"] if r["key"]]
        out = []
        for e in feature.entries(self):
            out.append({"rel": e.rel, "key": e.key.id, "ep": e.key.label, "title": e.title, "size": e.size,
                        "sent": bool(sent.get(e.rel)),
                        "has_narration": any(e.key.same_episode(k) for k in narrated)})
        return out

    def read_script(self, rel: str) -> dict:
        path = self.extensions["scripts"].resolve(self, rel)
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        return dict(parse_script_meta(text), text=text, clean_text=clean_script_for_narration(text), rel=rel)

    def theme_song_prompt(self, rel: str) -> str:
        data = self.read_script(rel)
        key = next((e.key.label for e in self.extensions["scripts"].entries(self) if e.rel == rel), "")
        return fill_template(self.settings.get()["theme_song_prompt"], {
            "series": self.state().folder().get("series_name", ""), "ep": key,
            "title": data["episode_title"] or data["title"], "synopsis": synopsis(data["text"])})

    def mark_script_active(self, rel: str, now: float = None):
        self.extensions["scripts"].resolve(self, rel)
        self.state().set_active_script(rel, time.time() if now is None else now)

    def active_script(self) -> dict:
        return self.state().snapshot().get("active_script") or {}

    # ---- new season from the story DB (S11-4) ----------------------------------
    def _story_db(self):
        path = os.path.join(self.workspace.root, bible.DEFAULT_DIRNAME)
        return path if os.path.isdir(path) else None

    def season_choices(self) -> list:
        db = self._story_db()
        return seasons.season_choices(bible.build_index(db)) if db else []

    def create_season(self, season_dir: str) -> dict:
        """Create (or reopen) the media folder for a DB season and switch to it; never overwrites settings."""
        db = self._story_db()
        if not db:
            raise ValueError(f"找不到故事資料庫資料夾：{bible.DEFAULT_DIRNAME}")
        plan = seasons.plan_season(bible.build_index(db), bible.DEFAULT_DIRNAME, season_dir)
        target = os.path.join(self.workspace.root, plan["media_dir"])
        created = not os.path.isdir(target)
        os.makedirs(target, exist_ok=True)
        self.set_workdir(plan["media_dir"])
        folder = self.state().folder()
        patch = {k: plan[k] for k in ("scripts_dir", "series_name") if not folder.get(k)}
        if patch:
            self.update_folder(patch)
        return dict(plan, workdir=plan["media_dir"], created=created)

    def mark_script_sent(self, rel: str, sent: bool):
        self.extensions["scripts"].resolve(self, rel)
        self.state().set_script_sent(rel, bool(sent))

    # ---- downloads import ----------------------------------------------------
    def scan_downloads(self) -> list:
        s = self.settings.get()
        snap = self.state().snapshot()
        items = importer.scan_downloads(s["downloads_dir"], s["import_days"], set(snap.get("imported", [])),
                                        s["music_exts"])
        scripts = [{"rel": e.rel, "key": e.key, "title": e.title} for e in self.extensions["scripts"].entries(self)]
        active, now = snap.get("active_script") or {}, time.time()
        for item in items:
            item.update(suggest_episode(item["name"], scripts, active, now))
        return items

    def import_downloads(self, items: list) -> list:
        s = self.settings.get()
        source_dir = s["downloads_dir"]
        available = {e["name"]: e for e in importer.scan_downloads(source_dir, 3650, set(), s["music_exts"])}
        done = []
        for item in items:
            name = item.get("name", "")
            if os.path.basename(name) != name or name not in available:
                raise ValueError(f"下載資料夾中找不到：{name}")
            entry = available[name]
            target = unique_name(self.workspace.dir, importer.build_import_name(item.get("label", ""), item.get("title", ""), entry["ext"]))
            dest = self.workspace.resolve_own(target)
            src = os.path.join(source_dir, name)
            if item.get("action") == "copy":
                shutil.copy2(src, dest)
            else:
                shutil.move(src, dest)
            role = item.get("role")
            if role in ("narration", "music") and role != importer.default_role(entry["ext"], s["music_exts"]):
                self.state().set_role(target, role)
            self.state().add_imported(entry["fingerprint"])
            done.append(target)
        return done
