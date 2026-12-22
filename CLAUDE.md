# Working agreement for Claude sessions on Luna Studio

- Source of truth for what to do next: `docs/BACKLOG.md`. Pick the first unchecked item of the
  current sprint, mark it `[~]`, finish it, mark `[x]` with the commit hash, append to the sprint log.
- TDD: write/extend a failing test in `tests/` first, then implement, then refactor.
  Run `python3 -m unittest discover -s tests -v` — all green before every commit.
- SOLID: pure logic (parsing, ffmpeg command building, metadata templating, board matching) has no
  I/O and is unit-tested; I/O (ffprobe, ffmpeg, filesystem, HTTP, YouTube API) sits behind small
  modules injected into the logic. One responsibility per module in `luna_studio/`.
- Stdlib only for the core; Google API libs are optional (YouTube tab shows install hint).
- Commit after each backlog item, small commits, push to `origin main`.
- NEVER commit media, story scripts, `.luna_studio.json`, client secrets or tokens (repo is PUBLIC;
  `.gitignore` is a whitelist — keep it that way).
- Media folder (26 GB) is the user's real data: never delete or rename user files in tests; tests use
  temp dirs and synthetic media generated with ffmpeg.
- Web UI: `web/style.css`, `app.js`, `workflow.js`, `youtube.js` are byte-identical in Story Studio and Luna Studio.
  Only `index.html` (name, `studio-header`, logo, examples) and `brand.css` (accent colours) differ. When the PO asks
  for a UI change in both, edit one, copy the four files, and run `tests/test_web_ui.py` in each repo.
- UI text is Traditional Chinese.
