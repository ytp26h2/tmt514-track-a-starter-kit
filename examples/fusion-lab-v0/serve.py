#!/usr/bin/env python3
"""
雙題融合出題器的本機後端：提供頁面、把 LLM 呼叫轉給 .env 設定的服務、送出資料包。只用 Python 標準函式庫。

    python examples/fusion-lab/serve.py          → http://127.0.0.1:8790
    FUSION_PORT=9000 python examples/fusion-lab/serve.py

設定沿用 starter kit 根目錄的 .env（LLM_PROVIDER、LLM_MODEL、ANTHROPIC_API_KEY…、DATAPACK），
API key 只留在這裡，不會送到瀏覽器。另外可以設：
    FUSION_PORT           埠號，預設 8790（和 server/app.py 的 8787 錯開，兩個可以同時開）
    FUSION_MODEL_QUICK    新手試作者、解構步驟用的模型（選填，預設同 LLM_MODEL）
    FUSION_MODEL_COMPLEX  融合、寫程式、高手試作者用的模型（選填，預設同 LLM_MODEL）
    FUSION_LLM_TIMEOUT    單次呼叫逾時秒數，預設 600（融合一步的回覆很長）

API：
    GET  /api/health    → {"ok", "fusion_lab", "provider", "model", "dry_run", "models", "datapack"}
    GET  /api/datapack  → 資料包的 problems.jsonl（頁面會自動載入成一個資料集）
    POST /api/llm       {"prompt": str, "tier": "quick"|"default"|"complex"} → {"text": str}
"""
from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "common"))
import config  # noqa: E402  讀 .env
import llm  # noqa: E402

HOST = "127.0.0.1"
PORT = int(config.get("FUSION_PORT", "8790"))
TIMEOUT = float(config.get("FUSION_LLM_TIMEOUT", "600"))
MAX_TOKENS = 16000
PAGE = HERE / "index.html"
DATAPACK = (ROOT / config.get("DATAPACK", "data/cf1000-v0.1")).resolve()
PROBLEMS = DATAPACK / "problems.jsonl"


def models() -> dict:
    base = llm.provider_info()["model"]
    return {
        "quick": config.get("FUSION_MODEL_QUICK") or base,
        "default": base,
        "complex": config.get("FUSION_MODEL_COMPLEX") or base,
    }


def complete(prompt: str, tier: str) -> str:
    """把一段提示送給 .env 設定的 LLM，回傳文字。和 common/llm.py 的 chat() 相同，只是可以依 tier 換模型。"""
    model = models().get(tier) or models()["default"]
    if llm.PROVIDER == "anthropic":
        key = config.get("ANTHROPIC_API_KEY")
        if not key:
            raise llm.LLMError("沒有設定 ANTHROPIC_API_KEY")
        data = llm._post("https://api.anthropic.com/v1/messages",
                         {"x-api-key": key, "anthropic-version": "2023-06-01"},
                         {"model": model, "max_tokens": MAX_TOKENS,
                          "messages": [{"role": "user", "content": prompt}]}, TIMEOUT)
        return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    if llm.PROVIDER == "openai":
        if not model:
            raise llm.LLMError("使用 openai 相容服務時請設定 LLM_MODEL")
        base = config.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        data = llm._post(f"{base}/chat/completions",
                         {"authorization": f"Bearer {config.get('OPENAI_API_KEY', 'none')}"},
                         {"model": model, "messages": [{"role": "user", "content": prompt}]}, TIMEOUT)
        return data["choices"][0]["message"]["content"] or ""
    raise llm.LLMError("目前是 dry-run：在 .env 設定 LLM_PROVIDER=anthropic 或 openai 與金鑰後重新啟動")


class Handler(BaseHTTPRequestHandler):
    server_version = "fusion-lab"

    def log_message(self, fmt, *args):  # 只印 API 呼叫，不印每個靜態檔
        if self.path.startswith("/api/"):
            sys.stderr.write("[fusion-lab] " + fmt % args + "\n")

    def origin_ok(self) -> bool:
        origin = (self.headers.get("Origin") or "").rstrip("/")
        return not origin or origin in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}")

    def send(self, status: int, body: bytes, ctype: str):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status: int, obj: dict):
        self.send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        if not self.origin_ok():
            return self.send_json(403, {"error": "不允許的來源"})
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if path == "/api/health":
            info = llm.provider_info()
            return self.send_json(200, {"ok": True, "fusion_lab": True, **info, "models": models(),
                                        "datapack": DATAPACK.name if PROBLEMS.exists() else None})
        if path == "/api/datapack":
            if not PROBLEMS.exists():
                return self.send_json(404, {"error": f"找不到 {PROBLEMS}"})
            return self.send(200, PROBLEMS.read_bytes(), "application/x-ndjson; charset=utf-8")
        self.send_json(404, {"error": "not found"})

    def do_POST(self):
        if not self.origin_ok():
            return self.send_json(403, {"error": "不允許的來源"})
        if urlparse(self.path).path != "/api/llm":
            return self.send_json(404, {"error": "not found"})
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send_json(415, {"error": "請用 Content-Type: application/json"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            prompt, tier = body.get("prompt"), body.get("tier") or "default"
        except (ValueError, AttributeError):
            return self.send_json(400, {"error": "請求不是合法的 JSON 物件"})
        if not isinstance(prompt, str) or not prompt.strip():
            return self.send_json(400, {"error": "缺少 prompt"})
        try:
            text = complete(prompt, tier)
        except llm.LLMError as e:
            return self.send_json(503 if llm.provider_info()["dry_run"] else 502, {"error": str(e)})
        except (KeyError, IndexError, TypeError) as e:
            return self.send_json(502, {"error": f"LLM 回覆的格式看不懂：{e}"})
        self.send_json(200, {"text": text})


def main():
    info = llm.provider_info()
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"雙題融合出題器：http://{HOST}:{PORT}")
    print("LLM：" + ("dry-run（可看示範題與瀏覽器評測；要融合新題請在 .env 設定 LLM_PROVIDER 與金鑰）"
                     if info["dry_run"] else f"{info['provider']} · " + "／".join(dict.fromkeys(models().values()))))
    print("資料包：" + (f"{DATAPACK.name}（頁面會自動載入）" if PROBLEMS.exists() else f"找不到 {PROBLEMS}"))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
