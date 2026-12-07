"""Fusion Lab 的 OpenAI REST 契約與 HTTP 成功／失敗流程；不呼叫付費 API。"""
import importlib.util
import io
import json
import os
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

os.environ["LLM_PROVIDER"] = "dry-run"
os.environ["DATAPACK"] = "data/sample-v0.1"
ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("fusion_lab_serve", ROOT / "examples/fusion-lab/serve.py")
fusion = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fusion)


def response(*texts):
    return {"status": "completed", "output": [
        {"type": "reasoning", "summary": []},
        {"type": "message", "content": [{"type": "output_text", "text": t} for t in texts]},
    ]}


class FusionOpenAITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), fusion.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.object(fusion.llm, "PROVIDER", "openai"))
        stack.enter_context(mock.patch.object(fusion.llm, "MODEL", "gpt-5.3-codex"))
        stack.enter_context(mock.patch.dict(os.environ, {
            "OPENAI_API_KEY": "test-key", "OPENAI_BASE_URL": "https://api.openai.com/v1",
            "FUSION_OPENAI_API": "auto", "FUSION_MODEL_QUICK": "", "FUSION_MODEL_COMPLEX": "",
            "FUSION_PRICING_JSON": "",
        }))

    def req(self, body=None):
        path = "/api/health" if body is None else "/api/llm"
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_codex_request_and_rest_output(self):
        with mock.patch.object(fusion.llm, "_post", return_value=response("{\"hint\":", "\"先想邊界\"}")) as post:
            status, data = self.req({"prompt": "給我一個提示"})
        self.assertEqual((status, data), (200, {"text": '{"hint":"先想邊界"}'}))
        url, headers, body, timeout = post.call_args.args
        self.assertEqual(url, "https://api.openai.com/v1/responses")
        self.assertEqual(headers["authorization"], "Bearer test-key")
        self.assertEqual(body, {"model": "gpt-5.3-codex", "input": "給我一個提示",
                                "max_output_tokens": fusion.MAX_TOKENS, "store": False})
        self.assertEqual(timeout, fusion.TIMEOUT)

    def test_explicit_responses_and_tier(self):
        with mock.patch.dict(os.environ, {"FUSION_OPENAI_API": "responses", "FUSION_MODEL_QUICK": "quick-model",
                                          "OPENAI_BASE_URL": "http://localhost:1234/v1/"}), \
                mock.patch.object(fusion.llm, "_post", return_value=response("ok")) as post:
            self.assertEqual(fusion.complete("p", "quick"), "ok")
        self.assertEqual(post.call_args.args[0], "http://localhost:1234/v1/responses")
        self.assertEqual(post.call_args.args[2]["model"], "quick-model")

    def test_legacy_chat_completions(self):
        with mock.patch.object(fusion.llm, "MODEL", "chat-model"), \
                mock.patch.object(fusion.llm, "_post", return_value={"choices": [{"message": {"content": "ok"}}]}) as post:
            self.assertEqual(fusion.complete("p", "default"), "ok")
        self.assertTrue(post.call_args.args[0].endswith("/chat/completions"))
        self.assertEqual(post.call_args.args[2]["messages"], [{"role": "user", "content": "p"}])

    def test_auto_selects_endpoint_per_tier(self):
        with mock.patch.dict(os.environ, {"FUSION_MODEL_QUICK": "chat-model", "FUSION_MODEL_COMPLEX": "gpt-5.3-codex"}), \
                mock.patch.object(fusion.llm, "_post", side_effect=[
                    {"choices": [{"message": {"content": "quick"}}]}, response("complex"),
                ]) as post:
            self.assertEqual(fusion.complete("p", "quick"), "quick")
            self.assertEqual(fusion.complete("p", "complex"), "complex")
        self.assertEqual([c.args[0].rsplit("/v1/", 1)[1] for c in post.call_args_list],
                         ["chat/completions", "responses"])

    def test_unfinished_refused_and_empty_outputs_fail(self):
        cases = [
            ({"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}}, "max_output_tokens"),
            ({"status": "failed", "error": {"message": "provider failed"}}, "provider failed"),
            ({"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal"}]}]}, "拒絕"),
            (response(), "沒有回覆文字"),
        ]
        for upstream, error in cases:
            with self.subTest(error=error), mock.patch.object(fusion.llm, "_post", return_value=upstream):
                status, data = self.req({"prompt": "p"})
            self.assertEqual(status, 502)
            self.assertIn(error, data["error"])
            self.assertNotIn("text", data)

    def test_missing_key_and_invalid_mode_do_not_call_api(self):
        for env, error in [({"OPENAI_API_KEY": ""}, "OPENAI_API_KEY"),
                           ({"FUSION_OPENAI_API": "typo"}, "FUSION_OPENAI_API")]:
            with self.subTest(error=error), mock.patch.dict(os.environ, env), \
                    mock.patch.object(fusion.llm, "_post") as post:
                status, data = self.req({"prompt": "p"})
                post.assert_not_called()
            self.assertEqual(status, 502)
            self.assertIn(error, data["error"])

    def test_api_error_is_reported(self):
        with mock.patch.object(fusion.llm, "_post", side_effect=fusion.llm.LLMError("LLM API 錯誤 401：invalid api key")) as post:
            status, data = self.req({"prompt": "p"})
        self.assertEqual(status, 502)
        self.assertIn("401", data["error"])
        post.assert_called_once()

    def test_health_does_not_expose_key(self):
        status, data = self.req()
        self.assertEqual(status, 200)
        self.assertFalse(data["dry_run"])
        self.assertNotIn("test-key", json.dumps(data))

    def test_cached_reasoning_and_cache_write_cost(self):
        data = {"usage": {"input_tokens": 1000, "output_tokens": 500,
                          "input_tokens_details": {"cached_tokens": 400, "cache_write_tokens": 100},
                          "output_tokens_details": {"reasoning_tokens": 300}}}
        info = fusion.usage_info(data, "gpt-6.1-sol")
        self.assertEqual(info["usage"]["total_tokens"], 1500)
        self.assertEqual(info["usage"]["reasoning_tokens"], 300)
        self.assertAlmostEqual(info["cost_usd"], (500 * 2 + 400 * .1 + 100 * 2.5 + 500 * 10) / 1e6)

    def test_long_context_and_nonstandard_tier(self):
        data = {"usage": {"input_tokens": 300000, "output_tokens": 1000}}
        self.assertAlmostEqual(fusion.usage_info(data, "gpt-6.1-sol")["cost_usd"], 1.215)
        data["service_tier"] = "priority"
        self.assertIsNone(fusion.usage_info(data, "gpt-6.1-sol")["cost_usd"])

    def test_unknown_usage_and_prices_are_not_zero(self):
        self.assertIsNone(fusion.usage_info({}, "gpt-6.1-sol")["cost_usd"])
        data = {"usage": {"input_tokens": 100, "output_tokens": 50}}
        self.assertIsNone(fusion.usage_info(data, "other-model")["cost_usd"])
        with mock.patch.dict(os.environ, {"OPENAI_BASE_URL": "https://other.example/v1"}):
            self.assertIsNone(fusion.usage_info(data, "gpt-6.1-sol")["cost_usd"])

    def test_custom_prices_and_invalid_prices(self):
        data = {"usage": {"input_tokens": 1000, "output_tokens": 1000}}
        with mock.patch.dict(os.environ, {"FUSION_PRICING_JSON": '{"custom":{"input":1,"output":3}}'}):
            self.assertAlmostEqual(fusion.usage_info(data, "custom")["cost_usd"], .004)
        for prices in ('broken', '{"custom":{"input":1}}', '{"custom":{"input":-1,"output":2}}'):
            with self.subTest(prices=prices), mock.patch.dict(os.environ, {"FUSION_PRICING_JSON": prices}):
                self.assertIsNone(fusion.usage_info(data, "custom")["cost_usd"])

    def test_sse_frames_comments_and_multiline(self):
        raw = b': keepalive\r\ndata: {"type":\r\ndata: "response.created"}\r\n\r\ndata: [DONE]\r\n\r\n'
        self.assertEqual(list(fusion.sse_events(io.BytesIO(raw))), [{"type": "response.created"}])
        self.assertEqual(list(fusion.sse_events(io.BytesIO(b'data: {"type":"last"}'))), [{"type": "last"}])

    def test_response_stream_events_and_usage(self):
        done = response("提示")
        done["usage"] = {"input_tokens": 100, "output_tokens": 50}
        events = [
            {"type": "response.created"},
            {"type": "response.output_item.added", "item": {"type": "reasoning"}},
            {"type": "response.output_text.delta", "delta": "提"},
            {"type": "response.output_text.delta", "delta": "示"},
            {"type": "response.completed", "response": done},
        ]
        stream = io.BytesIO(b''.join(('data: ' + json.dumps(e) + '\n\n').encode() for e in events))
        received = []
        with mock.patch.object(fusion.urllib.request, "urlopen", return_value=stream) as opened:
            text = fusion.complete("p", "default", emit=received.append)
        self.assertEqual(text, "提示")
        sent = json.loads(opened.call_args.args[0].data)
        self.assertTrue(sent["stream"])
        self.assertFalse(sent["store"])
        self.assertIn("reasoning", [e.get("phase") for e in received])
        self.assertEqual(''.join(e["text"] for e in received if e["type"] == "delta"), "提示")
        self.assertEqual(received[-1]["usage"]["total_tokens"], 150)

    def test_incomplete_stream_preserves_billable_usage(self):
        event = {"type": "response.incomplete", "response": {
            "status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
            "usage": {"input_tokens": 100, "output_tokens": 16000},
        }}
        received = []
        with mock.patch.object(fusion.urllib.request, "urlopen", return_value=io.BytesIO(('data: ' + json.dumps(event) + '\n\n').encode())):
            with self.assertRaisesRegex(fusion.llm.LLMError, "max_output_tokens"):
                fusion.complete("p", "default", emit=received.append)
        self.assertEqual(received[-1]["usage"]["output_tokens"], 16000)

    def test_stream_disconnect_and_invalid_frame(self):
        for raw in (b'data: {"type":"response.created"}\n\n', b'data: broken\n\n'):
            with self.subTest(raw=raw), mock.patch.object(fusion.urllib.request, "urlopen", return_value=io.BytesIO(raw)):
                with self.assertRaises(fusion.llm.LLMError):
                    fusion.complete("p", "default", emit=lambda e: None)

    def test_http_stream_flushes_before_completion(self):
        release = threading.Event()

        def fake_stream(base, key, model, prompt, emit):
            emit({"type": "delta", "text": "即時"})
            if not release.wait(timeout=5):
                raise AssertionError("串流沒有即時送出")
            emit({"type": "usage", "usage": {"input_tokens": 10, "output_tokens": 5}, "cost_usd": None})
            return "即時提示"

        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/llm",
                                         data=json.dumps({"prompt": "p", "stream": True}).encode(),
                                         headers={"Content-Type": "application/json"})
        try:
            with mock.patch.object(fusion, "stream_responses", side_effect=fake_stream), urllib.request.urlopen(request, timeout=5) as resp:
                self.assertIn("application/x-ndjson", resp.headers["Content-Type"])
                received = []
                while not any(e["type"] == "delta" for e in received):
                    received.append(json.loads(resp.readline()))
                self.assertFalse(release.is_set())
                release.set()
                received.extend(json.loads(line) for line in resp)
        finally:
            release.set()
        self.assertEqual(received[-1], {"type": "done", "text": "即時提示"})
        self.assertEqual(len([e for e in received if e["type"] == "usage"]), 1)
        self.assertNotIn("test-key", json.dumps(received))

    def test_http_stream_heartbeat_and_error(self):
        release = threading.Event()

        def fake_stream(base, key, model, prompt, emit):
            if not release.wait(timeout=5):
                raise AssertionError("沒有收到 heartbeat")
            raise fusion.llm.LLMError("LLM API 錯誤 401：invalid api key")

        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/llm",
                                         data=json.dumps({"prompt": "p", "stream": True}).encode(),
                                         headers={"Content-Type": "application/json"})
        try:
            with mock.patch.object(fusion, "stream_responses", side_effect=fake_stream), urllib.request.urlopen(request, timeout=5) as resp:
                received = []
                while not any(e["type"] == "heartbeat" for e in received):
                    received.append(json.loads(resp.readline()))
                release.set()
                received.extend(json.loads(line) for line in resp)
        finally:
            release.set()
        self.assertEqual(received[-1]["type"], "error")
        self.assertIn("401", received[-1]["message"])
        self.assertFalse(any(e["type"] == "done" for e in received))


if __name__ == "__main__":
    unittest.main()
