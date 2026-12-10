# .env 要填什麼

.env 是一個純文字檔，一行一個 `欄位=值`，`#` 開頭是註解。只要填你用的那一家：

| 欄位 | 什麼時候要填 |
|---|---|
| `LLM_PROVIDER` | 一定要填：`anthropic` 或 `openai`（OpenAI 相容服務也填 `openai`） |
| `ANTHROPIC_API_KEY` | 用 `anthropic` 時必填 |
| `OPENAI_API_KEY` | 用 `openai` 時必填；本機的 Ollama 不用 |
| `LLM_MODEL` | 用 `openai` 時必填；`anthropic` 可以留空，用預設的模型 |
| `OPENAI_BASE_URL` | 不是 OpenAI 官方服務才要填，例如 `http://localhost:11434/v1` |

用 Anthropic 的例子：

```dotenv
LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=貼上你的 API key
```

用 OpenAI 的例子：

```dotenv
LLM_PROVIDER=openai
OPENAI_API_KEY=貼上你的 API key
LLM_MODEL=你的帳號可以用的模型 ID
```

## .env 放在哪裡

擴充套件依序找這三個地方，用找到的第一份：

1. 設定 `nameRoast.envFile` 指定的檔案
2. starter kit 根目錄的 `.env`（用 VS Code 開著 starter kit 裡的資料夾時）
3. 「設定 LLM」建立的擴充套件專用 `.env`（放在 VS Code 的使用者資料夾，在哪個專案都能用）

## 注意

- API key 只放在 .env：不要 commit、不要傳給別人。starter kit 的 `.gitignore` 已經排除 `.env`。
- 存檔後，擴充套件會自動重新啟動後端並測試連線，不用重新載入視窗。
