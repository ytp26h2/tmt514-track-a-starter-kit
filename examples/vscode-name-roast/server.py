#!/usr/bin/env python3
"""
函式命名銳評：VS Code 擴充套件範例的本機後端（只用 Python 標準函式庫）。

    python3 examples/vscode-name-roast/server.py      → http://127.0.0.1:8791

通常不用手動開：擴充套件找不到後端時會自己啟動這支程式。
LLM 設定讀 starter kit 根目錄的 .env（和 server/app.py 同一份）；沒設定就是 dry-run。

從 .vsix 安裝時（make_vsix.py 打包），這支程式和 common/、data/sample-v0.1/ 一起被複製到 VS Code 的擴充套件資料夾，
這時改用打包在旁邊的 common/；.env 由擴充套件用環境變數 YTP_ENV_FILE 告訴這裡（見 common/config.py）。

一次銳評的流程（規範三）：
  1. 程式找出你選的是哪個函式、名字是什麼、在檔案裡怎麼被呼叫（不靠 LLM）
  2. 呼叫 LLM，要求固定格式的 JSON：分數、一句銳評、理由、更好的名字
  3. 程式檢查 LLM 建議的名字：合法識別字、不是關鍵字、不和檔案裡的名字或標準函式庫撞名、
     沿用原本的命名風格；不合格就把錯誤告訴 LLM 重試（common/llm.py 的 call_json）

面板上的「換你取名」：使用者先打自己想的名字，程式即時檢查（同一套規則）；送出後 LLM 用同一把尺評分，
程式再檢查評語沒有直接寫出新名字（給方向，不給答案）。

API：
  GET  /api/health              後端與 LLM 狀態
  POST /api/roast               {document, selection: [起, 迄], fileName?, simulate?} → 銳評
  POST /api/check-name          {name, original, taken, style, using_std}（roast 回傳的 naming）→ 能不能用（不呼叫 LLM）
  POST /api/rate-name           {document, selection, name, reference?: {score, actual}} → LLM 評使用者取的名字
  GET  /api/random-submission   從資料包抽一份含自訂函式的 C++ 提交（規範二）
  POST /api/llm-test            真的呼叫一次 LLM，確認 .env 的金鑰、模型、網路都沒問題
  （/api/health 的 setup 欄位：用哪一份 .env、缺哪些欄位；只回報有沒有填，不回傳金鑰）
位置一律以 Python 字串的 code point 計算；擴充套件負責和 VS Code 的 UTF-16 位置互換。
"""
from __future__ import annotations

import json
import random
import re
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
# 在 starter kit 裡：用根目錄的 common/；從 .vsix 安裝：用打包在旁邊的 common/
COMMON = ROOT / "common" if (ROOT / "common" / "llm.py").is_file() else HERE / "common"
sys.path.insert(0, str(COMMON))
import config  # noqa: E402  讀 .env（預設 starter kit 根目錄；YTP_ENV_FILE 可以指定別的）
import datapack  # noqa: E402
import llm  # noqa: E402
from datapack import DataPack  # noqa: E402


def load_datapack() -> DataPack:
    """DATAPACK 的相對路徑以 .env 所在的資料夾為準；找不到就用預設的資料包（.vsix 裡是 10 題的小資料包）。"""
    want = config.get("DATAPACK")
    if want:
        for base in (config.ENV_FILE.parent, config.ROOT):
            if (base / want / "problems.jsonl").is_file():
                return DataPack((base / want).resolve())
    return DataPack(datapack.DEFAULT)


HOST = "127.0.0.1"
PORT = int(config.get("ROAST_PORT", "8791"))
DATA = load_datapack()
MAX_DOCUMENT = 200_000

# ---------------------------------------------------------------------------
# 名字的規則（給程式檢查用）
# ---------------------------------------------------------------------------
KEYWORDS = set("""
alignas alignof and and_eq asm auto bitand bitor bool break case catch char char8_t char16_t char32_t class compl
concept const consteval constexpr constinit const_cast continue co_await co_return co_yield decltype default delete do
double dynamic_cast else enum explicit export extern false float for friend goto if inline int long mutable namespace
new noexcept not not_eq nullptr operator or or_eq private protected public register reinterpret_cast requires return
short signed sizeof static static_assert static_cast struct switch template this thread_local throw true try typedef
typeid typename union unsigned using virtual void volatile wchar_t while xor xor_eq""".split())

# <cmath>、<cstring> 這些 C 函式庫放在全域的名字：自己再定義一個同名的，常常直接編譯錯誤（競程經典的坑：y1）
GLOBAL_C_NAMES = set("""
abs div exp log log2 log10 pow sqrt cbrt floor ceil round trunc fmod hypot sin cos tan time clock rand srand exit
index rindex y0 y1 yn j0 j1 jn gamma signbit isnan isinf""".split())

# 有 using namespace std 時，這些名字會和 std:: 的東西撞名（呼叫時可能變成「ambiguous」）
STD_NAMES = set("""
accumulate all_of any_of array begin binary_search bitset count count_if data deque distance empty end equal fill
find find_if function gcd greater hash includes iota left less lcm list lower_bound map max max_element merge min
min_element minmax move multiset next none_of pair partition plus minus prev priority_queue queue rank reverse
right rotate search set size sort stable_sort stack string swap tuple unique upper_bound vector""".split())

# 判斷命名風格時略過的標準函式庫名字（它們不是這份程式的作者取的）
_STD_SNAKE = set("""
push_back pop_back emplace_back push_front pop_front emplace lower_bound upper_bound sync_with_stdio max_element
min_element next_permutation prev_permutation nth_element partial_sum make_pair make_tuple to_string unordered_map
unordered_set priority_queue numeric_limits is_sorted all_of any_of none_of find_if count_if remove_if for_each
stable_sort binary_search equal_range set_intersection set_union back_inserter random_device mt19937_64
uniform_int_distribution steady_clock high_resolution_clock time_since_epoch shrink_to_fit""".split())

SPECIFIERS = {"inline", "static", "constexpr", "consteval", "explicit", "virtual", "friend", "extern", "template",
              "public", "private", "protected"}
NOT_A_FUNCTION = {"return", "if", "else", "while", "for", "switch", "case", "do", "new", "delete", "throw",
                  "sizeof", "goto", "co_return", "co_yield", "co_await", "typedef", "using"}
IDENT = re.compile(r"[A-Za-z_]\w*")

# ---------------------------------------------------------------------------
# 找出 C++ 檔案裡的函式（啟發式，不需要編譯器）
# ---------------------------------------------------------------------------
_MASK_RE = re.compile(r"""
    //[^\n]*                           # 單行註解
  | /\*.*?\*/                          # 區塊註解
  | "(?:\\.|[^"\\\n])*"                # 字串
  | '(?:\\.|[^'\\\n])*'                # 字元
  | ^[ \t]*\#(?:\\\n|[^\n])*           # 前置處理指令（行尾 \ 可以接到下一行）
""", re.S | re.M | re.X)

# 參數列 ) 之後、函式主體 { 之前可以出現的東西
_TAIL_RE = re.compile(r"""\s*
    (?:(?:const|volatile|noexcept(?:\s*\([^()]*\))?|override|final|mutable|constexpr|throw\s*\(\s*\)|&&|&)\s*)*
    (?:->\s*(?:::|[^{;:])+)?           # 尾置回傳型別：-> long long
    (?:(?:override|final)\s*)*
    (?::(?!:)\s*[^{;]+)?               # 建構子的初始化列表：: a(x), b(0)
    \s*""", re.S | re.X)
_NAME_RE = re.compile(r"(~?[A-Za-z_]\w*(?:\s*::\s*~?[A-Za-z_]\w*)*)\s*$")
_OPERATOR_RE = re.compile(r"\boperator\b\s*\S*\s*$")
_LAMBDA_RE = re.compile(r"(?<![\w.>])([A-Za-z_]\w*)\s*=\s*\[[^\[\]]*\]")


def mask(code: str) -> str:
    """把註解、字串、字元常數、前置處理指令換成空白（保留換行與長度），後面的分析才不會被它們騙。"""
    return _MASK_RE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), code)


def _brace_pairs(s: str) -> dict[int, int]:
    stack, pairs = [], {}
    for i, c in enumerate(s):
        if c == "{":
            stack.append(i)
        elif c == "}" and stack:
            pairs[stack.pop()] = i
    return pairs


def _close_paren(s: str, i: int) -> int:
    depth = 0
    for j in range(i, len(s)):
        if s[j] == "(":
            depth += 1
        elif s[j] == ")":
            depth -= 1
            if depth == 0:
                return j
    return -1


def _words(text: str) -> set[str]:
    return set(IDENT.findall(text))


def _parse_header(h: str, in_function: bool) -> dict | None:
    """h 是 { 前面那一段（已遮掉註解與字串）。是函式或具名 lambda 的開頭就回傳資訊，否則回傳 None。"""
    m = _LAMBDA_RE.search(h)
    if m:  # 具名 lambda：auto dfs = [&](int u) -> void {
        if _words(h[:m.start(1)]) & NOT_A_FUNCTION:
            return None
        rest = h[m.end():].lstrip()
        if rest.startswith("("):
            j = _close_paren(rest, 0)
            if j < 0:
                return None
            rest = rest[j + 1:]
        if not _TAIL_RE.fullmatch(rest):
            return None
        return {"name": m.group(1), "qualified": m.group(1), "kind": "lambda", "name_at": m.start(1)}
    if in_function:  # 函式裡面不能再定義函式，像 rep(i, n) { 這種是巨集，不算
        return None
    for i, ch in enumerate(h):
        if ch != "(":
            continue
        before = h[:i]
        j = _close_paren(h, i)
        if j < 0 or not _TAIL_RE.fullmatch(h[j + 1:]):
            continue
        op = _OPERATOR_RE.search(before)
        if op:
            if _words(before[:op.start()]) & NOT_A_FUNCTION:
                return None
            name = re.sub(r"\s+", " ", op.group(0)).strip()
            return {"name": name, "qualified": name, "kind": "operator", "name_at": op.start()}
        nm = _NAME_RE.search(before)
        if not nm:
            continue
        qualified = re.sub(r"\s+", "", nm.group(1))
        parts = qualified.split("::")
        name = parts[-1]
        if name.lstrip("~") in KEYWORDS:
            continue
        prefix = before[:nm.start(1)]
        if _words(prefix) & NOT_A_FUNCTION:
            return None
        return_type = _words(re.sub(r"template\s*<[^<>]*(?:<[^<>]*>[^<>]*)*>", " ", prefix)) - SPECIFIERS
        if name.startswith("~"):
            kind = "destructor"
        elif (len(parts) >= 2 and parts[-1] == parts[-2]) or not return_type:
            kind = "constructor"
        else:
            kind = "function"
        last = re.search(r"~?[A-Za-z_]\w*$", nm.group(1))
        return {"name": name, "qualified": qualified, "kind": kind, "name_at": nm.start(1) + last.start()}
    return None


def find_functions(code: str, masked: str | None = None) -> list[dict]:
    """回傳檔案裡每個函式定義與具名 lambda：名字、種類、範圍（start～end）、名字的位置。"""
    masked = mask(code) if masked is None else masked
    pairs = _brace_pairs(masked)
    funcs, outer = [], []  # outer：目前位置外層的函式主體結束位置
    for open_ in sorted(pairs):
        while outer and open_ > outer[-1]:
            outer.pop()
        b = max(masked.rfind(";", 0, open_), masked.rfind("{", 0, open_), masked.rfind("}", 0, open_)) + 1
        header = masked[b:open_]
        info = _parse_header(header, in_function=bool(outer))
        if not info:
            continue
        start = b + len(header) - len(header.lstrip())
        close = pairs[open_]
        f = {**info, "start": start, "open": open_, "end": close + 1, "name_pos": b + info["name_at"],
             "signature": " ".join(code[start:open_].split())}
        del f["name_at"]
        if f["kind"] == "lambda":  # lambda 的名字只在它所在的區塊裡有效
            blocks = [(o, c) for o, c in pairs.items() if o < start and c > close]
            f["scope"] = (start, max(blocks)[1] + 1 if blocks else len(code))
        else:
            f["scope"] = (0, len(code))
            outer.append(close)
        funcs.append(f)
    return funcs


def _word_at(document: str, pos: int) -> str:
    a = b = pos
    while a > 0 and (document[a - 1].isalnum() or document[a - 1] == "_"):
        a -= 1
    while b < len(document) and (document[b].isalnum() or document[b] == "_"):
        b += 1
    return document[a:b]


def pick_target(document: str, funcs: list[dict], start: int, end: int) -> dict | None:
    """依照選取範圍挑出要銳評的函式：選了名字（或游標停在名字上）、選了一段、或游標放在函式裡。"""
    sel = document[start:end].strip() if start != end else _word_at(document, start)
    if IDENT.fullmatch(sel):
        same = [f for f in funcs if f["name"] == sel]
        here = [f for f in same if f["start"] <= start < f["end"]]
        if here:
            return max(here, key=lambda f: f["start"])
        if same:
            return same[0]
    if start != end:
        heads = [f for f in funcs if start <= f["name_pos"] < end]
        if heads:
            return min(heads, key=lambda f: f["name_pos"])
    around = [f for f in funcs if f["start"] <= start <= f["end"]]
    return max(around, key=lambda f: f["start"]) if around else None


def rename_blocked(f: dict) -> str:
    if f["name"] == "main":
        return "main 是 C++ 規定的程式進入點，名字不能改。選另一個函式，或把游標放進 main 裡的具名 lambda。"
    if f["kind"] == "operator":
        return f"{f['name']} 是運算子多載，名字是語言規定的，沒得改。"
    if f["kind"] in ("constructor", "destructor"):
        return f"{f['name']} 看起來是建構子或解構子，名字跟著類別走；要改請改類別名稱。"
    return ""


def occurrences(masked: str, name: str, lo: int, hi: int) -> list[tuple[int, int]]:
    """lo～hi 範圍裡所有叫 name 的識別字（註解、字串、std::name 不算）。"""
    pat = re.compile(r"(?<![\w~])(?<!std::)" + re.escape(name) + r"(?!\w)")
    return [(m.start(), m.end()) for m in pat.finditer(masked, lo, hi)]


def naming_style(masked: str) -> tuple[str, list[str]]:
    """這份程式自己取的多字名字用 snake_case 還是 camelCase。"""
    snake, camel = [], []
    for w in sorted(_words(masked)):
        if (w in KEYWORDS or w in STD_NAMES or w in _STD_SNAKE or w.startswith("_") or w.endswith("_t")
                or w.isupper()):
            continue
        if re.search(r"[a-z0-9]_[a-z]", w):
            snake.append(w)
        elif re.search(r"[a-z][A-Z]", w):
            camel.append(w)
    if snake and not camel:
        return "snake_case", snake[:3]
    if camel and not snake:
        return "camelCase", camel[:3]
    return ("mixed" if snake else "unknown"), (snake[:2] + camel[:2])


def name_problem(name: str, original: str, taken: set[str], style: str, using_std: bool) -> str:
    """建議的新名字有什麼問題；沒問題回傳空字串。"""
    if not IDENT.fullmatch(name):
        return f"「{name}」不是合法的 C++ 識別字"
    if name in KEYWORDS:
        return f"{name} 是 C++ 關鍵字"
    if name == original:
        return f"{name} 和原本的名字一樣"
    if name.startswith("__") or re.match(r"_[A-Z]", name):
        return f"{name} 是保留給編譯器和標準函式庫的寫法（__ 開頭或 _ 接大寫）"
    if name in GLOBAL_C_NAMES:
        return f"{name} 會和 C 標準函式庫的全域名稱撞名（像 <cmath> 的 y1、pow）"
    if using_std and name in STD_NAMES:
        return f"檔案裡有 using namespace std，{name} 會和 std::{name} 撞名"
    if name in taken:
        return f"檔案裡已經有叫 {name} 的東西了"
    if style == "snake_case" and re.search(r"[a-z][A-Z]", name):
        return f"{name} 是 camelCase，但這份程式用 snake_case"
    if style == "camelCase" and re.search(r"[a-z0-9]_[a-z]", name):
        return f"{name} 是 snake_case，但這份程式用 camelCase"
    return ""


def problem_for(file_name: str, document: str) -> dict | None:
    """檔名是題號（CF1005B.cpp）或開頭註解寫了題號時，從資料包找出題目。"""
    m = re.search(r"(?:CF)?(\d{3,4}[A-Z]\d?)", file_name or "", re.I)
    if not m:
        m = re.search(r"CF(\d{3,4}[A-Z]\d?)", "\n".join(document.splitlines()[:3]))
    return DATA.problem(f"CF{m.group(1).upper()}") if m else None


# ---------------------------------------------------------------------------
# LLM：固定格式＋程式檢查
# ---------------------------------------------------------------------------
STYLE = "使用繁體中文，用台灣資訊科系常見的說法。對象是有程式競賽基礎的高中生。"

SYSTEM = f"""你是嘴很毒、但每句話都講得出道理的資深競程隊友，專門銳評「函式名稱」取得好不好。
規則：
- 只評名字：看名字能不能讓讀的人不看本體就知道它做什麼、回傳什麼、會不會改到東西。不要評演算法、效率或排版。
- guess：假裝你只看得到函式簽名（回傳型別、名字、參數），猜它在做什麼。一句話。
- actual：讀完本體後，用一句話說它實際做什麼；有回傳值就說回傳的是什麼，會修改參數或外部變數也要說。
- score：1～10 的整數。10＝看名字就懂而且不會誤導。名字和實際行為不符（例如叫 check 卻會修改陣列、叫 isX 卻不是回傳真假）要重扣。
- roast：一句犀利的銳評，最多 60 字。對事不對人，可以幽默，不要罵人。
- reasons：1～3 點理由，具體指出名字的哪個部分清楚、哪個部分誤導或資訊不足。
- suggestions：0～3 個更好的名字（score ≥ 9 可以給空陣列），每個是 {{"name": "新名字", "why": "一句理由"}}。
  名字必須是合法的 C++ 識別字，沿用這份程式的命名風格，不可以和檔案裡已經有的名字、C++ 關鍵字或標準函式庫撞名。
- dfs、gcd、lcm 這種約定俗成的短名，只要和實際行為相符就可以給高分；solve、work、check、calc、f 這種看不出內容的要扣分。
{STYLE}"""

SCHEMA = {"name": "str", "score": "int", "roast": "str", "guess": "str", "actual": "str",
          "reasons": "list[str]", "suggestions": "list"}

STYLE_LABEL = {"snake_case": "snake_case", "camelCase": "camelCase",
               "mixed": "混用（建議的名字兩種都可以）", "unknown": "看不出來（多半是單字或縮寫）"}


def _clean_name(s: str) -> str:
    return s.strip().strip("`").removesuffix("()").strip()


def make_check(original: str, taken: set[str], style: str, using_std: bool):
    """extra_check：LLM 的輸出通過欄位檢查後，再由程式檢查內容；回傳的錯誤會交給 LLM 重試。"""
    def check(d: dict) -> list[str]:
        errs = []
        d["name"] = _clean_name(d["name"])
        if d["name"] != original:
            errs.append(f"name 必須是 {original}（你評的是 {d['name']}）")
        if not 1 <= d["score"] <= 10:
            errs.append("score 必須是 1～10 的整數")
        if len(d["roast"]) > 80:
            errs.append("roast 太長，最多 60 字")
        if not 1 <= len(d["reasons"]) <= 3:
            errs.append("reasons 要 1～3 點")
        sug = d["suggestions"]
        if len(sug) > 3:
            errs.append("suggestions 最多 3 個")
        if d["score"] <= 7 and not sug:
            errs.append("score ≤ 7 時至少要給 1 個更好的名字")
        seen = set()
        for s in sug:
            if not (isinstance(s, dict) and isinstance(s.get("name"), str) and isinstance(s.get("why"), str)
                    and s["why"].strip()):
                errs.append('suggestions 的每一項都要是 {"name": 字串, "why": 字串}')
                continue
            s["name"] = _clean_name(s["name"])
            problem = name_problem(s["name"], original, taken, style, using_std)
            if problem:
                errs.append(f"建議的名字不能用：{problem}")
            if s["name"] in seen:
                errs.append(f"建議的名字 {s['name']} 重複了")
            seen.add(s["name"])
        return errs
    return check


def dry_run_example(original: str, taken: set[str], style: str, using_std: bool) -> dict:
    base = "name_that_says_what_it_does" if style == "snake_case" else "nameThatSaysWhatItDoes"
    name, k = base, 2
    while name_problem(name, original, taken, style, using_std):
        name, k = f"{base}{k}", k + 1
    return {"name": original, "score": 4,
            "roast": "（dry-run 範例）還沒接上模型，這句是假的。按面板上的「設定 LLM」，就能聽到真的銳評。",
            "guess": f"（dry-run）只看簽名，讀的人會以為 {original} 在……",
            "actual": "（dry-run）讀完本體，它其實在……",
            "reasons": ["（dry-run）這裡會具體說明名字哪裡清楚、哪裡誤導"],
            "suggestions": [{"name": name, "why": "（dry-run）這裡會是模型建議的名字與理由"}]}


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _line(document: str, pos: int) -> int:
    return document.count("\n", 0, pos) + 1


def _prepare(body: dict) -> dict:
    """roast 與 rate-name 共用：從整份檔案和游標位置找出要評的函式，以及檢查名字需要的資訊。"""
    document = body.get("document")
    if not isinstance(document, str) or not document.strip():
        raise ApiError(400, "檔案是空的")
    if len(document) > MAX_DOCUMENT:
        raise ApiError(413, "檔案太大（超過 20 萬字元），請把要評的函式複製到新檔案再試")
    try:
        start, end = sorted(max(0, min(len(document), int(x))) for x in (body.get("selection") or [0, 0])[:2])
    except (TypeError, ValueError):
        raise ApiError(400, "selection 要是 [起, 迄] 兩個整數") from None

    masked = mask(document)
    funcs = find_functions(document, masked)
    target = pick_target(document, funcs, start, end)
    if not target:
        raise ApiError(422, "找不到函式：請選取整個函式、只選函式名稱，或把游標放在函式裡面。")
    blocked = rename_blocked(target)
    if blocked:
        raise ApiError(422, blocked)
    name = target["name"]
    style, style_examples = naming_style(masked)
    return {"document": document, "masked": masked, "target": target, "name": name,
            "occ": occurrences(masked, name, *target["scope"]),
            "taken": (_words(masked) | set(re.findall(r"(?m)^[ \t]*#[ \t]*define[ \t]+([A-Za-z_]\w*)", document)))
            - {name},
            "style": style, "style_examples": style_examples,
            "using_std": bool(re.search(r"\busing\s+namespace\s+std\b", masked)),
            "problem": problem_for(body.get("fileName", ""), document),
            "code": document[target["start"]:target["end"]]}


def roast(body: dict) -> dict:
    ctx = _prepare(body)
    document, masked, target, name = ctx["document"], ctx["masked"], ctx["target"], ctx["name"]
    taken, style, using_std, problem = ctx["taken"], ctx["style"], ctx["using_std"], ctx["problem"]

    calls, lines = [], document.split("\n")
    for s, e in ctx["occ"]:
        if target["start"] <= s < target["end"] or not masked[e:e + 200].lstrip().startswith("("):
            continue
        ln = _line(document, s)
        calls.append(f"- 第 {ln} 行：{lines[ln - 1].strip()[:120]}")
    user = "\n".join([
        f"# 要銳評的名字：{name}（{'具名 lambda' if target['kind'] == 'lambda' else '函式'}）",
        f"簽名：{target['signature']}",
        f"這份程式的命名風格：{STYLE_LABEL[style]}"
        + (f"，例如 {'、'.join(ctx['style_examples'])}" if ctx["style_examples"] else ""),
        "", "```cpp", ctx["code"][:6000], "```",
        *(["", "# 在檔案裡被這樣呼叫", *calls[:5]] if calls else []),
        *(["", f"# 這份程式在解的題目（資料包 {problem['id']} {problem['title']}）", problem["statement"][:1200]]
          if problem else []),
        "", "# 檔案裡已經用掉的名字（建議的名字不可以和這些重複）", "、".join(sorted(taken)[:300]),
    ])
    check = make_check(name, taken, style, using_std)
    result = llm.call_json(SYSTEM, user, SCHEMA, example=dry_run_example(name, taken, style, using_std),
                           extra_check=check, max_tokens=4096, simulate=body.get("simulate", ""))
    out = result.to_dict()
    out["target"] = {"name": name, "kind": target["kind"], "signature": target["signature"],
                     "start": target["start"], "end": target["end"], "line": _line(document, target["start"]),
                     "occurrences": ctx["occ"]}
    # 面板上「換你取名」即時檢查要用的資訊（POST /api/check-name 原樣送回來）
    out["naming"] = {"original": name, "style": style, "using_std": using_std, "taken": sorted(taken)}
    out["problem"] = {"id": problem["id"], "title": problem["title"]} if problem else None
    out["model"] = llm.provider_info()["model"]
    out["setup"] = setup_status()
    out["hint"] = llm_hint(out["error"]) if not out["ok"] else ""
    return out


# ---------------------------------------------------------------------------
# 換你取名：先由程式即時檢查，送出後請 LLM 用同一把尺評分
# ---------------------------------------------------------------------------
def check_name(body: dict) -> dict:
    """只用程式檢查，不呼叫 LLM；面板每打幾個字就會問一次。"""
    name = _clean_name(str(body.get("name") or ""))
    if not name:
        return {"ok": False, "name": "", "problem": "先輸入一個名字"}
    taken = body.get("taken") or []
    if not isinstance(taken, list) or not all(isinstance(x, str) for x in taken):
        raise ApiError(400, "taken 要是字串陣列")
    style = body.get("style") if body.get("style") in STYLE_LABEL else "unknown"
    problem = name_problem(name, str(body.get("original") or ""), set(taken), style, bool(body.get("using_std")))
    return {"ok": not problem, "name": name, "problem": problem}


RATE_SYSTEM = f"""你是剛剛銳評過這個函式名稱的那位競程隊友。學生看完你的銳評後，自己想了一個新名字，請用同一把尺評它。
規則：
- score：1～10 的整數，標準和評原本的名字時一樣：看名字就懂、不會誤導才是高分。
- comment：一句評語，最多 60 字。可以犀利，但要讓學生想再試一次。
- good：這個名字做對了什麼，一句話。
- tip：還能怎麼更好，一句話；已經很好就說要保持什麼。不可以直接寫出新的名字，要讓學生自己改。
{STYLE}"""

RATE_SCHEMA = {"name": "str", "score": "int", "comment": "str", "good": "str", "tip": "str"}
_STYLE_WORDS = {"camelCase", "snake_case", "PascalCase", "lowerCamelCase", "UpperCamelCase"}


def make_rate_check(mine: str, original: str):
    allowed = {mine, original} | _STYLE_WORDS | _STD_SNAKE | STD_NAMES

    def check(d: dict) -> list[str]:
        errs = []
        d["name"] = _clean_name(d["name"])
        if d["name"] != mine:
            errs.append(f"name 必須是學生取的 {mine}")
        if not 1 <= d["score"] <= 10:
            errs.append("score 必須是 1～10 的整數")
        if len(d["comment"]) > 80:
            errs.append("comment 太長，最多 60 字")
        # 看起來像識別字的多字名字（camelCase、snake_case）就算是直接給答案
        leaked = sorted({w for w in IDENT.findall(d["tip"] + " " + d["comment"] + " " + d["good"])
                         if w not in allowed and re.search(r"[a-z][A-Z]|[a-z0-9]_[a-z]", w)})
        if leaked:
            errs.append(f"不可以直接寫出名字（{'、'.join(leaked[:3])}），用說的提示學生自己改")
        return errs
    return check


def rate_name(body: dict) -> dict:
    ctx = _prepare(body)
    mine = _clean_name(str(body.get("name") or ""))
    if not mine:
        raise ApiError(400, "先輸入一個名字")
    problem = name_problem(mine, ctx["name"], ctx["taken"], ctx["style"], ctx["using_std"])
    if problem:
        raise ApiError(422, problem)
    ref = body.get("reference") if isinstance(body.get("reference"), dict) else {}
    ref_line = ""
    if isinstance(ref.get("score"), int):
        ref_line = f"你剛剛給原本的名字 {ctx['name']} 打了 {ref['score']} 分。"
    if isinstance(ref.get("actual"), str):
        ref_line += f"這個函式實際在做：{ref['actual'][:200]}"
    user = "\n".join([
        f"# 原本的名字：{ctx['name']}", "```cpp", ctx["code"][:6000], "```", ref_line,
        "", f"# 學生取的新名字：{mine}",
        "（程式已經確認它是合法識別字、不和檔案裡的名字撞名、符合這份程式的命名風格。）",
    ])
    example = {"name": mine, "score": 7, "comment": "（dry-run 範例）接上模型後，這裡會是 AI 對你取的名字的評語。",
               "good": "（dry-run）這裡會說這個名字做對了什麼", "tip": "（dry-run）這裡會說還能怎麼更好"}
    result = llm.call_json(RATE_SYSTEM, user, RATE_SCHEMA, example=example, extra_check=make_rate_check(mine, ctx["name"]),
                           max_tokens=2048, simulate=body.get("simulate", ""))
    out = result.to_dict()
    return {**out, "mine": mine, "original": ctx["name"], "hint": llm_hint(out["error"]) if not out["ok"] else ""}


# ---------------------------------------------------------------------------
# LLM 設定：用哪一份 .env、缺哪些欄位、連不連得上（只回報有沒有填，不回傳金鑰本身）
# ---------------------------------------------------------------------------
def setup_status() -> dict:
    provider = config.get("LLM_PROVIDER").strip().lower()
    problems = []
    if provider in ("", "dry-run"):
        problems.append("LLM_PROVIDER 還沒設定：要填 anthropic 或 openai（現在是 dry-run，只會回範例資料）")
    elif provider not in ("anthropic", "openai"):
        problems.append(f"LLM_PROVIDER={provider} 看不懂：只能填 anthropic、openai 或 dry-run")
    elif provider == "anthropic":
        if not config.get("ANTHROPIC_API_KEY"):
            problems.append("缺少 ANTHROPIC_API_KEY")
    else:
        if not config.get("LLM_MODEL"):
            problems.append("缺少 LLM_MODEL：用 openai 時必填，填你的帳號可以用的模型 ID")
        if not config.get("OPENAI_API_KEY") and "api.openai.com" in config.get("OPENAI_BASE_URL", "https://api.openai.com/v1"):
            problems.append("缺少 OPENAI_API_KEY")
    info = llm.provider_info()
    return {"env_file": str(config.ENV_FILE), "env_exists": config.ENV_FILE.is_file(), "provider": provider or "dry-run",
            "model": info["model"], "ready": not problems, "problems": problems,
            "filled": {k: bool(config.get(k)) for k in ("LLM_PROVIDER", "LLM_MODEL", "ANTHROPIC_API_KEY", "OPENAI_API_KEY",
                                                         "OPENAI_BASE_URL")}}


def llm_hint(error: str) -> str:
    """把 LLM 呼叫的錯誤翻成「該去改哪裡」。"""
    e = (error or "").lower()
    if not e or "模擬" in e:
        return ""
    if "沒有設定" in e or "請設定" in e:
        return "在 .env 補上缺少的欄位，存檔後會自動重新啟動後端"
    if "401" in e or "api key" in e or "api_key" in e or "authentication" in e:
        return "API key 不對：確認有沒有貼完整、前後有沒有多的空白"
    if re.search(r"\b40[34]\b", e) or "model" in e:
        return "模型名稱或權限不對：檢查 LLM_MODEL，以及帳號能不能用這個模型"
    if "429" in e:
        return "額度不足或呼叫太頻繁：檢查帳號額度，或稍後再試"
    if "連不到" in e or "逾時" in e or "timed out" in e:
        return "連不到服務：檢查網路、OPENAI_BASE_URL，或把 .env 的 LLM_TIMEOUT 調大"
    return ""


def llm_test(_body: dict) -> dict:
    """真的呼叫一次 LLM（很短），確認金鑰、模型、網路都沒問題。"""
    status = setup_status()
    if not status["ready"]:
        return {"ok": False, "error": "；".join(status["problems"]), "hint": "", "setup": status}
    t0 = time.perf_counter()
    try:
        reply = llm.chat("這是連線測試。只回覆 OK。", [{"role": "user", "content": "ping"}], max_tokens=256,
                         timeout=min(llm.TIMEOUT, 60))
    except llm.LLMError as e:
        return {"ok": False, "error": str(e), "hint": llm_hint(str(e)), "setup": status}
    return {"ok": True, "reply": reply.strip()[:80], "seconds": round(time.perf_counter() - t0, 2),
            "provider": status["provider"], "model": status["model"], "setup": status}


# ---------------------------------------------------------------------------
# 資料包：抽一份含自訂函式的 C++ 提交（規範二）
# ---------------------------------------------------------------------------
_IO_HELPERS = {"read", "write", "print", "rd", "gc", "getc", "in", "out", "writeln", "_print", "dbg", "fr", "qr"}


def normalize_code(code: str) -> str:
    """資料包裡有些程式每行之間多了一個空行；偶數行幾乎都是空的就把它們拿掉。"""
    lines = code.replace("\r\n", "\n").split("\n")
    odd = lines[1::2]
    if len(lines) > 6 and sum(not x.strip() for x in odd) >= 0.9 * len(odd):
        lines = lines[::2]
    return "\n".join(lines).strip("\n") + "\n"


def random_submission(seed: int | None = None) -> dict:
    rng = random.Random(seed)
    pool = [s for s in DATA.subs if re.search(r"c\+\+|clang", s.get("language") or "", re.I)]
    rng.shuffle(pool)
    fallback = None
    for s in pool[:300]:
        p = DATA.problem(s["problem"]) or {}
        head = f"// 資料包 {s['problem']} {p.get('title', '')}｜提交 {s['id']}（{s['verdict']}）\n"
        code = head + normalize_code(s["code"])
        funcs = [f for f in find_functions(code) if not rename_blocked(f)]
        if not funcs:
            continue
        # 優先挑「不是快讀快寫、本體至少三行」的函式，比較有得評
        good = [i for i, f in enumerate(funcs)
                if f["name"] not in _IO_HELPERS and code.count("\n", f["start"], f["end"]) >= 2]
        found = {"id": s["id"], "problem": s["problem"], "title": p.get("title", ""), "verdict": s["verdict"],
                 "language": s.get("language", ""), "code": code, "pick": (good or [0])[0],
                 "functions": [{"name": f["name"], "start": f["start"], "end": f["end"]} for f in funcs]}
        if good:
            return found
        fallback = fallback or found
    if fallback:
        return fallback
    raise ApiError(404, "資料包裡沒有含自訂函式的 C++ 提交")


# ---------------------------------------------------------------------------
# HTTP（只綁 127.0.0.1；擴充套件從 Node 呼叫，不會帶 Origin）
# ---------------------------------------------------------------------------
def origin_allowed(origin: str | None) -> bool:
    return not origin or origin.startswith("vscode-webview://")


class Handler(BaseHTTPRequestHandler):
    server_version = "ytp-name-roast/0.1"

    def log_message(self, fmt, *args):
        sys.stderr.write(f"[{self.log_date_time_string()}] {fmt % args}\n")

    def _send(self, status: int, payload=None) -> None:
        body = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        origin = self.headers.get("Origin")
        if origin and origin_allowed(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _guard(self) -> bool:
        if (self.headers.get("Host") or "").split(":")[0] not in ("127.0.0.1", "localhost"):
            self._send(403, {"error": "只接受 127.0.0.1 / localhost"})
            return False
        if not origin_allowed(self.headers.get("Origin")):
            self._send(403, {"error": f"不允許的來源 {self.headers.get('Origin')}"})
            return False
        return True

    def _handle(self, fn):
        try:
            self._send(200, fn())
        except ApiError as e:
            self._send(e.status, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._send(500, {"error": f"{type(e).__name__}: {e}"})

    def do_OPTIONS(self):
        if self._guard():
            self._send(204)

    def do_GET(self):
        if not self._guard():
            return
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/api/health":
            return self._handle(lambda: {"ok": True, "service": "name-roast", **llm.provider_info(),
                                         "env_file": str(config.ENV_FILE) if config.ENV_FILE.is_file() else None,
                                         "setup": setup_status(), "datapack": DATA.summary()})
        if url.path == "/api/random-submission":
            return self._handle(lambda: random_submission(int(q["seed"]) if q.get("seed", "").isdigit() else None))
        self._send(404, {"error": f"沒有這個 API：GET {url.path}（這是函式命名銳評的後端，給 VS Code 擴充套件用）"})

    def do_POST(self):
        if not self._guard():
            return
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._send(415, {"error": "POST 請用 Content-Type: application/json"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self._send(400, {"error": "body 不是合法的 JSON"})
        routes = {"/api/roast": roast, "/api/check-name": check_name, "/api/rate-name": rate_name, "/api/llm-test": llm_test}
        fn = routes.get(urlparse(self.path).path)
        if fn:
            return self._handle(lambda: fn(body))
        self._send(404, {"error": f"沒有這個 API：POST {self.path}"})


def main():
    try:
        httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as e:
        sys.exit(f"埠號 {PORT} 開不起來（{e}）：可能已經有一個後端在跑了，或在 .env 設定 ROAST_PORT 換一個。")
    info = llm.provider_info()
    mode = "dry-run：回傳範例資料，不呼叫 LLM" if info["dry_run"] else f"{info['provider']} · {info['model']}"
    print(f"函式命名銳評後端：http://{HOST}:{PORT}（{mode}）", flush=True)
    env = config.ENV_FILE if config.ENV_FILE.is_file() else "沒有找到 .env"
    print(f"設定檔：{env}；資料包：{DATA.summary()['folder']}（{len(DATA.problems)} 題）", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
