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
// 被 kill 掉的行程 exitCode 是 null、signalCode 才有值，兩個都要看
const running = (p) => Boolean(p && p.exitCode === null && p.signalCode === null);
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

// ---------------------------------------------------------------------------
// LLM 設定（.env）：放在哪裡、怎麼建立、改了之後怎麼生效
// ---------------------------------------------------------------------------
// 後端讀哪一份 .env，依序找：
//   1. 設定 nameRoast.envFile
//   2. starter kit 根目錄的 .env（在 starter kit 裡按 F5 跑，或用 VS Code 開著 starter kit 裡的資料夾）
//   3. 只給這個擴充套件用的 .env（「設定 LLM」建立的，放在 VS Code 的使用者資料夾）
// 都沒有就是 dry-run。金鑰只會出現在這個檔案裡；擴充套件只把「檔案在哪」告訴後端。
function starterKitRoot(context) {
  const dev = path.resolve(context.extensionPath, "..", "..");
  if (fs.existsSync(path.join(dev, "common", "llm.py"))) return dev;
  for (const folder of vscode.workspace.workspaceFolders || []) {
    let dir = folder.uri.fsPath;
    for (let i = 0; i < 6; i++) {
      if (fs.existsSync(path.join(dir, "common", "llm.py"))) return dir;
      const up = path.dirname(dir);
      if (up === dir) break;
      dir = up;
    }
  }
  return "";
}

const globalEnv = (context) => path.join(context.globalStorageUri.fsPath, ".env");
const settingEnv = () => (cfg().get("envFile") || "").replace(/^~(?=$|[\\/])/, os.homedir());

function findEnvFile(context) {
  if (settingEnv()) return settingEnv();
  const kit = starterKitRoot(context);
  if (kit && fs.existsSync(path.join(kit, ".env"))) return path.join(kit, ".env");
  if (fs.existsSync(globalEnv(context))) return globalEnv(context);
  return "";
}

const PROVIDERS = [
  { kind: "anthropic", label: "Anthropic（Claude）", detail: "要填 ANTHROPIC_API_KEY；模型可以留空，用預設的" },
  { kind: "openai", label: "OpenAI", detail: "要填 OPENAI_API_KEY 和 LLM_MODEL" },
  { kind: "compatible", label: "OpenAI 相容服務（例如本機的 Ollama）", detail: "要填 OPENAI_BASE_URL 和 LLM_MODEL；不需要金鑰的服務，金鑰可以留空" },
];
const FOCUS = { anthropic: "ANTHROPIC_API_KEY=", openai: "OPENAI_API_KEY=", compatible: "LLM_MODEL=" };

// 新的 .env：在 starter kit 裡就從 .env.example 複製（server/app.py 也會用到其他欄位），否則用最小的範本
function envTemplate(kind, kit) {
  const head = "# 函式命名銳評建立的 LLM 設定檔。只放在你的電腦上：不要 commit、不要傳給別人。\n" +
    "# 填好存檔，擴充套件會自動重新啟動後端並測試連線。\n\n";
  const provider = kind === "anthropic" ? "anthropic" : "openai";
  const example = kit ? path.join(kit, ".env.example") : "";
  if (example && fs.existsSync(example)) {
    let text = fs.readFileSync(example, "utf8").replace(/^LLM_PROVIDER=.*$/m, `LLM_PROVIDER=${provider}`);
    if (kind === "compatible") text = text.replace(/^OPENAI_BASE_URL=.*$/m, "OPENAI_BASE_URL=http://localhost:11434/v1");
    return head + text;
  }
  const lines = {
    anthropic: ["# 用哪一家：anthropic", "LLM_PROVIDER=anthropic", "", "# 必填：Anthropic Console（https://console.anthropic.com）建立的 API key，貼在 = 後面",
      "ANTHROPIC_API_KEY=", "", "# 選填：模型名稱，留空用預設的", "LLM_MODEL="],
    openai: ["# 用哪一家：openai", "LLM_PROVIDER=openai", "", "# 必填：OpenAI Platform（https://platform.openai.com/api-keys）建立的 API key，貼在 = 後面",
      "OPENAI_API_KEY=", "", "# 必填：你的帳號可以用的模型 ID", "LLM_MODEL="],
    compatible: ["# OpenAI 相容服務也填 openai", "LLM_PROVIDER=openai", "", "# 必填：服務的網址（本機 Ollama 是 http://localhost:11434/v1）",
      "OPENAI_BASE_URL=http://localhost:11434/v1", "", "# 必填：模型名稱（Ollama 用 ollama list 看得到的名字）", "LLM_MODEL=", "",
      "# 服務需要金鑰才填；本機 Ollama 不用", "OPENAI_API_KEY="],
  }[kind];
  return head + lines.join("\n") + "\n\n# 單次呼叫等多久（秒）\nLLM_TIMEOUT=60\n";
}

async function openEnv(file, focus) {
  const doc = await vscode.workspace.openTextDocument(file);
  const ed = await vscode.window.showTextDocument(doc, { viewColumn: vscode.ViewColumn.One, preview: false });
  const lines = doc.getText().split(/\r?\n/);
  const i = focus ? lines.findIndex((l) => l.startsWith(focus)) : -1;
  if (i >= 0) {
    const pos = new vscode.Position(i, lines[i].length);
    ed.selection = new vscode.Selection(pos, pos);
    ed.revealRange(new vscode.Range(pos, pos), vscode.TextEditorRevealType.InCenter);
  }
}

// 指令：設定 LLM。已經有 .env 就打開它並說缺什麼；沒有就問「放哪裡」「用哪一家」，從範本建立
async function setupLlm(context) {
  const current = findEnvFile(context);
  if (current && fs.existsSync(current)) {
    await openEnv(current, null);
    const { setup } = await checkLlm(context, false);
    const msg = setup.ready ? `設定看起來齊了（${setup.provider} · ${setup.model}）。改完存檔，會自動重新啟動後端並測試連線。`
      : `這份 .env 還缺：${setup.problems.join("；")}。填好存檔就會自動生效。`;
    const pick = await vscode.window.showInformationMessage(msg, "測試連線", "換一份 .env…");
    if (pick === "測試連線") await checkLlm(context, true);
    if (pick === "換一份 .env…") await chooseExistingEnv(context);
    return;
  }
  let file = settingEnv();
  let kit = "";
  if (!file) {
    const root = starterKitRoot(context);
    const places = [];
    if (root) places.push({ label: "放在 starter kit 根目錄", description: path.join(root, ".env"), detail: "和 server/app.py 共用同一份設定（建議）", file: path.join(root, ".env"), kit: root });
    places.push({ label: "選擇一份已經有的 .env…", detail: "例如你 starter kit 根目錄那份 .env", existing: true });
    places.push({ label: "新建一份只給這個擴充套件用的 .env", description: globalEnv(context), detail: "放在 VS Code 的使用者資料夾，在哪個專案都能用", file: globalEnv(context) });
    const place = await vscode.window.showQuickPick(places, { title: "函式命名銳評：設定 LLM（1/2）", placeHolder: "LLM 設定檔（.env）要放在哪裡？" });
    if (!place) return;
    if (place.existing) return chooseExistingEnv(context);
    file = place.file;
    kit = place.kit || "";
  }
  const provider = await vscode.window.showQuickPick(PROVIDERS, { title: "函式命名銳評：設定 LLM（2/2）", placeHolder: "要用哪一家的模型？" });
  if (!provider) return;
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, envTemplate(provider.kind, kit), { mode: 0o600, flag: "wx" }); // 不會蓋掉已經有的檔案
  output.appendLine(`[設定檔] 建立了 ${file}`);
  await openEnv(file, FOCUS[provider.kind]);
  vscode.window.showInformationMessage("已經建立 .env，游標停在要填的那一行：把值貼在 = 後面，存檔後會自動重新啟動後端並測試連線。");
}

async function chooseExistingEnv(context) {
  const uris = await vscode.window.showOpenDialog({ canSelectMany: false, openLabel: "使用這份 .env", title: "選擇 LLM 設定檔（.env）" });
  if (!uris) return;
  await cfg().update("envFile", uris[0].fsPath, vscode.ConfigurationTarget.Global); // 設定改了會自動重新啟動後端
  await openEnv(uris[0].fsPath, null);
}

// 重新啟動後端，讓新的 .env 生效（只能重開擴充套件自己啟動的後端）
async function restartServer(context, reason) {
  if (running(serverProc)) {
    output.appendLine(`[重新啟動後端] ${reason}`);
    const exited = new Promise((r) => serverProc.once("exit", r));
    serverProc.kill();
    await Promise.race([exited, new Promise((r) => setTimeout(r, 3000))]);
  } else if (await alive()) {
    vscode.window.showWarningMessage("後端不是這個擴充套件啟動的，請自己重開它，新的設定才會生效。");
    return false;
  }
  await ensureServer(context);
  return true;
}

// 查目前的設定狀態；test 為 true 時真的呼叫一次 LLM。結果同步到面板和「開始使用」引導頁的勾選
async function checkLlm(context, test) {
  await ensureServer(context);
  const setup = (await api("/api/health")).setup;
  let result = null;
  if (test && setup.ready) {
    result = await vscode.window.withProgress(
      { location: vscode.ProgressLocation.Notification, title: `測試連線：${setup.provider} · ${setup.model}…` },
      () => api("/api/llm-test", {}, 90000));
    if (result.ok) vscode.window.showInformationMessage(`✓ 已經接上 ${setup.provider} · ${setup.model}（${result.seconds} 秒）。再銳評一次就是真的銳評了。`);
    else vscode.window.showErrorMessage(`連線測試失敗：${result.error}${result.hint ? `。${result.hint}` : ""}`);
  } else if (test) {
    const pick = await vscode.window.showWarningMessage(`還不能呼叫 LLM：${setup.problems.join("；")}`, "設定 LLM");
    if (pick) await setupLlm(context);
  }
  await vscode.commands.executeCommand("setContext", "nameRoast.llmReady", setup.ready && (!result || result.ok));
  tell({ type: "setup", setup, test: result });
  return { setup, test: result };
}

// 後端沒開就幫忙開：python3 server.py（埠號跟著 nameRoast.serverUrl）
async function ensureServer(context) {
  if (await alive()) return;
  const manual = `請在終端機執行：python3 ${path.join(context.extensionPath, "server.py")}`;
  if (!cfg().get("autoStartServer", true)) throw new Error(`連不到後端 ${serverUrl()}。${manual}`);
  let failed = false;
  if (!running(serverProc)) {
    const py = cfg().get("pythonCommand") || (process.platform === "win32" ? "py" : "python3");
    const port = new URL(serverUrl()).port || "8791";
    const envFile = findEnvFile(context);
    if (envFile && !fs.existsSync(envFile)) output.appendLine(`[注意] 找不到 nameRoast.envFile 指定的 ${envFile}，會用 dry-run`);
    if (!envFile) output.appendLine("[注意] 還沒有 LLM 設定檔（.env），會用 dry-run；執行「函式命名銳評：設定 LLM」建立一份");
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
    serverProc.on("exit", (code, signal) => output.appendLine(`[後端結束] ${signal ? `已停止（${signal}）` : `exit code ${code}`}`));
  }
  for (let i = 0; i < 40 && !failed && running(serverProc); i++) {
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
    if (r.setup) await vscode.commands.executeCommand("setContext", "nameRoast.llmReady", r.setup.ready && !r.dry_run);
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
    speed: cfg().get("animationSpeed", "normal"),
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
        if (r.ok) await vscode.commands.executeCommand("setContext", "nameRoast.ratedOnce", true);
      } catch (e) {
        tell({ type: "rateError", name: m.name, message: e.message });
      }
    } else if (m.type === "setupLlm") {
      await setupLlm(context);
    } else if (m.type === "testLlm") {
      await checkLlm(context, true);
    } else if (m.type === "walkthrough") {
      await openWalkthrough(context);
    } else if (m.type === "setAnimations") {
      await cfg().update("animations", Boolean(m.on), vscode.ConfigurationTarget.Global);
      if (m.on && m.speed) await cfg().update("animationSpeed", m.speed, vscode.ConfigurationTarget.Global);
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

// 指令：打開練習檔（開一份副本，不會改到擴充套件裡的原檔）
async function openSample(context) {
  const content = fs.readFileSync(path.join(context.extensionPath, "sample", "roast-me.cpp"), "utf8");
  const doc = await vscode.workspace.openTextDocument({ language: "cpp", content });
  await vscode.window.showTextDocument(doc, { viewColumn: vscode.ViewColumn.One });
  vscode.window.showInformationMessage("這是練習檔的副本：在 solve 上按右鍵 →「銳評這個函式名稱」。");
}

// 指令：開始使用（VS Code「歡迎」頁裡的引導，定義在 package.json 的 walkthroughs）
async function openWalkthrough(context) {
  await vscode.commands.executeCommand("workbench.action.openWalkthrough", `${context.extension.id}#nameRoast.start`, false);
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
    vscode.commands.registerCommand("nameRoast.setupLlm", wrap(setupLlm, context)),
    vscode.commands.registerCommand("nameRoast.testLlm", wrap((c) => checkLlm(c, true), context)),
    vscode.commands.registerCommand("nameRoast.openSample", wrap(openSample, context)),
    vscode.commands.registerCommand("nameRoast.start", wrap(openWalkthrough, context)),
    vscode.window.onDidChangeVisibleTextEditors(() => last && last.result && !last.applied && panel && highlight()),
    vscode.workspace.onDidChangeConfiguration(async (e) => {
      if (e.affectsConfiguration("nameRoast.animations") || e.affectsConfiguration("nameRoast.animationSpeed")) {
        tell({ type: "settings", settings: settings() });
      }
      if (e.affectsConfiguration("nameRoast.envFile")) {
        try {
          if (await restartServer(context, "換了 nameRoast.envFile")) await checkLlm(context, true);
        } catch (err) {
          vscode.window.showErrorMessage(`函式命名銳評：${err.message}`);
        }
      }
    }),
    // .env 存檔：重新啟動後端讓新設定生效，並測試一次連線
    vscode.workspace.onDidSaveTextDocument(async (doc) => {
      const env = findEnvFile(context);
      if (!env || path.resolve(doc.fileName) !== path.resolve(env)) return;
      try {
        if (await restartServer(context, ".env 存檔了")) await checkLlm(context, true);
      } catch (err) {
        vscode.window.showErrorMessage(`函式命名銳評：${err.message}`);
      }
    }),
  );
}

function deactivate() {
  if (running(serverProc)) serverProc.kill();
}

module.exports = { activate, deactivate };
