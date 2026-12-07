# 設定與執行

## 第一次啟動

需求是 Python 3.9+ 與支援 Web Worker、串流 `fetch` 的瀏覽器，網頁不需 npm、建置工具或第三方 JavaScript。後端只用 Python 標準函式庫。

在本專案資料夾：

```bash
cp .env.example .env       # 已存在時直接編輯，避免覆蓋設定
python3 serve.py
```

開啟 <http://127.0.0.1:8790>。範本預設 `dry-run`，可看「古城夜巡」示範並在瀏覽器實跑評測；融合新題仍需即時呼叫 LLM。

`.env.example` 和 `.env` 都是以句點開頭的隱藏檔；macOS Finder 按 `⌘⇧.` 顯示。真正的 key 只填在 `.env`，此檔已由 repository 的 `.gitignore` 排除。

## 設定檔如何選擇

`serve.py` 在匯入 `common/config.py`、`common/llm.py` 之前選定設定檔：

1. 若系統已指定 `YTP_ENV_FILE`，使用該檔案。建議填絕對路徑，這是進階部署用途。
2. 否則，本專案有 `.env` 時使用它。
3. 否則，沿用 starter kit 根目錄的 `.env`，相容既有使用方式。

只載入一份檔案，不合併兩份 `.env`，也不會自動複製既有 key。**系統環境變數高於所選檔案**，即使該環境變數是空值也不被檔案覆寫；空值在取設定時會使用各設定的預設值。要換檔案內的值時，先確認終端機沒有留下同名環境變數。

相對 `DATAPACK` 以所選設定檔的資料夾為基準；執行指令的工作目錄不影響它。因此兩種啟動方式都可用：本資料夾內的 `python3 serve.py`，或 repo 根目錄的 `python3 examples/fusion-lab/serve.py`。

## OpenAI 與模型

在 [OpenAI Platform](https://platform.openai.com/api-keys) 建立 key，於本專案的 `.env` 設定：

```dotenv
LLM_PROVIDER=openai
OPENAI_API_KEY=填入你的金鑰
OPENAI_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-6.1-sol
FUSION_OPENAI_API=responses
```

`gpt-6.1-sol` 是模型 ID，沒有空格；是否可呼叫仍取決於帳號權限與額度。模型支援資訊見 [官方文件](https://developers.openai.com/api/docs/models/gpt-6.1-sol)。使用 Anthropic 時改 `LLM_PROVIDER=anthropic`、`ANTHROPIC_API_KEY` 與對應模型；該分支目前等待完整回覆後才回報用量。

## 設定清單

| 變數 | 預設／用途 |
| --- | --- |
| `LLM_PROVIDER` | `dry-run`；可選 `openai`、`anthropic` |
| `LLM_MODEL` | OpenAI 必填；範本提供 `gpt-6.1-sol`，Anthropic 未指定時使用共用工具預設模型 |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | 對應供應商的 key，僅供後端使用 |
| `OPENAI_BASE_URL` | 預設 `https://api.openai.com/v1`，須包含 API 的基底路徑 |
| `FUSION_OPENAI_API` | 預設 `auto`：模型名稱含 `codex` 走 `/responses`，其餘走 `/chat/completions`；可明確選 `responses` 或 `chat-completions`。本範本選 `responses` 以啟用串流 |
| `FUSION_PORT` | `8790`；只綁定 `127.0.0.1`，避免與主 server 的 8787 衝突 |
| `FUSION_LLM_TIMEOUT` | 單次上游請求的連線／讀取逾時秒數，預設 `600`；不是整個 pipeline 的總時間上限 |
| `FUSION_MODEL_QUICK` | 解構與新手試作者；空值沿用 `LLM_MODEL` |
| `FUSION_MODEL_COMPLEX` | 融合、驗證程式、高手試作者及修正；空值沿用 `LLM_MODEL` |
| `DATAPACK` | 範本為 `../../data/cf1000-v0.1`；小型開發資料可用 `../../data/sample-v0.1`；後端讀取其中的 `problems.jsonl` |
| `FUSION_PRICING_JSON` | 各模型 USD／百萬 token 的單價覆寫，格式如下 |
| `YTP_ENV_FILE` | 進階選用，於啟動前用環境變數指定設定檔，不能在已載入的 `.env` 內切換該檔案 |

```dotenv
FUSION_PRICING_JSON={"your-model":{"input":2,"cached_input":0.1,"cache_write":2.5,"output":10}}
```

`input`、`output` 必填且須為非負有限數字；快取價格省略時沿用輸入價格。若模型有相同規則的長上下文加價，可加 `long_context_threshold`：輸入超過門檻時，輸入費率乘 2、輸出乘 1.5。內建費率及估算限制見 [架構文件](architecture.md#用量與費用)。不要以自訂費率取代供應商帳單。

## 排查與驗證

設定修改後需重新啟動後端；等待現有工作完成再重啟，避免切斷正在執行的請求。頁面也需重新整理才能載入前端更新，尚未開始前就應先完成設定。

- `/api/health` 應回報模型與 `dry_run` 狀態；它不會呼叫付費 API，也不代表 key 已通過驗證。
- 401：確認 key；403／404：確認模型 ID、權限與基底 URL；429：確認額度或稍後再試。
- 沒有即時字元：先看 API 是否仍在推理，展開明細查看最近事件；後端心跳只證明本機連線仍正常。
- 費用待確認：查看是否尚未回報用量、模型費率未知、非標準服務等級或請求已被中斷；不代表免費。

從本專案資料夾執行整個 starter kit 的測試：

```bash
cd ../..
python3 -m unittest discover tests
```

測試以模擬 API 驗證契約，不使用真實 key。功能改動後也要在入口實際點選一次成功、一次失敗；出題演算法則另依 [驗證契約](problem-generation.md#驗證與交付) 檢查。
