# 範例：雙題融合出題器

選兩道來源題，調整「故事」與「技術」各取多少，由 LLM 熔成一道新題；瀏覽器當場做範例檢查、對拍與虛擬試作，判定簡單／中等／困難，最後輸出 [tmt-cli](https://github.com/Task-Management-Tools/tmt-cli) 出題套件（含 `doc/`）。

這是一個**完整做出來的作品範例**，屬於方向 3（創意新題），給各隊參考「一個作品可以做到多完整」。它和 starter kit 其他部分互不相依：整個資料夾刪掉也不影響其他東西。

## 怎麼跑

在 starter kit 根目錄：

```bash
python examples/fusion-lab/serve.py      # → 用瀏覽器開啟 http://127.0.0.1:8790
```

- **沒有 API key 也能開**：可以看示範題「古城夜巡」的題目、題解、難度分析，試作評測會在你的瀏覽器裡實跑；只是不能融合新題。
- **要融合新題**：照根目錄 README 的「接上 LLM」設定 `.env`（`LLM_PROVIDER`、金鑰），重新啟動 `serve.py`。右上角會顯示「本機後端 · 模型名稱」。
- **資料包**：`serve.py` 會把 `.env` 的 `DATAPACK`（預設 `data/cf1000-v0.1`）送給頁面，左側「題目來源」的資料集選單會多一個「資料包 cf1000-v0.1（1000 題）」。
- 埠號 8790 和 `server/app.py` 的 8787 錯開，兩個可以同時開。

一次融合約 5–8 次 LLM 呼叫，通常 3–6 分鐘。

### 選填設定（寫在同一個 `.env`）

| 變數 | 用途 |
|---|---|
| `FUSION_PORT` | 埠號，預設 8790 |
| `FUSION_MODEL_QUICK` | 解構步驟與「新手」試作者用的模型；預設同 `LLM_MODEL` |
| `FUSION_MODEL_COMPLEX` | 融合、寫驗證程式與「高手」試作者用的模型；預設同 `LLM_MODEL` |
| `FUSION_LLM_TIMEOUT` | 單次呼叫逾時秒數，預設 600 |

三種試作者用同一個模型時，難度判定裡「試作者通過情況」的鑑別度會變低；有不同等級的模型可用的話，建議分開設。

### 不透過 serve.py

`index.html` 是單一檔案，直接用瀏覽器開也能用：在右上角「LLM 設定」選 Anthropic API 或 OpenAI 相容 API，金鑰只存在分頁記憶體。這種做法金鑰會經過瀏覽器，**不符合 starter kit「API key 只放 `.env`」的原則**，只適合自己試玩；當作比賽作品請用 `serve.py`。

## 檔案

| 檔案 | 用途 |
|---|---|
| `index.html` | 整個前端：題目來源、熔合盤、七步出題流程、Web Worker 評測、難度判定、tmt 套件匯出（約 200 KB，無外部 JS 套件） |
| `serve.py` | 本機後端（只用標準函式庫）：提供頁面、`POST /api/llm` 轉給 `.env` 的 LLM、`GET /api/datapack` 送出資料包 |

## 頁面做了什麼

| 區塊 | 內容 |
|---|---|
| 題目來源 | 內建 18 題精選、starter kit 資料包，或匯入 JSON／JSONL／CSV（Codeforces API、CodeContests、TACO、APPS、LeetCode 匯出都吃），也能手動新增 |
| 熔合盤 | 二維座標：x 軸故事 A→B、y 軸技術 A→B；另有目標難度、虛擬試作者開關、額外要求 |
| 出題流程 | 解構 → 融合 → 插圖 → 驗證程式 → 試作評測 → 難度判定 → tmt 套件，每步可單獨重試 |
| 試作評測 | Web Worker 執行：範例檢查、sol 與 brute 對拍 30+ 筆、最大測資計時、三位虛擬試作者（LLM 扮演新手／中階／高手）用同一批測資評測 |
| 難度判定 | 啟發式特徵（0.3）＋ LLM 驗題者（0.4）＋ 試作者最低通過等級（0.3），換算 Codeforces rating；< 1400 簡單、< 2000 中等 |
| 匯出 | `problem.yaml`、`recipe`、`verdicts.yaml`、`generator/`、`validator/`、`solutions/`（sol、brute、錯解）、`statement/`、`doc/` |

## 和三條規範的對應

- **規範一（入口格式）**：Web 應用程式。和 `shells/web-app` 不同，這個範例把大部分邏輯放在瀏覽器裡（評測用 Web Worker 跑 JS），後端只負責 LLM 與資料包；兩種分工都可以，選適合自己作品的。
- **規範二（資料包）**：`serve.py` 自動載入 `DATAPACK`，資料包的題目可以直接當作 A、B 來源題。
- **規範三（LLM 固定格式＋程式驗證）**：每一步都要求固定的 JSON 或程式碼區塊，由程式檢查欄位；LLM 寫的標準解、暴力解、產生器先在瀏覽器對拍，通過才往下走。

## 已驗證與限制

- 示範題「古城夜巡」（山徑補給站的二分搜 × 古城迷宮的 BFS）：範例 3/3、對拍 34/34；試作者新手 WA、中階 TLE、高手 AC；判定中等約 1750。頁面匯出的 zip 用 tmt-cli 實跑，CMS 與 ICPC 兩種慣例下 `tmt gen` 全部 OK、`tmt verify` 0 error。
- C++ 解是從已對拍的 JS 解翻譯而來，瀏覽器跑不了 C++，要靠本機 `tmt verify` 把關（需要 Python 3.10+、pyyaml、GNU Make 與 C++ 編譯器）。
- 虛擬試作者是 LLM 扮演，只能近似人類解題率；瀏覽器內的時間是 JavaScript 的時間，僅供參考。
- 頁面用 Google Fonts，離線時會改用系統字型，功能不受影響。
