---
name: story-bible
description: 讀取與維護故事世界聖經（故事資料庫_Story_Projects 內的 PROJECT_MEMORY.md 與各故事線的世界觀／大綱／正文），依聖經寫新一集故事稿，並交給 Luna Studio 的每日流程（旁白→渲染→上傳 YouTube）。當使用者要查設定、核對正典、寫下一集、或把新一集上架時使用。
---

# 故事世界聖經（story-bible）

世界聖經 **就是使用者既有的資料**（PO 決定）：

- `故事資料庫_Story_Projects/PROJECT_MEMORY.md`：總記憶庫（各故事線關係、現況、資料夾對照、正典紀錄）。
- 每條故事線資料夾內的 `01_世界觀與設定`（含「正典登記」類檔案）、`02_大綱…`、正文資料夾。
- `05_跨線合流與多維宇宙設定`：跨線、合流與多宇宙設定。
- `00_第二部雙視角寫作工作區…`：第二部雙視角對照大綱。

不要另建新的聖經檔；所有維護都回寫到上述既有檔案。

所有指令都在 Luna Studio 根目錄執行（`/home/jonas/gemini-home/Luna_Orchi`，即含 `luna_studio/` 的資料夾）。

## 1. 先取得索引（每次都做）

```bash
python3 -m luna_studio bible            # 摘要：各故事線最新集數與下一集
python3 -m luna_studio bible --json     # 完整索引（給你自己解析）
```

索引規則（`luna_studio/bible.py`）：

- `superseded_by` 不是 null 的故事線是**舊副本**（檔案全被另一條線涵蓋）→ 只讀它指向的那條。
- 每份文件有 `current`：同資料夾同名文件只有最新版本（`_v2` > 無版號、`v2.0` > `v1.2`）為 current；
  `(1)`、`(2)` 下載副本不是 current（除非沒有原檔）。**只讀 current 文件。**
- `drive-download-*` 資料夾與 zip 一律忽略。
- `parts[].next` 是該部的下一集編號；`.5` 為番外／間章（例：EP01.5），不影響下一集編號。
- PROJECT_MEMORY.md 與 README.md 內的連結仍指向舊路徑 `/home/jonas/Downloads/…`，請改用索引的實際路徑。

## 2. 讀聖經的順序

1. `PROJECT_MEMORY.md` 全文（故事線對照、現階段狀態、文末「Ⅳ. 正典更新紀錄」）。
2. 該故事線 `settings` 中 current 的文件：先讀「正典登記」類，再讀世界觀總集／擴充／補強、單字庫。
3. 該故事線 current 的大綱（版本最高的分集大綱、Review 與修訂建議）。
4. 牽涉其他故事線時：`05_跨線合流…` 的 current 文件與 `00_第二部雙視角…` 的對照表。
5. 該部最近 2 集正文：開頭的「篇章定位／時節／舞台／知情邊界」區塊、人物與地理導覽、
   結尾的「接續」行與 Continuity Notes。這是最可靠的現況（人數、日期、地點、誰知道什麼）。

回答設定問題時要引用檔名；資料之間有矛盾時，依序以「最新正文 > 正典登記 > 最新版大綱 > 世界觀總集」
為準，並把矛盾列給使用者決定，不要自行改寫。

## 3. 維護聖經（只追加、不破壞）

- **絕不**刪除、改名、覆寫使用者的既有檔案；舊版本與副本保持原狀。
- 每當新一集確立了新正典（新角色／地名／規則、人數或時間軸變化、關係轉折），用一行記入
  PROJECT_MEMORY.md 的正典紀錄（工具會自動建立段落、原子寫入並留 `.bak` 備份）：

  ```bash
  python3 -m luna_studio bible --log "一句話摘要" --line 故事線名 --source 相對路徑/EPxx_….md
  ```

- 需要修改設定檔本文（例如補正典登記表、更新「現階段狀態」）時：先把擬修改的段落與理由給使用者看，
  取得同意後才寫入；優先在檔案末尾追加帶日期的小節，而不是改動原文。
- PROJECT_MEMORY.md 的「現階段狀態」與「重點工作」在每完成一集後提議更新（經同意）。

## 4. 寫新一集

1. **確認範圍**（用 `bible` 摘要，再問使用者確認）：故事線、第幾部、集數（預設 `parts[].next`；
   `.5` 間章要使用者明說）、這一集在 current 大綱裡對應的段落。大綱沒寫到的集數，先提出 2–3 個
   方向讓使用者選，不要自行決定主線走向。
2. **讀聖經**（第 2 節）。另外完整讀該部「最新一集」，作為格式與語氣的範本。
3. **列連續性清單**給自己（必要時給使用者看）：本集開始時的季節／日數、地點、在場角色、
   數量帳（族群人數、存糧等）、各視角角色「知道什麼、不知道什麼」、上一集結尾的「接續」承諾。
4. **照該故事線最新一集的格式寫**：
   - 語言跟最新一集相同（中文線寫中文、英文線寫英文），篇幅與最新幾集相當。
   - 第一個標題（H1 或 H2）**必須含集數**，例如 `# 《系列名》第二部・線名 EP11` 接 `## 本集標題`，
     或 `# EP11 — 本集標題`；Luna Studio 靠它取得 YouTube 標題。
   - 開頭的定位區塊（篇章定位／時節／舞台／知情邊界或該線慣用的欄位）、人物與地理導覽、
     編號小節、結尾的「（EPxx 完——接續…）」行，以及該線有的話的 Continuity Notes。
   - 這是要給 NotebookLM 朗讀成音檔的稿子：句子要能直接唸出來，避免表格以外的複雜排版塞進正文。
5. **存檔**：放在該故事線（非舊副本）當部的正文資料夾，檔名沿用該資料夾慣例，且**檔名要含集數**，
   例如 `EP11_線名_標題.md`、`Ep05_English_Title.md`。不要覆寫既有檔案。
6. **檢查**（必須通過才算完成）：

   ```bash
   python3 -m luna_studio bible --check 故事資料庫_Story_Projects/…/EP11_….md
   ```

   退出碼 0 才算可用；錯誤（檔名或標題缺集數、與既有集數重複、寫在舊副本）一定要修正，
   「跳號」提醒要跟使用者確認。
7. **自我審稿**：逐條對照第 3 步的連續性清單與正典登記，把發現的問題修好；再把本集新增的正典
   用 `bible --log` 記下（每項一行，`--source` 指向新稿）。
8. 向使用者回報：檔案路徑、標題、字數、新增正典摘要、需要使用者決定的地方。

## 5. 交給 Luna Studio 上架（每日一集）

前提：新稿已通過 `bible --check`。所有上傳預設**私人**；排程公開用 `--publish-at`。
未經使用者明確同意，不得用 `--privacy public`。

1. **找對應的工作資料夾**（放音檔、圖片、影片的季資料夾）：

   ```bash
   python3 -m luna_studio folders --json
   python3 -m luna_studio folder --workdir <資料夾> --json    # 看 series_name、scripts_dir、narration_provider
   ```

   找 `scripts_dir` 指向這條故事線這一部正文資料夾的那個工作資料夾。找不到就問使用者用哪個，
   經同意後設定（路徑相對於 Luna Studio 根目錄；指到「這一部」的正文資料夾，避免不同部的集數混在一起）：

   ```bash
   python3 -m luna_studio folder --workdir <資料夾> --set "scripts_dir=故事資料庫_Story_Projects/<故事線>/<正文資料夾>"
   ```

2. **執行每日流程**：

   ```bash
   python3 -m luna_studio daily --workdir <資料夾> 故事資料庫_Story_Projects/…/EP11_….md \
       [--publish-at 2026-12-20T20:00:00+08:00] --json
   ```

   依退出碼處理：
   - `0`：`published`（回報 `url`，提醒是私人／排程狀態）或 `already_published`（不要重傳）。
   - `3`：`needs_narration`——旁白要用 NotebookLM 手動產生。告訴使用者：
     在 Luna Studio 網頁（`./run.sh`）「1. 稿件 → NotebookLM」複製稿件與提示詞送進 NotebookLM，
     產生語音摘要（與圖片），下載到 ~/Downloads；然後執行
     `python3 -m luna_studio import --workdir <資料夾> --json` 檢查、
     `python3 -m luna_studio import --workdir <資料夾> --file "<下載檔名>" --label EP11` 匯入，
     再重跑同一個 `daily` 指令。
   - `1`：渲染或上傳失敗——把 `errors` 原文給使用者；常見原因是缺封面圖（`default_image`）、
     YouTube 尚未授權（網頁「YouTube」分頁連結帳號）或配額用完。
   - `2`：輸入錯誤（找不到稿件、稿件不在 `scripts_dir` 內、設定值不合法）——修正後重跑。
3. 若系列設定了自動產生旁白（`narration_provider` 為 `command:…`，見 `python3 -m luna_studio providers`），
   `daily` 會一路做完旁白→渲染→上傳，不需要第 2 步的手動旁白。
4. 上架後回報：集數、標題、影片網址、隱私／排程時間；並提議更新 PROJECT_MEMORY.md 的現階段狀態。
