# 架構與設計理由

## 執行邊界

```mermaid
flowchart LR
  UI[瀏覽器 index.html] -->|HTTP 8790| API[serve.py]
  API --> CFG[專案 .env／common config]
  API -->|即時請求| LLM[LLM API]
  LLM -->|串流與最終 usage| API
  API -->|NDJSON| UI
  API --> DATA[主辦資料包 problems.jsonl]
  UI --> WORKER[Web Worker：JS 評測]
  UI --> ZIP[tmt 題目套件 zip]
```

這是自成一個 Web 入口的示範，後端在 8790，並不經過 starter kit 主 server 的 8787。它沿用共用 Python 工具；範例採較多瀏覽器邏輯，是為了讓整個展示不用前端建置工具。若要改成主辦指定的 Chrome／VS Code 入口，應把需要共用的出題與驗證邏輯移往 Python 後端，讓各入口只負責介面。

| 邊界 | 責任與理由 |
| --- | --- |
| `serve.py` | 保管 key、選模型、限制網頁來源、讀資料包與代理 LLM；API key 不送進瀏覽器 |
| `index.html` | 題目選取、融合提示、輸出解析、流程協調、難度估算與匯出；保留單檔、無外部 JS 套件的使用方式 |
| Web Worker | 執行生成的 JS 標準解、暴力解與產生器，方便終止逾時測試；不是用來證明生成的程式完全可信 |
| `../../common/` | 共用設定、HTTP 呼叫與 LLM 錯誤；主 starter kit 的新功能仍依指南使用 `call_json` 與 `cpkit` |
| `../../data/` | 原始比賽資料唯讀使用，避免評審抽測時來源被改寫 |

## 七步與平行工作

1. 解構：必要時從 A、B 題取得故事元素、技術核心。
2. 融合：依故事／技術比例輸出固定 JSON 題目。
3. 插圖：輸出 SVG，再由白名單清理；失敗時使用程式生成封面。
4. 驗證程式：產生 JS 標準解、暴力解、測資產生器。
5. 試作評測：跑範例、對拍、最大資料，評測虛擬試作者的解答。
6. 難度判定：結合啟發式特徵、LLM 驗題者與虛擬試作結果。
7. tmt 套件：翻譯為 C++ 解、Python 產生器／驗證器與 recipe，連同題敘和出題證據匯出。

融合完成後，插圖、三位試作者、驗題評分和驗證程式都可開始排隊。前端最多同時執行兩次 LLM 呼叫，依優先序處理；因此某步仍顯示等待時，其背景呼叫可能已在進行，卡片與明細會另外顯示。這是**呼叫併發上限**，不代表兩個模型，也不保證供應商內部同時處理。

## 為什麼要串流

原本後端等完整 JSON 回來才回應，前端的秒數雖增加，卻無法分辨等待和生成。現在 `POST /api/llm` 加 `stream: true` 時，透過 `fetch` 讀取 NDJSON；不使用 `EventSource`，因為呼叫需要 POST 提示內容。

OpenAI Responses API 使用原生 SSE：`response.created`／`in_progress` 表示已受理，reasoning item 表示模型正在推理，`output_text.delta` 累計接收文字。`completed`／`incomplete`／`failed` 的 usage 會在終結前送給頁面。這些是可觀察事件，不是模型的內部思考內容或完成百分比。格式以 [官方串流文件](https://developers.openai.com/api/docs/guides/streaming-responses) 為依據。

後端以背景執行緒讀取上游，HTTP 執行緒從佇列轉送；沒有新事件時每兩秒送一個 heartbeat。它只表示本機後端仍可連線，不是供應商的新進度。前端另外記錄最近一次 API 事件時間，避免把心跳當成模型正在生成的證據。

未要求串流的舊客戶端仍拿到 `{"text":"..."}`；舊後端忽略 `stream` 時，前端也能讀取原本 JSON，並提示尚未啟用用量資訊，不會為了重試串流偷偷再呼叫一次 API。

## 用量與費用

價格只以供應商的 usage 回報計算，沒有 token 回報時顯示待確認，不用字元數冒充 token。輸出 token 已包含推理，不能再加一次 reasoning token。

```text
一般輸入 = input_tokens - cached_tokens - cache_write_tokens
估算 USD =（一般輸入 × 輸入單價
          + 快取讀取 × 快取讀取單價
          + 快取寫入 × 快取寫入單價
          + output_tokens × 輸出單價）÷ 1,000,000
```

內建 `gpt-6.1-sol` 的標準費率以 [官方模型文件](https://developers.openai.com/api/docs/models/gpt-6.1-sol) 為準，2026-12-08 查核：輸入／快取讀／快取寫／輸出分別是 USD 2／0.1／2.5／10 每百萬 token。輸入超過 272K 時，輸入各費率乘 2、輸出乘 1.5。其他模型可用 `FUSION_PRICING_JSON` 指定費率。

官方費率不套用到第三方相容端點。未知費率、非標準服務等級、12 小時快取寫入或沒有 usage 時保持待確認；稅費、地區加價、帳戶優惠等也不屬於此估算。最終金額以供應商帳單為準。

本次出題總計包含失敗後已有 usage 的呼叫與單步重試；新一輪出題另開一組，本頁總計與逐次明細仍保留舊組。統計只在頁面記憶體，重新整理會清除，並非持久的帳務紀錄。

## 失敗、取消與驗證界線

- 串流提前結束、回覆截斷或拒絕時，不把部分文字交給下一步當成完整題目；若有 usage，仍保留花費。
- 排隊中按停止，會移除等待票，不再送出那些請求；已送出的請求盡力中斷本機連線，但無法保證供應商立即停止計費。沒有最後 usage 時，保留待確認。
- 每一步有各自的狀態與重試入口；失敗不會自動無限重送付費請求。
- 「步驟完成」表示該函式完成，不保證所有評測為 AC。目前流程仍可能提供帶有驗證失敗證據的套件；作者應檢查評測結果，再進行本機 C++ 驗證。
- `checkSpec` 目前只檢查必要題敘欄位與非空範例，完整出題契約還需要作者與程式驗證，詳見 [出題文件](problem-generation.md)。
