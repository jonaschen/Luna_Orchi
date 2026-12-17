# Luna Studio 🎙️

把「故事稿 → NotebookLM 語音＋圖片 →（選擇性）Gemini 主題曲 → MP4 → YouTube」流程中的重複步驟自動化的本機工具。
（前身是單檔的 `podcast_ui.py` Luna Podcast Video Studio，原始版本保存在 git 歷史 `cc59b63`。）

## 快速開始

```bash
sudo apt install ffmpeg          # 必要
./run.sh                         # 第一次會建立 .venv 並安裝 YouTube 套件，之後直接啟動
# 或不需要 YouTube 上傳時：python3 podcast_ui.py
```

開啟 <http://localhost:8080>。啟動時所在的資料夾就是「工作根目錄」，右上角可切換到底下任一子資料夾（例如一季一個資料夾）。

| 參數 | 說明 |
|---|---|
| `--dir PATH` | 工作根目錄（預設：目前資料夾） |
| `--port 8080` | 連接埠 |
| `--host 127.0.0.1` | 預設只允許本機連線；要讓區網其他裝置使用請設 `0.0.0.0`（舊版預設是開放的） |
| `--open` | 啟動後自動開啟瀏覽器 |

## 工作流程

1. **📝 稿件 → NotebookLM**：在「集數看板 → 系列設定」填入故事稿資料夾後，這裡列出每集稿件（自動辨識 EP 編號與集名）。
   可下載 .md、複製全文、一鍵複製套好集名的提示詞，並勾選「已送出」追蹤進度。
2. **📥 匯入下載**：NotebookLM／Gemini 下載的檔案（預設 `~/Downloads`，7 天內）會列在這裡。填集數與標題後匯入，
   自動改名為 `EP05 標題.m4a` 這種格式（不會覆蓋既有檔案）。
3. **🎬 集數看板**：每個旁白音檔一列，依集數自動配對同集圖片、主題曲（片頭／片尾），也可逐集手動指定。
   主題曲（預設 `.mp3`）另外列出，可單獨做成音樂影片。勾選後「渲染」「上傳」或「渲染並上傳」。
4. **⚙️ 設定**：影片輸出、片頭擷取秒數／淡出／音量、NotebookLM 提示詞範本、YouTube 預設值與帳號。

檔名辨識支援：`EP04 …`、`EP 16 …`、`Ep 8 — …`、`EP16_…`、`New Part2 EP05 …`、`Part_V_EP22_…`、`第七部_EP01_…`、`第3集 …`。

## YouTube 上傳設定（一次性）

1. 到 [Google Cloud Console](https://console.cloud.google.com/) 建立專案，啟用 **YouTube Data API v3**。
2. 設定 **OAuth 同意畫面**（外部、測試中即可），把自己的 Google 帳號加入測試使用者。
3. **憑證 → 建立 OAuth 用戶端 ID → 電腦版應用程式**，下載 JSON。
4. Luna Studio「設定 → YouTube 帳號」選擇該 JSON，按「連結 YouTube 帳號」並在瀏覽器完成授權。

須知：

- 未通過 Google 稽核的 API 專案，上傳的影片會被 YouTube **鎖定為私人**，需在 YouTube Studio 手動改公開（工具預設就是私人上傳）。
- 每日配額 10,000 單位，一次上傳約 1,600 單位 → **每天約 6 支**。
- 「測試中」的授權約 7 天過期，到期重新按連結即可。
- 若影片主要觀眾是兒童，依 COPPA 必須在設定勾選「為兒童打造」。
- 自訂縮圖需要頻道已完成電話驗證；失敗時影片仍會上傳，只會顯示警告。

## 資料存放位置

| 內容 | 位置 |
|---|---|
| 全域設定、OAuth 用戶端與授權、縮圖快取 | `~/.config/luna_studio/`（權限 600，不在 repo 內） |
| 每個資料夾的配對、系列設定、上傳紀錄 | 該資料夾內的 `.luna_studio.json` |

## 開發

```bash
python3 -m unittest discover -s tests -v     # 全部測試（含真的跑 ffmpeg 的整合測試）
```

- 架構：`naming`／`render`／`board`／`metadata` 是純邏輯（無 I/O，完整單元測試）；
  `service`（＋`library`、`publishing` mixin）是共用的使用案例層；`server.py` 只是 HTTP 轉接。
- 工作協議、TDD／SOLID 規則與 Scrum 待辦清單：見 [CLAUDE.md](CLAUDE.md) 與 [docs/BACKLOG.md](docs/BACKLOG.md)。
- 本 repo 是公開的：`.gitignore` 採白名單，故事稿、媒體、金鑰一律不進版控。
