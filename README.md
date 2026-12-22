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

1. **準備稿件**：在「集數看板 → 系列設定」填入故事稿資料夾後，這裡列出每集稿件（自動辨識 EP 編號與集名）。
   可下載 .md、複製全文、一鍵複製套好集名的提示詞，並勾選「已送出」追蹤進度。
2. **匯入下載**：NotebookLM／Gemini 下載的檔案（預設 `~/Downloads`，7 天內）會列在這裡。填集數與標題後匯入，
   自動改名為 `EP05 標題.m4a` 這種格式（不會覆蓋既有檔案）。
3. **集數看板**：每個旁白音檔一列，依集數自動配對同集圖片、主題曲（片頭／片尾），也可逐集手動指定。
   主題曲（預設 `.mp3`）另外列出，可單獨做成音樂影片。勾選集數後，下方會出現批次列：渲染，或從「YouTube…」選單排程與上傳。
4. **上架資料包**：已渲染的集數按「上架」，會把影片、1280×720 縮圖與文字檔整理到 `上架資料包/<集名>/` 並打開資料夾。
   拖進 YouTube Studio、逐欄複製貼上，再把影片網址貼回來，看板就會標成「已上架」。不使用 YouTube API，也不用連結帳號。
5. **設定**：影片輸出、片頭擷取秒數／淡出／音量、NotebookLM 提示詞範本、YouTube 預設值與帳號。

檔名辨識支援：`EP04 …`、`EP 16 …`、`Ep 8 — …`、`EP16_…`、`New Part2 EP05 …`、`Part_V_EP22_…`、`第七部_EP01_…`、`第3集 …`。

## Google 帳號設定（一次性）：YouTube 與 Google Drive 共用一個專案

YouTube 上傳（Luna Studio）和故事資料庫同步（`./run.sh sync`，rclone）都用 Google OAuth。
建議兩者放在**同一個 Google Cloud 專案**，用自己的 OAuth 用戶端，不要用 rclone 內建的共用 client_id：
rclone 已提示共用 client_id 從 **2027-04-01** 起會被大幅限速。

1. 到 [Google Cloud Console](https://console.cloud.google.com/) 建立一個專案，啟用 **YouTube Data API v3** 與 **Google Drive API**。
2. **OAuth 同意畫面**：使用者類型選「外部」，加入自己的 Google 帳號，然後把發布狀態改成 **「實際運作中（In production）」**。
   - 停在「測試中（Testing）」時，Google 發的授權（refresh token）**7 天後就失效**，每週都得重新連結。
   - 改成實際運作中後，請**重新授權一次**，在「測試中」拿到的舊授權仍會在 7 天後過期。
   - 這個 app 沒有經過 Google 驗證，授權時會出現「Google 尚未驗證這個應用程式」，
     自己使用時按「進階 → 前往（不安全）」即可；未驗證的 app 最多 100 位使用者，個人使用不受影響。
3. **憑證 → 建立 OAuth 用戶端 ID → 電腦版應用程式**，下載 JSON（YouTube 和 rclone 可共用同一個用戶端）。
4. **YouTube**：Luna Studio「設定 → YouTube 帳號」選擇該 JSON，按「連結 YouTube 帳號」並在瀏覽器完成授權。
5. **rclone（Google Drive）**：執行 `rclone config` → 編輯 `gdrive` 遠端 → 填入同一個用戶端的
   `client_id` 與 `client_secret`，存檔後執行 `rclone config reconnect gdrive:` 重新授權，
   再用 `./run.sh sync --dry-run` 確認。
   詳見 rclone 文件〈[Making your own client_id](https://rclone.org/drive/#making-your-own-client-id)〉。

須知：

- **影片會被鎖定為私人**：2020-07-28 之後建立、且未通過 YouTube API 稽核（audit）的專案，用 API 上傳的影片一律限制為私人。
  要讓 API 上傳的影片公開，專案必須先通過稽核（[申請表](https://support.google.com/youtube/contact/yt_api_form)）。
  在那之前，排程公開（📅 排程選取／`publishAt`）**不會**讓影片公開。工具預設就是私人上傳。
- 每日配額 10,000 單位，一次上傳約 1,600 單位 → **每天約 6 支**。Luna Studio 預設每天最多上傳 5 支
  （設定 → YouTube「每日上傳上限」）。超過的會先渲染，等太平洋時間午夜配額重置後由伺服器自動上傳；
  `daily` 指令此時回傳 `deferred_quota`（結束碼 4）。
- 若影片主要觀眾是兒童，依 COPPA 必須在設定勾選「為兒童打造」。
- 自訂縮圖需要頻道已完成電話驗證；失敗時影片仍會上傳，只會顯示警告。

## 資料存放位置

| 內容 | 位置 |
|---|---|
| 全域設定、OAuth 用戶端與授權、縮圖快取、每日上傳紀錄（`quota.json`） | `~/.config/luna_studio/`（權限 600，不在 repo 內） |
| 每個資料夾的配對、系列設定、上傳紀錄 | 該資料夾內的 `.luna_studio.json` |

## 開發

```bash
python3 -m unittest discover -s tests -v     # 全部測試（含真的跑 ffmpeg 的整合測試）
```

- 架構：`naming`／`render`／`board`／`metadata` 是純邏輯（無 I/O，完整單元測試）；
  `service`（＋`library`、`publishing` mixin）是共用的使用案例層；`server.py` 只是 HTTP 轉接。
- 工作協議、TDD／SOLID 規則與 Scrum 待辦清單：見 [CLAUDE.md](CLAUDE.md) 與 [docs/BACKLOG.md](docs/BACKLOG.md)。
- 本 repo 是公開的：`.gitignore` 採白名單，故事稿、媒體、金鑰一律不進版控。
