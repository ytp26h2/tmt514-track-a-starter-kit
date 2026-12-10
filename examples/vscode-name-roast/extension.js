// 函式命名銳評：VS Code 擴充套件範例（純 JavaScript，不需要 npm install、不需要編譯）。
//
//   選取 C++ 的一個函式 → 右鍵「銳評這個函式名稱」→ 旁邊開出 Webview 面板，顯示 LLM 的銳評。
//
// 分工和 starter kit 一樣：找函式、呼叫 LLM、檢查輸出都在 server.py（Python）；這裡只負責介面。
//   extension.js（這個檔案）  指令、啟動後端、開面板、轉送面板的請求、套用改名
//   media/panel.js、panel.css  面板裡的畫面與動畫；和這裡只用 postMessage 溝通（面板不直接連後端）
const vscode = require("vscode");
const cp = require("child_process");
const crypto = require("crypto");
const fs = require("fs");
const os = require("os");
const path = require("path");

let output; // 「輸出」面板的「函式命名銳評」頻道：後端的訊息會印在這裡
let panel; // 目前的 Webview 面板（只開一個，重複使用）
let panelReady = false;
let panelState; // 面板最新的狀態；面板還沒載入完成時先存著，等它說 ready 再送
let serverProc; // 擴充套件自己啟動的後端
let last; // 最近一次銳評：{ uri, version, request, result, applied }
let mark; // 被銳評的函式的底色

const cfg = () => vscode.workspace.getConfiguration("nameRoast");
const serverUrl = () => cfg().get("serverUrl", "http://127.0.0.1:8791").replace(/\/$/, "");

// ---------------------------------------------------------------------------
// 和後端溝通：唯一呼叫 fetch 的地方
// ---------------------------------------------------------------------------
async function api(pathname, body, timeoutMs = 180000) {
  const opt = { signal: AbortSignal.timeout(timeoutMs) };
  if (body !== undefined) {
    Object.assign(opt, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  }
  let res;
  try {
    res = await fetch(serverUrl() + pathname, opt);
  } catch (e) {
    if (e.name === "TimeoutError") throw new Error(`等了 ${Math.round(timeoutMs / 1000)} 秒還沒有回應，請再試一次。`);
    throw new Error(`連不到後端 ${serverUrl()}`);
  }
  const data = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

async function alive() {
  try {
    return (await api("/api/health", undefined, 1500)).service === "name-roast";
  } catch {
    return false;
  }
}

// 後端要讀哪一份 .env（LLM 設定與 API key）：
//   1. 設定 nameRoast.envFile
//   2. 在 starter kit 裡按 F5 跑：不用指定，server.py 會讀 starter kit 根目錄的 .env
//   3. 從 .vsix 安裝：從目前開啟的資料夾往上找 starter kit（有 common/llm.py 的資料夾）的 .env
// 都沒有就是 dry-run。
function findEnvFile(context) {
  const set = cfg().get("envFile");
  if (set) return set.replace(/^~(?=$|[\\/])/, os.homedir());
  if (fs.existsSync(path.join(context.extensionPath, "..", "..", "common", "llm.py"))) return "";
  for (const folder of vscode.workspace.workspaceFolders || []) {
    let dir = folder.uri.fsPath;
    for (let i = 0; i < 6; i++) {
      if (fs.existsSync(path.join(dir, "common", "llm.py"))) {
        return fs.existsSync(path.join(dir, ".env")) ? path.join(dir, ".env") : "";
      }
      const up = path.dirname(dir);
      if (up === dir) break;
      dir = up;
    }
  }
  return "";
}

// 後端沒開就幫忙開：python3 server.py（埠號跟著 nameRoast.serverUrl）
async function ensureServer(context) {
  if (await alive()) return;
  const manual = `請在終端機執行：python3 ${path.join(context.extensionPath, "server.py")}`;
  if (!cfg().get("autoStartServer", true)) throw new Error(`連不到後端 ${serverUrl()}。${manual}`);
  let failed = false;
  if (!serverProc || serverProc.exitCode !== null) {
    const py = cfg().get("pythonCommand") || (process.platform === "win32" ? "py" : "python3");
    const port = new URL(serverUrl()).port || "8791";
    const envFile = findEnvFile(context);
    if (envFile && !fs.existsSync(envFile)) output.appendLine(`[注意] 找不到 nameRoast.envFile 指定的 ${envFile}，會用 dry-run`);
    output.appendLine(`[啟動後端] ${py} server.py（埠號 ${port}）`);
    serverProc = cp.spawn(py, ["server.py"], {
      cwd: context.extensionPath,
      env: {
        ...process.env,
        ...(envFile ? { YTP_ENV_FILE: envFile } : {}),
        ROAST_PORT: port,
        PYTHONUNBUFFERED: "1",
        PYTHONIOENCODING: "utf-8",
      },
    });
    serverProc.stdout.on("data", (b) => output.append(b.toString()));
    serverProc.stderr.on("data", (b) => output.append(b.toString()));
    serverProc.on("error", (e) => { failed = true; output.appendLine(`[後端無法啟動] ${e.message}`); });
    serverProc.on("exit", (code) => output.appendLine(`[後端結束] exit code ${code}`));
  }
  for (let i = 0; i < 40 && !failed && serverProc.exitCode === null; i++) {
    await new Promise((r) => setTimeout(r, 250));
    if (await alive()) return;
  }
  output.show(true);
  throw new Error(`後端沒有啟動成功（細節在「輸出」面板的「函式命名銳評」）。${manual}；Python 指令不同的話，在設定改 nameRoast.pythonCommand。`);
}

// ---------------------------------------------------------------------------
// 位置換算：Python 用 code point 數位置，VS Code 用 UTF-16。遇到 emoji 這種字元會差一格，所以要換。
// ---------------------------------------------------------------------------
function toCodePoint(text, utf16) {
  let n = 0;
  for (let i = 0; i < utf16; n++) i += text.codePointAt(i) > 0xffff ? 2 : 1;
  return n;
}

function toUtf16(text, cp) {
  let i = 0;
  for (let n = 0; n < cp && i < text.length; n++) i += text.codePointAt(i) > 0xffff ? 2 : 1;
  return i;
}

function rangeOf(doc, text, start, end) {
  return new vscode.Range(doc.positionAt(toUtf16(text, start)), doc.positionAt(toUtf16(text, end)));
}

// ---------------------------------------------------------------------------
// 指令一：銳評這個函式名稱
// ---------------------------------------------------------------------------
async function roast(context) {
  const ed = vscode.window.activeTextEditor;
  if (!ed) return vscode.window.showWarningMessage("先打開一個 C++ 檔案。");
  const doc = ed.document;
  if (!["cpp", "c"].includes(doc.languageId)) return vscode.window.showWarningMessage("這個範例只看 C++ 檔案。");
  const text = doc.getText();
  last = {
    uri: doc.uri,
    version: doc.version,
    request: {
      document: text,
      selection: [ed.selection.start, ed.selection.end].map((p) => toCodePoint(text, doc.offsetAt(p))),
      fileName: path.basename(doc.fileName),
      simulate: cfg().get("simulate", ""),
    },
  };
  await runRoast(context);
}

async function runRoast(context) {
  showPanel(context);
  post({ type: "loading", startedAt: Date.now(), fileName: last.request.fileName });
  try {
    await ensureServer(context);
    const r = await api("/api/roast", last.request);
    Object.assign(last, { result: r, applied: false });
    highlight();
    post({ type: "result", result: r, fileName: last.request.fileName, stale: isStale() });
  } catch (e) {
    post({ type: "error", message: e.message });
  }
}

function isStale() {
  const doc = vscode.workspace.textDocuments.find((d) => d.uri.toString() === last.uri.toString());
  return !doc || doc.version !== last.version;
}

// 把被銳評的函式標上底色，對照起來比較清楚
function highlight() {
  clearHighlight();
  const ed = vscode.window.visibleTextEditors.find((e) => e.document.uri.toString() === last.uri.toString());
  if (!ed || isStale() || !last.result.target) return;
  const { start, end } = last.result.target;
  ed.setDecorations(mark, [rangeOf(ed.document, last.request.document, start, end)]);
}

function clearHighlight() {
  for (const ed of vscode.window.visibleTextEditors) ed.setDecorations(mark, []);
}

// ---------------------------------------------------------------------------
// Webview 面板
// ---------------------------------------------------------------------------
function showPanel(context) {
  if (panel) {
    panel.reveal(panel.viewColumn, true);
    return;
  }
  panelReady = false;
  panel = vscode.window.createWebviewPanel(
    "nameRoast",
    "函式命名銳評",
    { viewColumn: vscode.ViewColumn.Beside, preserveFocus: true },
    { enableScripts: true, retainContextWhenHidden: true, localResourceRoots: [vscode.Uri.joinPath(context.extensionUri, "media")] },
  );
  panel.webview.html = panelHtml(panel.webview, context);
  panel.webview.onDidReceiveMessage((m) => onPanelMessage(m, context));
  panel.onDidDispose(() => {
    panel = undefined;
    clearHighlight();
  });
}

// 動畫開關：沒有特別設定過時，面板會再看系統的「減少動態效果」決定預設值
function settings() {
  const i = cfg().inspect("animations") || {};
  return {
    animations: cfg().get("animations", true),
    explicit: [i.globalValue, i.workspaceValue, i.workspaceFolderValue].some((v) => v !== undefined),
  };
}

// post：換整個畫面（等待中、結果、錯誤），會記下來；面板重新載入時再送一次
function post(msg) {
  panelState = { ...msg, settings: settings() };
  tell(panelState);
}

// tell：只更新面板的一部分（名字檢查結果、AI 評你的名字、已套用），不換整個畫面
function tell(msg) {
  if (panel && panelReady) panel.webview.postMessage(msg);
}

function panelHtml(webview, context) {
  const nonce = crypto.randomBytes(16).toString("base64");
  const media = (f) => webview.asWebviewUri(vscode.Uri.joinPath(context.extensionUri, "media", f));
  return `<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${webview.cspSource}; script-src 'nonce-${nonce}';">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <link rel="stylesheet" href="${media("panel.css")}">
  <title>函式命名銳評</title>
</head>
<body>
  <main id="app"></main>
  <script nonce="${nonce}" src="${media("panel.js")}"></script>
</body>
</html>`;
}

// 面板送來的訊息：ready、retry、checkName、rateName、apply、copy、reveal、setAnimations
async function onPanelMessage(m, context) {
  try {
    if (m.type === "ready") {
      panelReady = true;
      if (panelState) panel.webview.postMessage(panelState);
    } else if (m.type === "retry" && last) {
      await runRoast(context);
    } else if (m.type === "checkName" && last && last.result) {
      // 換你取名：每打幾個字就請後端用程式檢查一次（不呼叫 LLM）
      try {
        const r = await api("/api/check-name", { ...last.result.naming, name: m.name }, 5000);
        tell({ type: "nameCheck", seq: m.seq, ...r });
      } catch (e) {
        tell({ type: "nameCheck", seq: m.seq, ok: false, problem: `現在沒辦法檢查：${e.message}` });
      }
    } else if (m.type === "rateName" && last && last.result) {
      // 送出自己取的名字：請 LLM 用同一把尺評分
      try {
        const reference = { score: last.result.data.score, actual: last.result.data.actual };
        const r = await api("/api/rate-name", { ...last.request, name: m.name, reference });
        tell({ type: "rated", name: m.name, result: r });
      } catch (e) {
        tell({ type: "rateError", name: m.name, message: e.message });
      }
    } else if (m.type === "setAnimations") {
      await cfg().update("animations", Boolean(m.on), vscode.ConfigurationTarget.Global);
    } else if (m.type === "apply") {
      await applyName(m.name);
    } else if (m.type === "copy") {
      await vscode.env.clipboard.writeText(m.name);
      vscode.window.setStatusBarMessage(`已複製 ${m.name}`, 3000);
    } else if (m.type === "reveal") {
      await revealFunction();
    }
  } catch (e) {
    vscode.window.showErrorMessage(`函式命名銳評：${e.message}`);
  }
}

async function revealFunction() {
  if (!last || !last.result || !last.result.target) return;
  const doc = await vscode.workspace.openTextDocument(last.uri);
  const ed = await vscode.window.showTextDocument(doc, { viewColumn: vscode.ViewColumn.One });
  if (isStale()) return vscode.window.showWarningMessage("檔案在銳評之後改過了，位置可能不準。");
  const r = rangeOf(doc, last.request.document, last.result.target.start, last.result.target.end);
  ed.selection = new vscode.Selection(r.start, r.end);
  ed.revealRange(r, vscode.TextEditorRevealType.InCenterIfOutsideViewport);
  highlight();
}

// 套用新名字：把後端找到的同名識別字全部換掉（同一個檔案；註解和字串不動）。一次編輯，Ctrl+Z 就能復原。
async function applyName(newName) {
  if (!last || !last.result || !last.result.target || last.applied) return;
  if (isStale()) return vscode.window.showWarningMessage("檔案在銳評之後改過了，請先重新銳評一次再套用。");
  // 不管是 AI 建議的還是自己取的，套用前都再讓程式檢查一次
  const c = await api("/api/check-name", { ...last.result.naming, name: newName }, 5000);
  if (!c.ok) return vscode.window.showWarningMessage(`不能改成 ${newName}：${c.problem}`);
  const doc = await vscode.workspace.openTextDocument(last.uri);
  const { name, occurrences } = last.result.target;
  const edit = new vscode.WorkspaceEdit();
  for (const [s, e] of occurrences) edit.replace(doc.uri, rangeOf(doc, last.request.document, s, e), newName);
  if (!(await vscode.workspace.applyEdit(edit))) return vscode.window.showErrorMessage("改名失敗。");
  last.applied = true;
  clearHighlight();
  const undo = process.platform === "darwin" ? "Cmd+Z" : "Ctrl+Z";
  const applied = { from: name, to: newName, count: occurrences.length, undo };
  panelState = { ...panelState, applied };
  tell({ type: "applied", applied });
  vscode.window.showInformationMessage(`已把 ${name} 改成 ${newName}（${occurrences.length} 處）。按 ${undo} 可以復原。`);
}

// ---------------------------------------------------------------------------
// 指令二：從資料包抽一份 C++ 提交，並幫你選好一個函式（規範二：用資料包的真實程式碼）
// ---------------------------------------------------------------------------
async function randomSubmission(context) {
  const s = await vscode.window.withProgress(
    { location: vscode.ProgressLocation.Notification, title: "從資料包抽一份 C++ 提交…" },
    async () => {
      await ensureServer(context);
      return api("/api/random-submission");
    },
  );
  const doc = await vscode.workspace.openTextDocument({ language: "cpp", content: s.code });
  const ed = await vscode.window.showTextDocument(doc, { viewColumn: vscode.ViewColumn.One });
  const f = s.functions[s.pick];
  const r = rangeOf(doc, s.code, f.start, f.end);
  ed.selection = new vscode.Selection(r.start, r.end);
  ed.revealRange(r, vscode.TextEditorRevealType.InCenter);
  vscode.window.showInformationMessage(`抽到 ${s.problem}「${s.title}」的提交，已經選好函式 ${f.name}：按右鍵 →「銳評這個函式名稱」。`);
}

function wrap(fn, context) {
  return async () => {
    try {
      return await fn(context);
    } catch (e) {
      vscode.window.showErrorMessage(`函式命名銳評：${e.message}`);
    }
  };
}

function activate(context) {
  output = vscode.window.createOutputChannel("函式命名銳評");
  mark = vscode.window.createTextEditorDecorationType({
    backgroundColor: new vscode.ThemeColor("editor.findRangeHighlightBackground"),
    isWholeLine: true,
  });
  context.subscriptions.push(
    output,
    mark,
    vscode.commands.registerCommand("nameRoast.roast", wrap(roast, context)),
    vscode.commands.registerCommand("nameRoast.randomSubmission", wrap(randomSubmission, context)),
    vscode.window.onDidChangeVisibleTextEditors(() => last && last.result && !last.applied && panel && highlight()),
    vscode.workspace.onDidChangeConfiguration((e) => {
      if (e.affectsConfiguration("nameRoast.animations")) tell({ type: "settings", settings: settings() });
    }),
  );
}

function deactivate() {
  if (serverProc && serverProc.exitCode === null) serverProc.kill();
}

module.exports = { activate, deactivate };
