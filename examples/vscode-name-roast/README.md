# 範例：函式命名銳評（VS Code 擴充套件＋Webview）

在 C++ 裡挑一個函式按右鍵，旁邊就開出一個面板：LLM 銳評這個函式名稱取得好不好、為什麼。
接著換你取名：程式邊打字邊檢查，送出後 AI 用同一把尺替你的名字打分，再對照它的建議，一鍵改名。

這個範例示範 VS Code 入口可以怎麼做：

- **Webview 面板**：用 `createWebviewPanel` 開在編輯器旁邊，面板和擴充套件用 `postMessage` 溝通。
- **規範三**：LLM 只回固定格式的 JSON；程式先檢查它建議的名字（合法識別字、不撞名、命名風格一致），不合格就帶著錯誤重試。
- **規範二**：可以從資料包抽一份真實的 C++ 提交來評。
- **先交出自己的想法**：AI 的建議要等你自己取過名字（或主動跳過）才看得到；分數揭曉有動畫，右上角可以關掉。

純 JavaScript＋Python 標準函式庫，不需要 `npm install`，也不需要編譯。

![函式命名銳評：60 秒上手](doc/cheatsheet.svg)

## 60 秒上手

只有第一次要做：在 starter kit 根目錄執行

```bash
cd examples/vscode-name-roast
mkdir -p .vscode && cp launch.json.example .vscode/launch.json
```

Windows 可以手動建立 `.vscode` 資料夾，再把 `launch.json.example` 複製成 `.vscode/launch.json`。

### 1. 打開資料夾，按 F5

用 VS Code 開啟 **`examples/vscode-name-roast` 這個資料夾**（不是 starter kit 根目錄），按 F5。
會開出一個「擴充套件開發主機」新視窗，並打開練習檔 `sample/roast-me.cpp`。

![步驟 1：打開資料夾，按 F5](doc/step-1-launch.svg)

不想每次按 F5，也可以打包成 .vsix 裝進平常用的 VS Code，見下方「打包成 .vsix」。

### 2. 在函式名稱上按右鍵

在新視窗裡，對 `solve` 按右鍵 →「**銳評這個函式名稱**」。

整段選取、只選名字、或把游標放在函式裡面也可以；`auto go = [&](...)` 這種具名 lambda 也能評。
第一次會在背景自動啟動後端（`python3 server.py`），不用另外開終端機。

![步驟 2：在函式名稱上按右鍵](doc/step-2-right-click.svg)

### 3. 看銳評

右邊開出面板：分數先像拉霸一樣跳動，落地時依分數放火焰、火花或彩帶，接著一句銳評一個字一個字打出來，最後是「光看名字會以為…」對照「讀完本體它其實…」和為什麼。被評的函式在編輯器裡會標上底色。

動畫播放中點一下面板或按任一鍵就直接看結果；不想要動畫，取消勾選面板右上角的「動畫」（會記在設定 `nameRoast.animations`）。

![步驟 3：右邊開出面板，看銳評](doc/step-3-panel.svg)

### 4. 換你取名，再對答案

AI 的建議先不給看。在「換你取名」打一個你覺得更好的名字：

- **邊打字，程式邊檢查**（不呼叫 AI）：不合法、撞名、和 `std::count` 這類名字衝突、命名風格不一致，都會馬上說。通過才能送出。
- **送出後，AI 用同一把尺評分**：顯示「原本 3 分 → 你的 8 分（+5）」、一句評語、優點和提示。提示只給方向，不會直接說出答案。進步很多會放彩帶。
- 不滿意就「換一個再試」，試過的名字和分數會留在面板上；想不到也可以直接看 AI 的建議。

最後按「套用我的名字」或 AI 建議旁的「套用到這個檔案」，會把這個檔案裡同名的識別字一起改掉（註解和字串不動），按 Ctrl+Z（macOS：Cmd+Z）可以復原。

![步驟 4：換你取名，再對答案](doc/step-4-rename.svg)

練習檔裡還有 `check`、`isPrime`、`f`、`gcd`、`go`，名字取得有好有壞，每個都評一次看看。

> **沒有 API key 也能跑完整個流程**，只是面板顯示的是 dry-run 範例。
> 要真的銳評：照根目錄 README 的「接上 LLM」設定 starter kit 根目錄的 `.env`，再回到原本的 VS Code 視窗按 Ctrl+Shift+F5（macOS：Cmd+Shift+F5）重新啟動擴充套件，後端會跟著重開。

## 打包成 .vsix，裝進平常用的 VS Code

不想每次都按 F5 開「擴充套件開發主機」，可以打包成 .vsix 安裝。在 starter kit 根目錄執行：

```bash
python3 examples/vscode-name-roast/make_vsix.py
# → examples/vscode-name-roast/ytp-name-roast-0.1.0.vsix
```

安裝：在 VS Code 的「擴充功能」面板按右上角「⋯」→「從 VSIX 安裝…」選這個檔案，或執行 `code --install-extension examples/vscode-name-roast/ytp-name-roast-0.1.0.vsix`。
要移除，就在「擴充功能」面板找到「YTP 範例：函式命名銳評」解除安裝。

- 打包只用 Python 標準函式庫，不需要 npm 或 vsce。.vsix 其實是一個 zip，裡面放了什麼寫在 `make_vsix.py` 的開頭。
- 裝好之後，擴充套件會被複製到 VS Code 自己的資料夾，碰不到 starter kit 的檔案，所以後端（`server.py` 和 `common/` 的三個檔案）和 10 題的小資料包會一起打包進去。電腦上還是要有 Python 3.10 以上。
- **API key 不會被打包。** 用 VS Code 開啟 starter kit 資料夾時，會自動讀根目錄的 `.env`；在其他資料夾使用時，在設定 `nameRoast.envFile` 填那份 `.env` 的路徑。都沒有就是 dry-run。
- 改了程式要重新打包、重新安裝。`.gitignore` 已經排除 `*.vsix`，打出來的檔案不會被 commit。

## 換一份程式碼：從資料包抽一份

在「擴充套件開發主機」視窗按 Ctrl+Shift+P（macOS：Cmd+Shift+P），執行「**YTP: 從資料包抽一份 C++ 提交來銳評**」。
會開一個新分頁放一份真實的 Codeforces 提交，並幫你選好一個函式，接著一樣按右鍵銳評。

開頭註解寫了題號（或檔名就是題號，例如 `CF1005B.cpp`）時，資料包裡的題目敘述會一起交給 LLM，建議的名字會更貼近題意。

## 背後發生什麼事

![背後發生什麼事](doc/flow.svg)

| 步驟 | 誰做 | 在哪裡 |
|---|---|---|
| 找出要評的函式、名字、簽名、呼叫處 | 程式（啟發式，不需要編譯器） | `server.py` 的 `find_functions`、`pick_target` |
| 銳評：分數、一句話、理由、建議的名字 | LLM，固定 JSON 格式 | `server.py` 的 `SYSTEM`、`SCHEMA`，透過 `common/llm.py` 的 `call_json` |
| 檢查 LLM 的輸出，不合格就帶著錯誤重試 | 程式 | `server.py` 的 `make_check`、`name_problem` |
| 換你取名：邊打字邊檢查 | 程式（不呼叫 LLM） | `server.py` 的 `check_name`（`POST /api/check-name`） |
| 換你取名：替你的名字打分 | LLM，固定 JSON 格式＋程式檢查 | `server.py` 的 `rate_name`、`make_rate_check`（`POST /api/rate-name`） |
| 顯示面板、改名 | VS Code | `extension.js`、`media/panel.js` |

程式檢查的項目：

- `name` 必須是你選的那個函式（模型沒有評錯對象）；`score` 是 1～10，7 分以下至少要給一個建議。
- 建議的名字要是合法的 C++ 識別字，不是關鍵字，也不是 `__` 開頭這類保留給編譯器的寫法。
- 不和檔案裡已經有的名字撞名，也不和 `<cmath>` 的 `y1`、`pow` 這類全域名字撞名；有 `using namespace std` 時，不和 `std::count` 這類名字撞名。
- 沿用這份程式的命名風格（camelCase 或 snake_case）。
- 你自己取的名字套用同一套規則；AI 替你的名字打分時，評語和提示不可以直接寫出新的名字（給方向，不給答案），寫了就擋下重試。
- 套用改名前，不管名字是誰取的，都再檢查一次。

想看重試和失敗畫面：在設定把 `nameRoast.simulate` 改成 `bad_json`（第一次故意回傳壞掉的格式）或 `timeout`（故意逾時），只在 dry-run 有效。

## 設定

在「擴充套件開發主機」視窗開啟設定（Ctrl+,，macOS：Cmd+,），搜尋 `nameRoast`。

| 設定 | 預設 | 用途 |
|---|---|---|
| `nameRoast.serverUrl` | `http://127.0.0.1:8791` | 後端網址；自動啟動時，埠號也跟著它 |
| `nameRoast.autoStartServer` | `true` | 找不到後端時自動啟動 `server.py` |
| `nameRoast.envFile` | 空白 | LLM 設定檔（starter kit 根目錄的 `.env`）的路徑；從 .vsix 安裝、又不是在 starter kit 資料夾裡用時才需要 |
| `nameRoast.pythonCommand` | 空白（Windows 用 `py`，其他系統用 `python3`） | 啟動後端用的 Python 指令 |
| `nameRoast.animations` | `true` | 分數揭曉的拉霸、彩帶、火焰、震動等動畫；面板右上角也能切換。沒有特別設定時，系統開了「減少動態效果」就預設關閉 |
| `nameRoast.simulate` | 空白 | 練習出錯處理：`bad_json`、`timeout` |

也可以自己開後端：在 starter kit 根目錄執行 `python3 examples/vscode-name-roast/server.py`。
埠號 8791 和 `server/app.py` 的 8787、`fusion-lab` 的 8790 錯開，可以同時開；要換的話在 `.env` 設定 `ROAST_PORT`，並同步修改 `nameRoast.serverUrl`。

## 檔案

| 檔案 | 用途 |
|---|---|
| `package.json` | 擴充套件資訊：指令、右鍵選單、設定項 |
| `extension.js` | 指令、自動啟動後端、Webview 面板、套用改名；`api()` 是唯一和後端溝通的地方 |
| `media/panel.js`、`media/panel.css` | 面板畫面與動畫（粒子特效是一張播完就拿掉的 canvas）；LLM 的輸出一律用 `textContent` 放進畫面，不用 `innerHTML` |
| `server.py` | 本機後端：找函式、呼叫 LLM、檢查輸出、從資料包抽提交 |
| `sample/roast-me.cpp` | 練習檔：六個名字取得有好有壞的函式 |
| `make_vsix.py` | 打包成 .vsix（只用 Python 標準函式庫） |
| `launch.json.example` | 按 F5 時的啟動設定（複製到 `.vscode/launch.json`） |
| `doc/` | 這份 README 的示意圖與圖卡（SVG） |

自動測試（不需要 API key）：在 starter kit 根目錄執行 `python -m unittest tests.test_name_roast`。

## 常見問題

- **右鍵選單沒有「銳評這個函式名稱」**：確認是在「擴充套件開發主機」視窗，而且右下角的語言是 C++。
- **面板顯示「後端沒有啟動成功」**：看「輸出」面板的「函式命名銳評」頻道。常見原因是 Python 指令不一樣（改 `nameRoast.pythonCommand`）或埠號被占用。
- **面板顯示「找不到函式」**：游標要放在函式裡或函式名稱上。巨集包起來的區塊（例如 `rep(i, n) { ... }`）和匿名 lambda 不算函式。
- **改了 `.env` 沒有生效**：回到原本的 VS Code 視窗按 Ctrl+Shift+F5（macOS：Cmd+Shift+F5）重新啟動，後端會跟著重開。後端是自己手動開的話，要自己重開。
- **動畫太吵、或電腦跑不動**：取消勾選面板右上角的「動畫」，之後都不會播。
- **改名改到不該改的地方**：套用只看名字，不分作用域（具名 lambda 例外，只改它所在的區塊）。按 Ctrl+Z（macOS：Cmd+Z）復原即可。

## 延伸

- 把每次「原本幾分 → 你取的幾分」存下來（例如 `context.globalState`），做成自己的命名進步紀錄。
- 改成評變數名稱，或評整份檔案的命名一致性。
- 用 `vscode.languages.registerCodeLensProvider` 在每個函式上方放一個「銳評」按鈕，連右鍵都不用。
- 有裝 C++ 語言伺服器（例如 clangd）時，改名可以改用 `vscode.executeDocumentRenameProvider`，依作用域改，也會改到其他檔案。
