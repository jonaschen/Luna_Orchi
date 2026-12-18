# 旁白產生方式評估（S8-4）

Luna Studio 的旁白由「provider」產生（`luna_studio/narration.py`，S7-2）。換工具不需要改渲染或上傳程式：
新增一個 provider 設定，在系列設定選它即可。本文件比較候選工具，並說明怎麼接上。

> 調查日期：2026-12-18。Gemini TTS 仍是 Preview，模型名稱與參數會變動，接之前請再查官方文件。

## 候選方案

| 方案 | 輸出 | 自動化 | 適合 | 主要限制 |
|---|---|---|---|---|
| **NotebookLM（現行，`notebooklm`）** | 雙主持人「語音摘要」+ 可另產圖片 | 半自動：送稿、下載、匯入 | 現有節目風格（討論／導讀） | 不是逐字朗讀；每集要手動操作；消費版沒有公開 API |
| **Gemini API TTS**（`gemini-*-tts` 模型） | 逐字朗讀，單人或最多 2 位說話者，可用文字指示語氣 | 全自動（API key） | 照稿逐字朗讀故事本文、雙角色對話 | Preview；說話者上限 2；長稿要分段再串接；計費依 token |
| **Google Cloud Text-to-Speech（Gemini-TTS／一般聲音）** | 逐字朗讀，單人或多人 | 全自動（GCP 專案、服務帳號） | 需要穩定 SLA、配額管理 | 需要開 GCP 計費；設定較繁 |
| **NotebookLM Enterprise API**（`audioOverviews.create`）／**Podcast API** | 與 NotebookLM 同風格的語音摘要（Podcast API 輸出 MP3） | 全自動 | 想保留 NotebookLM 風格又要自動化 | 需要 Google Cloud 專案與 Enterprise／Podcast API 權限；需確認費用與開放狀態 |
| 本機／其他 TTS CLI（如開源模型、`edge-tts` 類工具） | 逐字朗讀 | 全自動 | 試驗、零成本 | 中文自然度與授權條款需個別確認 |

## 建議的試用順序

1. **保持 NotebookLM 為預設**：它產生的是「節目」而不是朗讀，觀眾目前熟悉的就是這個形式。
2. **先用 Gemini API TTS 試做一集逐字朗讀版**（同一份稿件，比較聽感與成本）。它最容易接：
   一支小腳本讀稿 → 分段呼叫 API → 用 ffmpeg 串成 `.m4a`。
3. 若想要 NotebookLM 風格又全自動，再評估 **NotebookLM Enterprise／Podcast API**（需要 GCP 專案）。

## 怎麼接上（不改程式碼）

在 `~/.config/luna_studio/settings.json` 的 `narration_commands` 加一項；`argv` 是字串陣列（不經 shell），
必須含 `{output}`。可用的替換值：`{script}`（稿件路徑）、`{text_file}`（稿件文字暫存檔）、`{output}`、
`{title}`、`{ep}`、`{series}`。

```json
"narration_commands": {
  "gemini_tts": {
    "name": "Gemini TTS 逐字朗讀",
    "argv": ["/path/to/gemini_tts.py", "--in", "{text_file}", "--out", "{output}", "--title", "{title}"],
    "ext": ".m4a",
    "timeout": 3600
  }
}
```

然後：`python3 -m luna_studio providers` 會列出 `command:gemini_tts`；在系列設定把「旁白產生方式」改成它
（或 `daily --provider command:gemini_tts`）。腳本的約定：寫出 `{output}` 指定的檔案、成功時退出碼 0；
失敗時把原因印到 stderr（Luna Studio 會顯示最後幾行）。API key 放在環境變數，**不要**寫進設定檔或 repo。

## 已知缺口（列入 Sprint 9）

- 稿件是 Markdown：標題、表格、`>` 定位區塊、`---` 會被 TTS 唸出來。需要一個「朗讀用純文字」轉換
  （去掉 Markdown 記號、可選擇略過開篇導覽區），以新的替換值提供給所有 TTS 工具。
- `EP01.5` 間章與 `EP01` 在看板上是同一個集數鍵，兩者的音檔／影片會互相干擾。

## 來源

- Gemini API — Speech generation (text-to-speech): https://ai.google.dev/gemini-api/docs/speech-generation
- Google Cloud — Gemini-TTS: https://docs.cloud.google.com/text-to-speech/docs/gemini-tts
- NotebookLM Enterprise — Manage audio overview (API): https://docs.cloud.google.com/gemini/enterprise/notebooklm-enterprise/docs/api-audio-overview
- NotebookLM Enterprise — Generate podcasts (API): https://docs.cloud.google.com/agentspace/notebooklm-enterprise/docs/podcast-api
