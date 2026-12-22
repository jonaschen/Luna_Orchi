# Luna Studio — Product Backlog & Sprint Board

Product goal: 把「故事稿 → NotebookLM（語音＋圖片）→（選擇性）Gemini 主題曲 → MP4 → YouTube」
流程中的重複步驟自動化。媒體檔不進 git（repo 是公開的）。

Status legend: `[ ]` todo · `[~]` in progress · `[x]` done（附 commit）

## Decisions (from product owner, 2026-12-18)
- 音樂用法：片頭、片尾（既有）、主題曲單獨做成音樂影片。（不做背景音樂墊底）
- YouTube：用 YouTube Data API 自動上傳，預設 private，由使用者在 YouTube Studio 公開。
- Repo 只放工具程式碼；故事稿／媒體／OAuth 金鑰一律排除（.gitignore 白名單）。
- 之後會有 story-bible skill 驅動此工具做每日故事集；音檔產生方式會更換 → 工具需有 CLI 與可插拔的 narration provider。
- NotebookLM：半自動 — 工具挑稿、複製提示詞；下載後從 ~/Downloads 匯入並依 EP 編號歸檔。
- **2026-12-20 更新：YouTube API 自動上傳暫緩（ON HOLD）**，改走「一鍵上架小幫手（半自動）」。依據是 Story Studio
  （從本 repo fork 出去）第一支試作影片的檢討：未通過 Google 稽核的專案透過 API 上傳會被鎖成私人（`publishAt` 也不會公開）、
  有配額與風控限制，營利／AI 聲明／片尾畫面本來就要進 YouTube Studio 設定。現有 YouTube 程式碼保留，但不再投入開發。
  另外，Luna 時期的 YouTube 模組其實只跑過 fake backend，從沒真的上傳過。

## Sprint 1 — Foundation (TDD core, keep old features working)
- [x] S1-1 `luna_studio/` package skeleton, `podcast_ui.py` stays the launcher; unittest runner (`python3 -m unittest`) (e315889)
- [x] S1-2 Filename parser: EP / Part / 第X部 / roman numerals → episode key + title (tests first) (e315889)
- [x] S1-3 Media probe with cache (single ffprobe call, keyed by size+mtime) (c40e5b9)
- [x] S1-4 Render command builder: image + [intro clip w/ fade] + narration + [outro], volume, gaps, aac copy fast-path, +faststart, input validation (tests first) (c40e5b9)
- [x] S1-5 Job queue (sequential worker, progress, cancel, dependencies), renders to `.partial.mp4` then atomic rename (c4c0190)
- [x] S1-6 ThreadingHTTPServer, bind 127.0.0.1 by default (`--host`, `--port`, `--dir`), legacy endpoints preserved (942ae75)

## Sprint 2 — Episode Board
- [x] S2-1 Project state `.luna_studio.json` per work folder (overrides, roles, upload records), atomic save (e230a76)
- [x] S2-2 Board builder: one row per narration file, auto-match image/music by key, candidates + overrides (e230a76)
- [x] S2-3 Work-folder switcher (sub-folders of root only, path-safety tests) (5698ca5)
- [x] S2-4 UI: board tab, batch render with per-episode image (2821f27)

## Sprint 3 — Music
- [x] S3-1 Folder defaults: default intro / outro / image, auto-music mode (outro|intro|both|none) (2821f27)
- [x] S3-2 Music rows → standalone music video render (2821f27)
- [x] S3-3 Settings: intro clip length, fade, volume dB, gap (2821f27)

## Sprint 4 — NotebookLM & Import
- [x] S4-1 Script scanner (md files with EP keys; H1 title + subtitle extraction) (720c0f7)
- [x] S4-2 NotebookLM tab: copy script / copy prompt template / mark as sent (720c0f7)
- [x] S4-3 Downloads importer: scan recent media, role guess, rename `EPxx 標題.ext`, move/copy, no overwrite (720c0f7)

## Sprint 5 — YouTube
- [x] S5-1 Metadata templates (title ≤100 chars, `< >` stripped, description ≤5000 bytes) with placeholders (tests first) (64ab076)
- [x] S5-2 OAuth (client_secret in ~/.config/luna_studio, token chmod 600), status endpoint (8f1d547)
- [x] S5-3 Resumable upload with retry, thumbnail (1280x720 ≤2MB), playlist insert, record video id; duplicate-upload guard (8f1d547)
- [x] S5-4 UI: metadata editor modal, render+upload chain, account panel (323b6f5)

## Sprint 6 — Hardening & Docs
- [x] S6-1 README (setup, Google Cloud OAuth steps, quota & unverified-app private-lock caveat) (4b3507a)
- [x] S6-2 End-to-end smoke test with synthetic media (101c13d)
- [x] S6-3 Review pass (/code-review), fix findings (af519ad)

## Sprint 7 — Automation hooks (for the story skill)
- [x] S7-1 CLI `python3 -m luna_studio` (board / render / upload / import) with JSON output, same core as web UI (fdd7e07)
- [x] S7-2 Narration provider interface (Open/Closed): `ManualImportProvider` (NotebookLM) now; future TTS (c8b3749)
      providers plug in without touching render/upload code. Provider chosen per folder in settings.
- [x] S7-3 "Daily episode" pipeline command: script → narration (provider) → render → upload (private / scheduled publishAt) (c8b3749)

## Sprint 8 — Story-world skill (Claude Code skill, separate from this tool)
- [x] S8-1 Skill `story-bible`: read & maintain world bible (characters, places, canon registry, timeline) from 故事資料庫
      (PO: bible = existing PROJECT_MEMORY.md + 世界觀 folders). `luna_studio/bible.py` index + `bible` CLI
      (`--log` appends to the canon log in PROJECT_MEMORY.md); skill at `.claude/skills/story-bible/` (ca39cd9)
- [x] S8-2 Skill writes a new episode script consistent with the bible, updates bible/canon log
      (`bible --check` validates filename/heading EP, duplicates, gaps, superseded lines; skill §4) (6d2900e)
- [x] S8-3 Skill hands off to S7-3 pipeline for daily upload (`daily` accepts absolute / root-relative script
      paths inside scripts_dir; skill §5 covers workdir lookup, exit codes, NotebookLM manual loop) (0d949cb)
- [x] S8-4 Evaluate alternative narration tools (e.g. Gemini TTS / other TTS) as providers behind S7-2
      → docs/NARRATION_PROVIDERS.md (comparison, trial order, how to plug in via narration_commands) (7c86f84)

## Sprint 9 — Follow-ups found in Sprint 8
- [→] S9-1 moved to S11-1 · [→] S9-2 moved to S10-1
- [ ] S9-3 Reference `gemini_tts` command-provider script (chunking + ffmpeg concat to .m4a, key from env)
      — BLOCKED until the PO picks the tool to trial and has an API key
- [x] S9-4 (PO request) ChatGPT data export → Markdown per conversation, grouped by story line via a LOCAL keyword
      file (never in repo), attachments copied, index, idempotent re-runs that never overwrite user edits;
      CLI `chatgpt-import` (624e180)


> Sprints 10–13 come from the agy upgrade plan (temp/luna_studio_upgrade_plan.md, 2026-12-18), adopted by the
> Claude session after review. (The "rclone shared client-id is rate limited from April 2027" point was later
> confirmed by rclone's own notice during `sync` — covered by S13-4.)

## Sprint 10 — Guard rails & foundation (plan Sprint A)
- [x] S10-1 Half episodes: `EP02.5` gets its own key (`P2-EP02.5`) in naming/board/import/scripts (was S9-2; TDD) (8510773)
- [x] S10-2 Git guard (pure checker + hook installer): block files > 500 KB, media/zip, anything under story
      folders, and OAuth secrets in staged changes. Whitelist-based (blocks `git add -f` too); `guard --staged|--tree|
      --install-hooks`; hooks installed locally (e40b8cd)
- [x] S10-3 `run.sh` subcommands: default = check ffmpeg/rclone, refresh .venv when requirements change, start UI;
      `test`; `sync` (rclone bisync story DB ↔ Drive, excluding *.bak/*.tmp, then `bible` summary);
      `backup` (guard + tests green → show summary → push); also passes any CLI command through and
      installs the guard hooks. Logic in `luna_studio/workstation.py` + `sync`/`backup` CLI (e2bb02f)
- [x] S10-4 GitHub Actions CI (ffmpeg + guard + unittest), approved by the PO 2026-12-18 (d4ec64b)

## Sprint 11 — NotebookLM speed-up (plan Sprint B)
- [x] S11-1 `clean_script_for_narration` (pure): strip author notes / continuity notes / revision logs / tables /
      markdown; "copy clean text" button; also `{plain_text_file}` for command providers (was S9-1).
      Rules derived from all 175 real episodes (incl. Part 7); min kept ratio 0.60, none emptied (26baf2b)
- [x] S11-2 Gemini theme-song prompt template (filled from title + synopsis); copying marks the active episode.
      Own setting `theme_song_prompt` (stored `notebooklm_prompts` lists would hide a new default); synopsis =
      opening story text (recap first) cut at a sentence end; active episode in state `active_script` (6f91e29)
- [x] S11-3 Smart import: match downloads by title slug (EN/ZH) against the season's scripts; fall back to the
      episode copied/sent in the last 60 min; confidence + source shown; auto-rescan on tab focus.
      `matching.py`: EP in name (1.0) → EN words / ZH bigram containment ≥0.6 with a 0.15 margin (≤0.9) →
      active episode (0.3, never auto-ticked). On 335 real downloads vs every season: 3 title matches, 0 wrong;
      NotebookLM invents its own titles, so the active-episode fallback is the main path (3f8b2d8)
- [x] S11-4 "New season from story DB": pick line + part from the `bible` index → create folder + scripts_dir/series.
      `seasons.py` (pure) + header "＋ 新季" dialog; media folder under `媒體_Media/` (outside the Drive-synced DB),
      existing folder settings never overwritten; `scan_scripts` skips `_Archive*`/`舊版_*` (wolf Part 2 had
      14 archived duplicates) (e978466)

## Sprint 12 — Board & audio quality (plan Sprint C)
- [x] S12-1 Board can show script rows that have no narration yet (whole-season progress at a glance).
      `board["pending"]` (separate from `stories`, so render/daily are unchanged); 「顯示待旁白」 toggle, rows in
      episode order with sent state and ready cover; real Part 7 folder shows all 24 (2b23328)
- [x] S12-2 `shared_assets/` at the root: intro/outro/cover selectable from every season.
      Names `shared:<file>` resolve to `<root>/shared_assets/`; board `shared` list kept apart from `files`;
      never rows/auto-matched; `resolve_own` for every write/delete (delete + upload could otherwise reach
      shared files); render signature follows shared mtimes; not listed as a season (5ab1c97)
- [x] S12-3 Loudness normalisation (`loudnorm` I=-16 TP=-1.5 LRA=11) option; keep the `-c:a copy` fast path.
      `render.loudnorm` (default off): one single-pass loudnorm over the whole programme after concat, then
      `aresample=48000`; part of the render signature; ffmpeg test: -30 dB tone → -16±2.5 LUFS (4b292a9)

## Sprint 13 — YouTube richness & scheduling (plan Sprint D)
- [x] S13-1 Description from the script: `{synopsis}`, `{cast}`, and `{chapters}` from the real render timings.
      `parse_cast` (bold list leads / first table column of the cast section; 61/151 real episodes have one);
      `render.audio_timeline` shared with `plan_render`; chapters = intro / story / outro only (section times
      inside the narration audio are unknown), emitted only under YouTube's rules (≥3, first 0:00, ≥10 s).
      Stored user templates are not changed: add the placeholders in Settings (080ee76)
- [x] S13-2 Batch schedule: start time + every N days → incremental publishAt.
      `schedule.py` (pure: future start, 1–60 days, UTC "Z"); `schedule_rows` in episode order, skips rows already
      on YouTube; `/api/schedule` (+ clear); 「📅 排程選取」 dialog with preview, 📅 badge per row (58ba707)
- [x] S13-3 Quota guard (default 5 uploads/day): render now, defer uploads (`deferred_quota`), resume next day.
      `quota.py`: global upload log in the config dir (quota is per GCP project), Pacific-midnight day, allowance
      minus in-flight uploads; over-limit rows deferred per folder, task re-checks at run time; server thread
      resumes every 30 min (current folder) + button; `daily` → `deferred_quota`, exit code 4 (9828553)
- [x] S13-4 README: one Google Cloud project for YouTube + Drive (own rclone client_id: rclone warns the shared
      one is rate limited from 2027-04-01); OAuth consent "In production" to avoid 7-day
      token expiry (unverified-app caveats). Also corrected: API uploads from unaudited projects stay locked
      private (publishAt will not make them public) — checked against Google's docs (bef13d0)

## Bugs (PO reports)
- [x] B1 「1. 稿件」 could not switch series: the scripts list follows the 📂 work folder, but switching it only
      reloaded the board. Now a `workdir-changed` event reloads tabs 1–2, and tab 1 has its own 「📂 系列」 picker
      kept in step with the header one (bf86016)
- [x] B2 scripts_dir could not be browsed (the input's suggestions were media folders). `find_script_dirs` lists
      folders that directly hold episode scripts (skips archive/舊版/hidden, root backup/temp), `/api/script-dirs`,
      「📁 故事稿資料夾…」 dialog with filter in tab 1 and in the folder settings; picking saves at once (e01e90c)
- [x] B3 HTTP/1.1 keep-alive: unread POST bodies leaked into the next request (`{}GET` → `501 Unsupported method`).
      The server now drains unread bodies; regression test (bc7ab3f, same fix as Story Studio ab0026c)
- [x] B4 Linking YouTube always shows the Google account/channel picker (`prompt="select_account consent"`), so a
      Brand channel can be chosen (9ab5149, same fix as Story Studio 03220ad)

## UI 改版（PO 要求，2026-12-22；Luna Studio 與 Story Studio 同步）
- [x] U1 左側欄（系列、流程、工作佇列常駐）、看板進度篩選與勾選後才出現的批次列；渲染為主要動作，YouTube 上傳收進選單
- [x] U2 前端共用檔案兩套相同，品牌差異集中在 `index.html` 與 `brand.css`；`tests/test_web_ui.py` 檢查標記／腳本／樣式一致
- [x] U3 修正：背景更新會蓋掉填寫中的系列設定與匯入欄位、對話框按 Esc 會重複上次的「確定」、排程對話框按 Enter 會清除排程

## 從 Story Studio 移植的改進（待 PO 確認後再做）
> 2026-12-20 Story Studio 盤點時發現 Luna 也有相同的結構性問題（見 Stories/docs/HANDOFF_2026-12-20.md）。
- [x] L1 上架資料包（原名「一鍵上架小幫手」，= Story Studio P1，不使用 YouTube API；`publish_pack.py`）：Metadata 視窗把算好的標題、說明（含 `{chapters}`）、標籤直接顯示成值
      （現在放在灰色 placeholder 裡不好複製）並附「📋 複製」按鈕；定位 MP4 與 1280×720 `.jpg` 縮圖、開啟 YouTube Studio、
      手動填入／清除已上架的 YouTube 網址。
- [ ] L2 HTTP 錯誤可觀測性（= Story Studio P2）：`server.py` 的 `log_message` 現在整個 `pass`，改成只靜音 2xx/3xx，
      `>= 400` 與例外印出方法、路徑、狀態碼到 stderr。

## 暫緩（On Hold — 未經 PO 指示不啟動）
- [ ] L3 YouTube API 自動上傳、品牌頻道 OAuth 與頻道防呆 — BLOCKED（PO 決議暫緩，2026-12-20）。若重啟需先處理：
      主看板顯示連結頻道與上傳前確認；Luna（`~/.config/luna_studio/quota.json`）與 Story Studio 的配額各自計數，
      共用同一個 GCP 專案時同一天兩邊都上傳會撞到約 6 支／天的上限。

## Sprint log
(每個 sprint 結束時記錄：完成項目、測試數、遺留問題)

- 2026-12-18 session 1: S1-1..S1-5, S2-1..S2-3 done, 90 tests green (incl. real-ffmpeg integration).
  Re-ordered: board/state logic (S2-1/2) done before the HTTP server so S1-6 is built once on the final model.
  Next: S1-6 server + S2-4 UI together.
- 2026-12-18 session 1 (cont.): Sprints 1–3 done, all tests green. UI verified with headless Chrome on real
  folder backup/260911 (read-only). Service layer (service.py) is shared by HTTP and the future CLI.
  Next: Sprint 4 (scripts scanner → NotebookLM tab → Downloads importer).
- Sprint 4 done. Finding from real data: script H1 is sometimes the series name with the episode in an
  `## EPxx` H2 — parser handles all 3 layouts (tests use real examples). Next: Sprint 5 YouTube.
- Sprint 5 done (YouTube backend tested with fake backend via DIP; real OAuth/upload not yet exercised —
  needs the user's client_secret.json). Refactor: service split into LibraryMixin / PublishingMixin.
  S6-1 README done. Next: S6-2 smoke test, S6-3 review, then Sprint 7 (CLI + narration providers).
- S6-2 + Sprint 7 done: CLI with JSON/exit codes, narration providers (notebooklm manual, command:<name>
  generic TTS CLI), `daily` pipeline. S6-3 code review running. Next: apply review fixes, then Sprint 8
  (story-bible skill) — needs PO input on bible location/format before starting.
- S6-3 done: /code-review medium found 12 issues (11 important, 1 security nit); all fixed TDD-style with one
  regression test each (tests/test_review_fixes.py). 192 tests green.
  BLOCKED: Sprint 8 waits for the PO's answer on where the world bible lives. Scheduled sessions should NOT
  start S8 without that answer; do only small hardening tasks or report status.
- Sprint 8 done (PO: bible = existing PROJECT_MEMORY.md + 世界觀 folders). New `bible` module/CLI (index,
  `--check`, `--log` canon log), skill `.claude/skills/story-bible/`, `daily` accepts any script path inside
  scripts_dir, script-title parser fixed on all real episode layouts, narration tools evaluated.
  Next: Sprint 9. S9-1 and S9-2 may be done by scheduled sessions; S9-3 waits for the PO.
- 2026-12-18: `luna_studio/bible.py` ignores `_Archive*` and `舊版_*` archive subdirectories for Google Drive layout compatibility.
- 2026-12-18: agy session finished (story DB now the Google Drive layout, bisync live, bible ignores _Archive).
  Adopted the agy upgrade plan as Sprints 10–13. Next: S10-1.
- 2026-12-18: Sprint 10 complete (CI live on GitHub Actions, first runs green). Sprint 11 complete: clean narration
  text (「複製朗讀版」, `{plain_text_file}`), Gemini theme-song prompt + active episode, smart import, new season
  from the story DB. Next: Sprint 12 (S12-1 board shows script-only rows).
- 2026-12-18 (scheduled): Sprint 12 complete — board shows script-only episodes, `shared_assets/` (with a
  write/delete guard), loudness normalisation option. Next: Sprint 13 (S13-1 description from the script).

- 2026-12-18 (scheduled): Sprint 13 complete — {synopsis}/{cast}/{chapters}, batch schedule, daily upload quota
  guard (deferred_quota, exit 4), README for one Google Cloud project. All planned sprints are done; S9-3
  (Gemini TTS) stays blocked on the PO's choice of TTS tool and API key.
- 2026-12-19: B1 — tab 1 switches series (picker + reload on work-folder change).
- 2026-12-19: B2 — story-script folder picker (no more typing paths).
- 2026-12-20: B3 keep-alive POST fix, B4 account picker (found while Story Studio did its first real YouTube
  link). PO put YouTube API auto-upload on hold; L1/L2 ported from Story Studio as candidates. 358 tests green.
- 2026-12-22: UI 改版 U1–U3（兩套同步）。365 tests green.
- 2026-12-22: 上架資料包完成（兩套同步）：整理影片／縮圖／文字到 `上架資料包/<集名>/` 並打開資料夾、複製欄位、手動記錄網址。
