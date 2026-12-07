# 範例：雙題融合出題器

選兩道來源題，調整「故事」與「技術」各取多少，由 LLM 熔成一道新題；瀏覽器當場做範例檢查、對拍與虛擬試作，判定簡單／中等／困難，最後輸出 [tmt-cli](https://github.com/Task-Management-Tools/tmt-cli) 出題套件（含 `doc/`）。

這是一個**完整做出來的作品範例**，屬於方向 3（創意新題），給各隊參考「一個作品可以做到多完整」。以本資料夾為範例專案根目錄，設定範本、文件與出題技能都在這裡；執行仍會使用 starter kit 的 `../../common/` 與 `../../data/`。刪除此範例不影響其他入口，但單獨搬出此資料夾時需要一併處理共用模組與資料包路徑。

完整設定與設計理由見 [doc/](doc/README.md)；協助產生、驗證或修正題目時，先讀 [SKILL.md](SKILL.md)。

## 怎麼跑

從 starter kit 根目錄進入本專案：

```bash
cd examples/fusion-lab
cp .env.example .env                    # 只在還沒有 .env 時執行
python3 serve.py                        # → http://127.0.0.1:8790
```

- **沒有 API key 也能開**：可以看示範題「古城夜巡」的題目、題解、難度分析，試作評測會在你的瀏覽器裡實跑；只是不能融合新題。
- **要融合新題**：編輯這裡的 `.env`（`LLM_PROVIDER`、金鑰與模型），重新啟動 `serve.py`。右上角會顯示「本機後端 · 模型名稱」。
- **設定來源**：系統環境變數優先；有本專案的 `.env` 就只讀這份，沒有才沿用 starter kit 根目錄的 `.env`。不會合併兩份檔案或複製金鑰。舊的 `python3 examples/fusion-lab/serve.py` 啟動方式仍可用。
- **資料包**：`DATAPACK` 的相對路徑以實際載入的 `.env` 所在資料夾為準。本範本的 `../../data/cf1000-v0.1` 會載入 1000 題，出現在左側的資料集選單。
- 埠號 8790 和 `server/app.py` 的 8787 錯開，兩個可以同時開。

一次融合約 5–10 次 LLM 呼叫（含必要的來源解構與試作者，重試另計），耗時依模型與輸出長度而定，可能需要數分鐘。

### 用 OpenAI API key 呼叫 Codex 模型

後端已支援 Responses API（`/v1/responses`）；不用在瀏覽器填 API key，也不用安裝 OpenAI SDK。

1. 在 [OpenAI Platform](https://platform.openai.com/api-keys) 建立 API key。這裡使用的是 OpenAI API key，不是 Codex CLI 的登入憑證。
2. 在本資料夾還沒有 `.env` 才執行 `cp .env.example .env`，已有就直接編輯，填入：

   ```dotenv
   LLM_PROVIDER=openai
   OPENAI_API_KEY=填入你的_API_key
   OPENAI_BASE_URL=https://api.openai.com/v1
   LLM_MODEL=gpt-6.1-sol
   FUSION_OPENAI_API=responses
   ```

   請確認帳號有 `gpt-6.1-sol` 的使用權限，或換成可用的模型 ID；若已有 `FUSION_MODEL_QUICK`、`FUSION_MODEL_COMPLEX`，也要確認它們是此端點可用的模型，或先留空，讓所有步驟使用 `LLM_MODEL`。
   舊的 `gpt-5.3-codex` 只支援 Responses API，且目前官方已標為 deprecated；使用前請確認帳號可用性，見 [Codex 模型文件](https://developers.openai.com/api/docs/models/gpt-5.3-codex)。
3. 啟動（已在執行就先停止再重開）：

   ```bash
   python3 serve.py
   ```

4. 開啟 <http://127.0.0.1:8790>，確認右上角顯示「本機後端 · 你的模型名稱」。如果先前選了其他服務，在「LLM 設定」改選「本機後端（serve.py）」。選 A、B 兩道題，再開始融合。

可先開啟 <http://127.0.0.1:8790/api/health> 確認 `provider` 為 `openai`、`dry_run` 為 `false`，但這只代表後端讀到設定；實際融合才會驗證金鑰、模型權限與額度。金鑰只放在 `.env`，不要貼到頁面或提交到 Git。

常見錯誤：401 請檢查 key；403／404 請確認模型權限與 ID；429 請檢查 API 額度或稍後再試。調整 `.env` 後要重新啟動後端。

### 選填設定（寫在同一個 `.env`）

| 變數 | 用途 |
|---|---|
| `FUSION_PORT` | 埠號，預設 8790 |
| `FUSION_MODEL_QUICK` | 解構步驟與「新手」試作者用的模型；預設同 `LLM_MODEL` |
| `FUSION_MODEL_COMPLEX` | 融合、寫驗證程式與「高手」試作者用的模型；預設同 `LLM_MODEL` |
| `FUSION_LLM_TIMEOUT` | 單次呼叫逾時秒數，預設 600 |
| `FUSION_OPENAI_API` | `auto`（預設）依各步驟的模型名稱判斷，名稱含 `codex` 時走 Responses API，其他走 Chat Completions；也可指定 `responses` 或 `chat-completions` |
| `FUSION_PRICING_JSON` | 選填，各模型的美元／百萬 token 費率，格式見下方；可補充或覆寫內建費率 |

三種試作者用同一個模型時，難度判定裡「試作者通過情況」的鑑別度會變低；有不同等級的模型可用的話，建議分開設。

### 即時狀態、用量與費用

透過本機後端使用 OpenAI Responses API 時，頁面會接收串流，顯示排隊、等待 API、API 已受理、推理中、正在接收文字與收到的字元數。每張步驟卡也會顯示所屬呼叫的狀態，包含背景平行執行的三位試作者與難度驗題者。下方可展開逐次呼叫明細，查看模型、經過秒數、最近的 API 事件、後端連線、token 與費用。

- 進度條依七個步驟完成數計算，不推測模型的內部生成百分比；「推理中」只代表 API 回報的事件，不顯示內部推理內容。
- Token 只採 API 回報值，通常在完成或截斷時才取得；輸入含快取、輸出含推理，推理不重複計費。處理中、斷線或取消後未回報的用量保留「待確認」。
- 費用顯示**已回報用量的美元估算**，不是帳戶即時帳單。已失敗但有用量的呼叫照樣計入，單步重試累加；全新出題另計一組，並保留本頁所有呼叫的累計與明細。重新整理會清除統計。
- 內建 `gpt-6.1-sol` 的 [OpenAI 標準費率](https://developers.openai.com/api/docs/models/gpt-6.1-sol)（2026-12-08 查核）：輸入 $2、快取讀取 $0.1、快取寫入 $2.5、輸出 $10／百萬 token；輸入超過 272K 時套用長上下文倍率。未知模型、其他相容服務、非標準服務等級及 12 小時快取寫入不猜費用，會顯示待確認。
- 其他提供者目前以等待狀態搭配最後的用量回報呈現；若 API 沒有用量，維持待確認。舊後端仍可使用，但必須重新啟動 `serve.py` 才能啟用新串流功能；已送出的呼叫無法補回進度。

可在 `.env` 為各個模型補上費率（美元／百萬 token），例如：

```dotenv
FUSION_PRICING_JSON={"your-model":{"input":2,"cached_input":0.1,"cache_write":2.5,"output":10}}
```

`input`、`output` 必填；未填快取單價時採輸入單價估算。可選填 `long_context_threshold`，超過時輸入單價乘 2、輸出乘 1.5。更新設定後重新啟動後端；實際費用仍以供應商帳單為準。

### 不透過 serve.py

`index.html` 是單一檔案，直接用瀏覽器開也能用：在右上角「LLM 設定」選 Anthropic API 或 OpenAI 相容 API，金鑰只存在分頁記憶體。這種做法金鑰會經過瀏覽器，**不符合 starter kit「API key 只放 `.env`」的原則**，只適合自己試玩；當作比賽作品請用 `serve.py`。

## 檔案

| 檔案 | 用途 |
|---|---|
| `index.html` | 整個前端：題目來源、熔合盤、七步出題流程、Web Worker 評測、難度判定、tmt 套件匯出（約 200 KB，無外部 JS 套件） |
| `serve.py` | 本機後端（只用標準函式庫）：提供頁面、`POST /api/llm` 轉給 `.env` 的 LLM、`GET /api/datapack` 送出資料包 |
| `.env.example` | 本專案的設定範本；複製成同資料夾的 `.env` 後填寫 |
| `doc/` | 設定、架構、出題流程、輸出契約、驗證與設計理由 |
| `SKILL.md` | 給 AI 程式助理的出題與修正流程，按需要連到 `doc/` 的詳細規格 |

## 頁面做了什麼

| 區塊 | 內容 |
|---|---|
| 題目來源 | 內建 18 題精選、starter kit 資料包，或匯入 JSON／JSONL／CSV（Codeforces API、CodeContests、TACO、APPS、LeetCode 匯出都吃），也能手動新增 |
| 原題出處 | 內建題都標了對應的原題（Codeforces、CSES、AtCoder 等），分「同一題」與「同型」；資料包與 Codeforces 匯入會從題號自動帶出連結。出處會顯示在題卡、題目視窗與成果頁，並寫進匯出的 `doc/README.md`、`doc/fusion.md` |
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
