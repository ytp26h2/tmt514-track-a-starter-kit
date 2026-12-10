"""examples/vscode-name-roast 的後端：找函式、挑目標、檢查建議的名字、HTTP 成功與失敗流程。不呼叫付費 API。"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

os.environ["LLM_PROVIDER"] = "dry-run"
os.environ["DATAPACK"] = "data/sample-v0.1"
ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples/vscode-name-roast"
spec = importlib.util.spec_from_file_location("name_roast_server", EXAMPLE / "server.py")
nr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nr)
SAMPLE = (EXAMPLE / "sample/roast-me.cpp").read_text(encoding="utf-8")


def names(code):
    return [(f["name"], f["kind"]) for f in nr.find_functions(code)]


class FindFunctionsTest(unittest.TestCase):
    def test_sample(self):
        self.assertEqual(names(SAMPLE), [("solve", "function"), ("check", "function"), ("isPrime", "function"),
                                         ("f", "function"), ("gcd", "function"), ("main", "function"),
                                         ("go", "lambda")])

    def test_comments_strings_and_macros_are_ignored(self):
        code = ('#define rep(i, n) for (int i = 0; i < (n); i++)\n'
                '// int fake(int x) {\n'
                'const char* s = "int g() {";\n'
                'int main() {\n  rep(i, 3) {\n    if (i) { }\n  }\n  while (check(1)) { }\n}\n')
        self.assertEqual(names(code), [("main", "function")])

    def test_kinds(self):
        code = ("template <class T> vector<T> twice(const vector<T>& v) { return v; }\n"
                "struct Seg {\n  Seg(int n) : n(n), t(4 * n) {}\n  ~Seg() {}\n"
                "  bool operator<(const Seg& o) const { return n < o.n; }\n"
                "  int query(int l, int r) const { return 0; }\n  int n; vector<int> t;\n};\n"
                "auto sq = [](long long x) -> long long { return x * x; };\n")
        self.assertEqual(names(code), [("twice", "function"), ("Seg", "constructor"), ("~Seg", "destructor"),
                                       ("operator<", "operator"), ("query", "function"), ("sq", "lambda")])

    def test_lambda_scope_and_occurrences(self):
        go = next(f for f in nr.find_functions(SAMPLE) if f["name"] == "go")
        occ = nr.occurrences(nr.mask(SAMPLE), "go", *go["scope"])
        self.assertEqual([SAMPLE[s:e] for s, e in occ], ["go", "go", "go"])  # 定義一次、go(go, 0) 兩次


class PickTargetTest(unittest.TestCase):
    def setUp(self):
        self.funcs = nr.find_functions(SAMPLE)

    def pick(self, start, end=None):
        f = nr.pick_target(SAMPLE, self.funcs, start, start if end is None else end)
        return f and f["name"]

    def test_name_only_at_call_site(self):
        i = SAMPLE.index("check(a, 2, 10)")
        self.assertEqual(self.pick(i, i + 5), "check")

    def test_whole_function(self):
        self.assertEqual(self.pick(SAMPLE.index("int isPrime"), SAMPLE.index("return n;\n}") + 11), "isPrime")

    def test_cursor_on_name(self):  # 在名字上按右鍵：游標停在名字上就評那個函式
        self.assertEqual(self.pick(SAMPLE.index("solve(a)") + 2), "solve")
        self.assertEqual(self.pick(SAMPLE.index("go(go, 0)")), "go")
        self.assertEqual(self.pick(SAMPLE.index("best = max(best")), "solve")  # 區域變數 → 外層函式

    def test_cursor_innermost(self):
        self.assertEqual(self.pick(SAMPLE.index("sz[u] += sz[v]")), "go")
        self.assertEqual(self.pick(SAMPLE.index("vector<int> sz")), "main")
        self.assertIsNone(self.pick(SAMPLE.index("#include <vector>")))


class NameProblemTest(unittest.TestCase):
    def problem(self, name, style="camelCase", using_std=True):
        return nr.name_problem(name, "solve", {"best", "isPrime"}, style, using_std)

    def test_rules(self):
        self.assertEqual(self.problem("maxSubarraySum"), "")
        self.assertIn("合法", self.problem("max-sum"))
        self.assertIn("關鍵字", self.problem("class"))
        self.assertIn("一樣", self.problem("solve"))
        self.assertIn("保留", self.problem("__best"))
        self.assertIn("y1", self.problem("y1"))
        self.assertIn("std::count", self.problem("count"))
        self.assertEqual(self.problem("count", using_std=False), "")
        self.assertIn("已經有", self.problem("best"))
        self.assertIn("camelCase", self.problem("max_sum"))
        self.assertIn("snake_case", self.problem("maxSum", style="snake_case"))

    def test_naming_style(self):
        self.assertEqual(nr.naming_style(nr.mask(SAMPLE))[0], "camelCase")
        self.assertEqual(nr.naming_style("int max_sum = 0; v.push_back(max_sum);")[0], "snake_case")


class RoastApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        nr.Handler.log_message = lambda *args: None  # 測試時不印每一筆請求
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), nr.Handler)
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def call(self, path, body=None, headers=None):
        req = urllib.request.Request(self.base + path, method="POST" if body is not None else "GET",
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def roast(self, at, **extra):
        return self.call("/api/roast", {"document": SAMPLE, "selection": [at, at], "fileName": "roast-me.cpp", **extra})

    def test_dry_run(self):
        status, r = self.roast(SAMPLE.index("solve(a)"))
        self.assertEqual(status, 200)
        self.assertTrue(r["ok"] and r["dry_run"])
        self.assertEqual(r["data"]["name"], "solve")
        self.assertEqual([SAMPLE[s:e] for s, e in r["target"]["occurrences"]], ["solve", "solve"])
        self.assertEqual(r["target"]["line"], 10)

    def test_simulated_failures(self):
        at = SAMPLE.index("int f(")
        _, r = self.roast(at, simulate="bad_json")
        self.assertTrue(r["ok"])
        self.assertEqual(r["attempts"], 2)
        _, r = self.roast(at, simulate="timeout")
        self.assertFalse(r["ok"])
        self.assertIn("逾時", r["error"])

    def test_bad_requests(self):
        self.assertEqual(self.roast(SAMPLE.index("vector<int> sz"))[0], 422)  # main 不能改名
        self.assertEqual(self.roast(SAMPLE.index("#include"))[0], 422)  # 不在函式裡
        self.assertEqual(self.call("/api/roast", {"document": "  "})[0], 400)
        self.assertEqual(self.call("/api/health", headers={"Origin": "https://evil.example"})[0], 403)

    def test_retry_when_suggestion_clashes(self):
        """LLM 第一次建議了會和 std::count 撞名的名字 → 程式擋下、帶著錯誤重試 → 第二次通過。"""
        def answer(suggestion):
            return json.dumps({"name": "f", "score": 2, "roast": "一個字母，讀的人只能通靈。",
                               "guess": "某個數學函數", "actual": "回傳 x 的二進位有幾個 1",
                               "reasons": ["f 沒有說明任何事"], "suggestions": [{"name": suggestion, "why": "說清楚在數什麼"}]})
        replies = iter([answer("count"), answer("countSetBits")])
        with mock.patch.object(nr.llm, "PROVIDER", "openai"), \
                mock.patch.object(nr.llm, "chat", side_effect=lambda *a, **k: next(replies)) as chat:
            _, r = self.roast(SAMPLE.index("int f("))
        self.assertTrue(r["ok"], r["error"])
        self.assertEqual(r["attempts"], 2)
        self.assertIn("std::count", r["log"][0])
        self.assertEqual(r["data"]["suggestions"][0]["name"], "countSetBits")
        retry_messages = chat.call_args_list[1].args[1]
        self.assertIn("std::count", retry_messages[-1]["content"])  # 錯誤有告訴模型

    def test_check_name(self):  # 換你取名：程式即時檢查，用 roast 回傳的 naming
        _, r = self.roast(SAMPLE.index("solve(a)"))
        naming = r["naming"]
        self.assertEqual((naming["original"], naming["style"], naming["using_std"]), ("solve", "camelCase", True))
        for name, ok in [("maxSubarraySum", True), ("best", False), ("count", False), ("max_sum", False),
                         ("solve", False), ("", False)]:
            status, c = self.call("/api/check-name", {**naming, "name": name})
            self.assertEqual((status, c["ok"]), (200, ok), name)
        self.assertIn("std::count", self.call("/api/check-name", {**naming, "name": "count"})[1]["problem"])
        self.assertEqual(self.call("/api/check-name", {**naming, "taken": "best", "name": "x"})[0], 400)

    def rate(self, name, **extra):
        at = SAMPLE.index("solve(a)")
        return self.call("/api/rate-name", {"document": SAMPLE, "selection": [at, at], "name": name, **extra})

    def test_rate_name(self):
        status, r = self.rate("maxSubarraySum", reference={"score": 3, "actual": "回傳最大連續子陣列和"})
        self.assertEqual(status, 200)
        self.assertTrue(r["ok"])
        self.assertEqual((r["mine"], r["original"], r["data"]["name"]), ("maxSubarraySum", "solve", "maxSubarraySum"))
        status, r = self.rate("best")  # 程式先擋下，不會呼叫 LLM
        self.assertEqual(status, 422)
        self.assertIn("已經有", r["error"])

    def test_rate_tip_must_not_give_the_answer(self):
        """評使用者的名字時，tip 直接寫出新名字 → 程式擋下重試：給方向，不給答案。"""
        def answer(tip):
            return json.dumps({"name": "maxSum", "score": 6, "comment": "方向對了，但 sum 是哪一段的 sum？",
                               "good": "說出了回傳的是最大值", "tip": tip})
        replies = iter([answer("改成 maxSubarraySum 就完美了"), answer("把「哪一段」的資訊放進名字裡")])
        with mock.patch.object(nr.llm, "PROVIDER", "openai"), \
                mock.patch.object(nr.llm, "chat", side_effect=lambda *a, **k: next(replies)):
            _, r = self.rate("maxSum")
        self.assertTrue(r["ok"], r["error"])
        self.assertEqual(r["attempts"], 2)
        self.assertIn("maxSubarraySum", r["log"][0])

    def test_random_submission(self):
        status, s = self.call("/api/random-submission?seed=3")
        self.assertEqual(status, 200)
        f = s["functions"][s["pick"]]
        self.assertTrue(s["code"].startswith(f"// 資料包 {s['problem']}"))
        self.assertTrue(s["code"][f["start"]:f["end"]].endswith("}"))


class SetupTest(unittest.TestCase):
    """使用者引導：告訴使用者 .env 缺哪些欄位、測試連線、把錯誤翻成該改哪裡。"""

    def status(self, **env):
        keys = ("LLM_PROVIDER", "LLM_MODEL", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL")
        with mock.patch.dict(os.environ, {k: env.get(k, "") for k in keys}):
            return nr.setup_status()

    def test_problems(self):
        self.assertIn("LLM_PROVIDER 還沒設定", self.status()["problems"][0])
        self.assertIn("看不懂", self.status(LLM_PROVIDER="claude")["problems"][0])
        self.assertEqual(self.status(LLM_PROVIDER="anthropic")["problems"], ["缺少 ANTHROPIC_API_KEY"])
        self.assertTrue(self.status(LLM_PROVIDER="anthropic", ANTHROPIC_API_KEY="sk-test")["ready"])
        openai = self.status(LLM_PROVIDER="openai", OPENAI_API_KEY="sk-test")
        self.assertEqual(len(openai["problems"]), 1)
        self.assertIn("LLM_MODEL", openai["problems"][0])
        local = self.status(LLM_PROVIDER="openai", LLM_MODEL="llama3", OPENAI_BASE_URL="http://localhost:11434/v1")
        self.assertTrue(local["ready"])  # 本機 Ollama 不需要金鑰
        filled = self.status(LLM_PROVIDER="anthropic", ANTHROPIC_API_KEY="sk-secret")
        self.assertNotIn("sk-secret", json.dumps(filled))  # 不會把金鑰傳出去
        self.assertTrue(filled["filled"]["ANTHROPIC_API_KEY"])

    def test_llm_test_and_hints(self):
        with mock.patch.dict(os.environ, {"LLM_PROVIDER": "dry-run"}):
            r = nr.llm_test({})
        self.assertFalse(r["ok"])
        self.assertIn("LLM_PROVIDER", r["error"])
        env = {"LLM_PROVIDER": "openai", "LLM_MODEL": "m", "OPENAI_API_KEY": "k", "OPENAI_BASE_URL": ""}
        with mock.patch.dict(os.environ, env), mock.patch.object(nr.llm, "chat", return_value="OK"):
            self.assertTrue(nr.llm_test({})["ok"])
        err = nr.llm.LLMError("LLM API 錯誤 401：Incorrect API key provided")
        with mock.patch.dict(os.environ, env), mock.patch.object(nr.llm, "chat", side_effect=err):
            r = nr.llm_test({})
        self.assertFalse(r["ok"])
        self.assertIn("API key 不對", r["hint"])
        self.assertIn("模型名稱", nr.llm_hint("LLM API 錯誤 404：The model `x` does not exist"))
        self.assertIn("額度", nr.llm_hint("LLM API 錯誤 429：rate limit"))
        self.assertIn("補上", nr.llm_hint("沒有設定 ANTHROPIC_API_KEY"))
        self.assertEqual(nr.llm_hint("（模擬）LLM 呼叫逾時"), "")

    def test_roast_reports_setup(self):
        at = SAMPLE.index("solve(a)")
        r = nr.roast({"document": SAMPLE, "selection": [at, at]})
        self.assertFalse(r["setup"]["ready"])  # 測試時是 dry-run
        self.assertIn("LLM_PROVIDER", r["setup"]["problems"][0])


class VsixTest(unittest.TestCase):
    """make_vsix.py 打出來的 .vsix：格式正確，而且裝好之後（離開 starter kit）後端照樣能跑。"""

    def test_package_and_standalone_backend(self):
        spec = importlib.util.spec_from_file_location("make_vsix", EXAMPLE / "make_vsix.py")
        make_vsix = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(make_vsix)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp).resolve()
            with zipfile.ZipFile(make_vsix.build(tmp / "x.vsix")) as z:
                names = set(z.namelist())
                for must in ("extension.vsixmanifest", "[Content_Types].xml", "extension/package.json", "extension/readme.md",
                             "extension/server.py", "extension/common/llm.py", "extension/media/panel.js",
                             "extension/data/sample-v0.1/problems.jsonl", "extension/LICENSE.txt"):
                    self.assertIn(must, names)
                self.assertFalse([n for n in names if ".env" in n or "__pycache__" in n])  # 不會把金鑰打包進去
                ns = "{http://schemas.microsoft.com/developer/vsx-schema/2011}"
                ident = ET.fromstring(z.read("extension.vsixmanifest")).find(f".//{ns}Identity")
                pkg = json.loads(z.read("extension/package.json"))
                self.assertIn("extension/sample/roast-me.cpp", names)  # 「打開練習檔」
                for walk in pkg["contributes"]["walkthroughs"]:  # 「開始使用」引導頁用到的檔案都有打包
                    for step in walk["steps"]:
                        media = step["media"].get("image") or step["media"].get("markdown")
                        self.assertIn(f"extension/{media}", names, step["id"])
                        for link in re.findall(r"command:([\w.]+)", step["description"]):
                            self.assertIn(link, {c["command"] for c in pkg["contributes"]["commands"]})
                self.assertEqual((ident.get("Id"), ident.get("Version"), ident.get("Publisher")),
                                 (pkg["name"], pkg["version"], pkg["publisher"]))
                types = z.read("[Content_Types].xml").decode()
                for ext in {Path(n).suffix for n in names if n != "[Content_Types].xml"}:
                    self.assertIn(f'Extension="{ext}"', types)
                z.extractall(tmp)
            script = ("import importlib.util, json, sys\n"
                      "s = importlib.util.spec_from_file_location('srv', sys.argv[1])\n"
                      "m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
                      "r = m.roast({'document': 'int twice(int x) { return x * 2; }', 'selection': [5, 5]})\n"
                      "print(json.dumps({'common': str(m.COMMON), 'problems': len(m.DATA.problems), 'ok': r['ok'],"
                      " 'name': r['target']['name'], 'sub': bool(m.random_submission(1)['functions'])}))\n")
            env = {k: v for k, v in os.environ.items() if not k.startswith(("LLM_", "YTP_", "DATAPACK"))}
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            run = subprocess.run([sys.executable, "-c", script, str(tmp / "extension/server.py")], cwd=tmp, env=env,
                                 capture_output=True, text=True, timeout=60)
            self.assertEqual(run.returncode, 0, run.stderr)
            info = json.loads(run.stdout.strip().splitlines()[-1])
            self.assertEqual(Path(info["common"]), tmp / "extension/common")  # 用的是打包在裡面的 common/
            self.assertEqual((info["problems"], info["ok"], info["name"], info["sub"]), (10, True, "twice", True))


if __name__ == "__main__":
    unittest.main()
