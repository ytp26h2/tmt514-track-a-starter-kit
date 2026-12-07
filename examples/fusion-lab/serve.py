#!/usr/bin/env python3
"""
雙題融合出題器的本機後端：提供頁面、把 LLM 呼叫轉給 .env 設定的服務、送出資料包。只用 Python 標準函式庫。

    python examples/fusion-lab/serve.py          → http://127.0.0.1:8790
    FUSION_PORT=9000 python examples/fusion-lab/serve.py

設定優先讀此專案的 .env；沒有時沿用 starter kit 根目錄的 .env，
API key 只留在這裡，不會送到瀏覽器。另外可以設：
    FUSION_PORT           埠號，預設 8790（和 server/app.py 的 8787 錯開，兩個可以同時開）
    FUSION_MODEL_QUICK    新手試作者、解構步驟用的模型（選填，預設同 LLM_MODEL）
    FUSION_MODEL_COMPLEX  融合、寫程式、高手試作者用的模型（選填，預設同 LLM_MODEL）
    FUSION_LLM_TIMEOUT    單次呼叫逾時秒數，預設 600（融合一步的回覆很長）
    FUSION_OPENAI_API     auto（預設）| responses | chat-completions；Codex 自動走 Responses API
    FUSION_PRICING_JSON   選填，以模型 ID 對應 USD／百萬 token 的 input、cached_input、cache_write、output

API：
    GET  /api/health    → {"ok", "fusion_lab", "provider", "model", "dry_run", "models", "datapack"}
    GET  /api/datapack  → 資料包的 problems.jsonl（頁面會自動載入成一個資料集）
    POST /api/llm       {"prompt": str, "tier": "quick"|"default"|"complex"} → {"text": str}
                       加 "stream": true → NDJSON（meta/status/delta/heartbeat/usage/done/error）
"""
from __future__ import annotations

import json
import math
import os
import queue
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
# 先選設定檔，再匯入共用模組，讓 llm 的啟動設定也使用此專案的 .env。
os.environ.setdefault("YTP_ENV_FILE", str(HERE / ".env" if (HERE / ".env").is_file() else ROOT / ".env"))
sys.path.insert(0, str(ROOT / "common"))
import config  # noqa: E402  讀 .env
import llm  # noqa: E402

HOST = "127.0.0.1"
PORT = int(config.get("FUSION_PORT", "8790"))
TIMEOUT = float(config.get("FUSION_LLM_TIMEOUT", "600"))
MAX_TOKENS = 16000
PAGE = HERE / "index.html"
DATAPACK = (config.ENV_FILE.parent / config.get("DATAPACK", str(ROOT / "data/cf1000-v0.1"))).resolve()
PROBLEMS = DATAPACK / "problems.jsonl"

# Standard USD / 1M tokens，查核日期 2026-12-08；其他模型不猜價格。
# https://developers.openai.com/api/docs/models/gpt-6.1-sol
PRICING = {"gpt-6.1-sol": {"input": 2.0, "cached_input": 0.1, "cache_write": 2.5, "output": 10.0,
                           "long_context_threshold": 272000}}


def usage_info(data: dict, model: str) -> dict:
    """只以供應商回報的 token 計費；reasoning 已包含在 output，不重複加。"""
    raw = data.get("usage") or {}
    inp, out = raw.get("input_tokens", raw.get("prompt_tokens")), raw.get("output_tokens", raw.get("completion_tokens"))
    if not all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in (inp, out)):
        return {"usage": None, "cost_usd": None, "price_note": "API 尚未回報用量"}
    detail = raw.get("input_tokens_details") or raw.get("prompt_tokens_details") or {}
    cached = min(inp, max(0, detail.get("cached_tokens", raw.get("cache_read_input_tokens", 0))))
    written = min(inp - cached, max(0, detail.get("cache_write_tokens", raw.get("cache_creation_input_tokens", 0))))
    # Anthropic 的 input_tokens 不含 cache read / write。
    if llm.PROVIDER == "anthropic":
        cached = max(0, raw.get("cache_read_input_tokens", 0))
        written = max(0, raw.get("cache_creation_input_tokens", 0))
        inp += cached + written
    reasoning = (raw.get("output_tokens_details") or raw.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)
    usage = {"input_tokens": inp, "cached_input_tokens": cached, "cache_write_tokens": written,
             "output_tokens": out, "reasoning_tokens": reasoning, "total_tokens": inp + out}
    rates = None
    note = "此模型尚未設定費率"
    # 相容服務或不同供應商不可套用 OpenAI 官方價格。
    if llm.PROVIDER == "openai" and (urlparse(config.get("OPENAI_BASE_URL", "https://api.openai.com/v1")).hostname == "api.openai.com"):
        rates = PRICING.get(model)
        note = "OpenAI 標準費率估算（2026-12-08），非帳單金額"
    custom = config.get("FUSION_PRICING_JSON")
    if custom:
        try:
            overrides = json.loads(custom)
            if model in overrides:
                rates = overrides[model]
                note = "自訂標準費率估算，非帳單金額"
        except (ValueError, TypeError):
            return {"usage": usage, "cost_usd": None, "price_note": "FUSION_PRICING_JSON 不是有效的費率設定"}
    if rates is None:
        return {"usage": usage, "cost_usd": None, "price_note": note}
    if data.get("service_tier") not in (None, "auto", "default", "standard"):
        return {"usage": usage, "cost_usd": None, "price_note": "非標準服務等級，尚未設定對應費率"}
    try:
        prices = {"input": float(rates["input"]), "output": float(rates["output"]),
                  "cached_input": float(rates.get("cached_input", rates["input"])),
                  "cache_write": float(rates.get("cache_write", rates["input"]))}
        if any(not math.isfinite(v) or v < 0 for v in prices.values()):
            raise ValueError()
        long = inp > rates.get("long_context_threshold", float("inf"))
        cost = ((inp - cached - written) * prices["input"] + cached * prices["cached_input"] + written * prices["cache_write"]) * (2 if long else 1)
        cost += out * prices["output"] * (1.5 if long else 1)
        ttl = detail.get("cache_write_tokens_details") or {}
        if ttl.get("ttl_12h_tokens", 0):
            return {"usage": usage, "cost_usd": None, "price_note": "12 小時快取寫入費率未設定"}
        return {"usage": usage, "cost_usd": round(cost / 1_000_000, 10), "price_note": note}
    except (KeyError, TypeError, ValueError, AttributeError):
        return {"usage": usage, "cost_usd": None, "price_note": "模型費率設定不完整"}


def sse_events(response):
    """讀取 SSE frame；支援 CRLF、多行 data、註解與最後沒有空行的 frame。"""
    lines = []
    for raw in response:
        line = raw.decode("utf-8").rstrip("\r\n")
        if not line:
            if lines:
                payload = "\n".join(lines)
                lines = []
                if payload == "[DONE]":
                    return
                yield json.loads(payload)
        elif line.startswith("data:"):
            lines.append(line[5:].lstrip(" "))
    if lines and "\n".join(lines) != "[DONE]":
        yield json.loads("\n".join(lines))


def stream_responses(base: str, key: str, model: str, prompt: str, emit) -> str:
    req = urllib.request.Request(
        f"{base}/responses", method="POST",
        headers={"content-type": "application/json", "authorization": f"Bearer {key}", "accept": "text/event-stream"},
        data=json.dumps({"model": model, "input": prompt, "max_output_tokens": MAX_TOKENS,
                         "store": False, "stream": True}).encode("utf-8"),
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            for event in sse_events(resp):
                kind = event.get("type", "")
                if kind in ("response.created", "response.in_progress"):
                    emit({"type": "status", "phase": "processing", "message": "API 已受理，模型處理中"})
                elif kind == "response.output_item.added" and event.get("item", {}).get("type") == "reasoning":
                    emit({"type": "status", "phase": "reasoning", "message": "模型推理中，尚未輸出文字"})
                elif kind == "response.output_text.delta":
                    emit({"type": "delta", "text": event.get("delta", "")})
                elif kind in ("response.completed", "response.incomplete", "response.failed"):
                    data = event.get("response") or {}
                    emit({"type": "usage", **usage_info(data, model)})
                    return responses_text(data)
                elif kind == "error":
                    raise llm.LLMError(event.get("message") or "LLM 串流發生錯誤")
        raise llm.LLMError("LLM 串流提前中斷，尚未收到完成事件；用量可能尚未回報")
    except urllib.error.HTTPError as e:
        raise llm.LLMError(f"LLM API 錯誤 {e.code}：{e.read().decode('utf-8', errors='replace')[:500]}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise llm.LLMError(f"連不到 LLM 服務或逾時：{e}") from None
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise llm.LLMError(f"LLM 串流格式看不懂：{e}") from None


def models() -> dict:
    base = llm.provider_info()["model"]
    return {
        "quick": config.get("FUSION_MODEL_QUICK") or base,
        "default": base,
        "complex": config.get("FUSION_MODEL_COMPLEX") or base,
    }


def openai_api(model: str) -> str:
    mode = config.get("FUSION_OPENAI_API", "auto").lower()
    if mode not in ("auto", "responses", "chat-completions"):
        raise llm.LLMError("FUSION_OPENAI_API 請設為 auto、responses 或 chat-completions")
    if mode == "auto":
        return "responses" if "codex" in model.lower() else "chat-completions"
    return mode


def responses_text(data: dict) -> str:
    """REST 回覆的文字在 output 裡；output_text 是 SDK 的便利屬性。"""
    if data.get("status") != "completed":
        detail = data.get("incomplete_details") or data.get("error") or {}
        reason = detail.get("reason") or detail.get("message") or data.get("status") or "缺少 status"
        raise llm.LLMError(f"LLM 回覆未完成：{reason}")
    parts = []
    for item in data.get("output", []):
        if item.get("type") != "message":
            continue
        for block in item.get("content", []):
            if block.get("type") == "refusal":
                raise llm.LLMError("LLM 拒絕了這個請求，請調整題目或額外要求")
            if block.get("type") == "output_text":
                parts.append(block["text"])
    text = "".join(parts)
    if not text.strip():
        raise llm.LLMError("LLM 沒有回覆文字內容，請重試")
    return text


def complete(prompt: str, tier: str, emit=None) -> str:
    """把一段提示送給 .env 設定的 LLM，回傳文字。和 common/llm.py 的 chat() 相同，只是可以依 tier 換模型。"""
    model = models().get(tier) or models()["default"]
    if emit:
        emit({"type": "meta", "model": model, "provider": llm.PROVIDER})
        emit({"type": "status", "phase": "waiting", "message": "已送出請求，等待 API 回應"})
    if llm.PROVIDER == "anthropic":
        key = config.get("ANTHROPIC_API_KEY")
        if not key:
            raise llm.LLMError("沒有設定 ANTHROPIC_API_KEY")
        data = llm._post("https://api.anthropic.com/v1/messages",
                         {"x-api-key": key, "anthropic-version": "2023-06-01"},
                         {"model": model, "max_tokens": MAX_TOKENS,
                          "messages": [{"role": "user", "content": prompt}]}, TIMEOUT)
        if emit:
            emit({"type": "usage", **usage_info(data, model)})
        return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    if llm.PROVIDER == "openai":
        if not model:
            raise llm.LLMError("使用 openai 相容服務時請設定 LLM_MODEL")
        base = config.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        key = config.get("OPENAI_API_KEY", "none")
        if llm._official_openai(base) and key == "none":
            raise llm.LLMError("沒有設定 OPENAI_API_KEY")
        if openai_api(model) == "responses":
            if emit:
                return stream_responses(base, key, model, prompt, emit)
            data = llm._post(f"{base}/responses",
                             {"authorization": f"Bearer {key}"},
                             {"model": model, "input": prompt, "max_output_tokens": MAX_TOKENS,
                              "store": False}, TIMEOUT)
            return responses_text(data)
        data = llm._post(f"{base}/chat/completions",
                         {"authorization": f"Bearer {key}"},
                         {"model": model, "messages": [{"role": "user", "content": prompt}]}, TIMEOUT)
        if emit:
            emit({"type": "usage", **usage_info(data, model)})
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

    def stream_completion(self, prompt: str, tier: str):
        events = queue.Queue()
        stopped = threading.Event()

        def emit(event):
            if stopped.is_set():
                raise llm.LLMError("使用者已中斷連線")
            events.put(event)

        def work():
            try:
                text = complete(prompt, tier, emit=emit)
                emit({"type": "done", "text": text})
            except Exception as e:
                if not stopped.is_set():
                    emit({"type": "error", "message": str(e)})

        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        threading.Thread(target=work, daemon=True).start()
        try:
            while True:
                try:
                    event = events.get(timeout=2)
                except queue.Empty:
                    event = {"type": "heartbeat"}
                self.wfile.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
                self.wfile.flush()
                if event["type"] in ("done", "error"):
                    break
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            stopped.set()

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
        if body.get("stream") is True:
            return self.stream_completion(prompt, tier)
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
