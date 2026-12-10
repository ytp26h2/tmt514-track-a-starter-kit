# 團體賽場次紀錄 team-contests-v0.1

7 場 ICPC 規則的團體賽，裡面有 795 支真實隊伍的最終排名，以及每一筆比賽中提交的時間與結果。用來做「一場比賽、一支隊伍、每題什麼時候交、錯幾次」這類功能，例如時間軸重播、賽後檢討、卡關分析。

這份和 `cf1000-v0.1` 是**分開的兩份資料**：題目不重疊，也**沒有程式碼與測資**。7 場的 92 題都附了題敘（`problems.jsonl`）：NCPC 取自 Kattis 的題目頁面，台中區域賽取自主辦方提供的題本，其餘五場取自官方公布的題本 PDF。

```
team-contests-v0.1/
├── README.md                  ← 這份說明
├── contests.jsonl             7 場比賽（含每場的題目清單）
├── teams.jsonl                795 支隊伍的最終排名與每題結果
├── contest_submissions.jsonl  8961 筆比賽中提交
├── problems.jsonl             92 題的題敘、範例與限制（7 場）
└── stats.json                 統計與出處
```

讀法和其他資料包一樣，一行一筆 JSON：

```python
import json
subs = [json.loads(line) for line in open("team-contests-v0.1/contest_submissions.jsonl", encoding="utf-8")]
```

## 收錄的比賽

| ID | 比賽 | 隊伍 | 提交 | 題數 | 題敘 | 官方題本 |
|---|---|---|---|---|---|---|
| `CF2172` | 2025 ICPC 亞洲台中區域賽（線上鏡像） | 215 | 2583 | 14 | ✓ | [Codeforces](https://codeforces.com/contest/2172)（官網未公開題本） |
| `CF2181` | 2025-2026 ICPC NERC 北歐亞決賽（線上鏡像） | 372 | 3898 | 13 | ✓ | [PDF](https://neerc.ifmo.ru/archive/2025/nef-2025-statement.pdf) |
| `CF2206` | 2026 ICPC 亞太冠軍賽（線上鏡像） | 186 | 2075 | 13 | ✓ | [PDF](https://storage.googleapis.com/files.icpc.jp/championship2026/problemset.pdf) |
| `GYM106797` | GCPC 2026（Gym 鏡像） | 8 | 122 | 13 | ✓ | [官網資料頁](https://2026.gcpc.nwerc.eu/materials) |
| `GYM106788` | NCPC 2026（Gym 鏡像） | 4 | 82 | 13 | ✓ | [Kattis](https://ncpc26.kattis.com/contests/ncpc26/problems) |
| `GYM106787` | UKIEPC 2026（Gym 鏡像） | 6 | 140 | 13 | ✓ | [官網](https://ukiepc.info/2026/) |
| `GYM106796` | NAC 2026（Gym 鏡像） | 4 | 61 | 13 | ✓ | [官網](https://nac.icpc.global/problems/2026/nac) |

- 隊伍人數：3 人 526 隊、2 人 226 隊、1 人 43 隊。
- 判定結果分布：WA 3984、AC 3514、TLE 878、RE 321、CE 186、MLE 71、ILE 7。

## 欄位說明

### contests.jsonl

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | string | 比賽 ID，例如 `CF2172`、`GYM106797` |
| `name`、`name_zh` | string | 原名與中文簡稱 |
| `start` | string | 開賽時間（ISO 8601，UTC） |
| `duration_min` | int | 比賽長度（分鐘） |
| `standings` | string | `official`：排名取自 Codeforces；`computed`：依 ICPC 規則自行計算，見下方說明 |
| `teams`、`submissions` | int | 收錄的隊伍數與提交數 |
| `problems` | object[] | 每題的 `id`（例如 `CF2172H`）、`index`、`title`、`difficulty`、`tags`、`url` |
| `problem_set_url` | string | 官方題本的網址 |
| `statements` | bool | `problems.jsonl` 是否收了這場的題敘 |

### teams.jsonl

| 欄位 | 型別 | 說明 |
|---|---|---|
| `team` | string | 隊伍代號，例如 `CF2172-T001`；編號依最終排名排序 |
| `contest` | string | 比賽 ID |
| `size` | int | 隊伍人數（1–3） |
| `rank`、`solved`、`penalty` | int | 最終名次、解題數、罰時（分鐘）。名次是在全部參賽者裡的名次，所以包含個人參賽者的位置 |
| `results` | object[] | 每題一筆：`solved`、`rejected`（通過前或最終的錯誤次數）、`solved_at_min`（第幾分鐘通過，沒通過為 `null`） |

### contest_submissions.jsonl

| 欄位 | 型別 | 說明 |
|---|---|---|
| `contest`、`team`、`problem` | string | 比賽、隊伍、題目 ID。Codeforces 把整隊當成一個作者，所以看不出是哪位隊員交的 |
| `elapsed_s`、`minute` | int | 距開賽的秒數與分鐘數 |
| `verdict` | string | 沿用 Codeforces 寫法：`OK`、`WRONG_ANSWER`、`TIME_LIMIT_EXCEEDED` 等 |
| `language` | string | 提交語言 |
| `passed_tests` | int | 通過的測資數 |
| `time_ms`、`memory_kb` | int | 執行時間與記憶體 |

### problems.jsonl

欄位名稱盡量和 `cf1000-v0.1/problems.jsonl` 一致；沒有題解，也沒有 `checker`。

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id`、`contest`、`index` | string | 題目 ID（和 `contest_submissions.jsonl` 的 `problem` 相同）、比賽 ID、題號 |
| `title`、`difficulty`、`tags` | | 題名、難度、標籤（取自 Codeforces；Gym 沒有難度與標籤） |
| `statement` | string | 題敘，含 `## Input`、`## Output`、`## Interaction`、`## Note` 小節 |
| `examples` | object[] | 範例，`{"input": ..., "output": ...}`；互動題的 `input` 是評測程式送出的行、`output` 是選手程式送出的行 |
| `limits` | object | `time_ms`、`memory_mb`；題本沒寫的是 `null`（UKIEPC 全部；台中區域賽、亞太賽、GCPC 的記憶體） |
| `interactive` | bool | 是否為互動題（5 題：GCPC C、E，亞太賽 A，NAC H、L） |
| `math` | string | `latex`：NCPC，取自 Kattis 網頁，保留原本的 LaTeX（`$…$`）。`plain`：其他六場，從題本 PDF 轉出的純文字，上標寫成 `10^{5}`、下標寫成 `p_{i}`、分數寫成 `(a)/(b)`；複雜的式子可能錯位，請對照 `source.pdf_pages` 的頁面。兩種都沒有收錄圖片 |
| `source` | object | 比賽名稱、官方題本網址、在題本 PDF 的頁碼（NCPC 為 `null`）、題敘取自哪裡 |

## 使用前請先知道

下面三件事從檔案本身看不出來，卻會影響你得到的結論：

- **隊伍和時間都是真實的，不是合成資料。** 這些是比賽當下線上鏡像賽的實際提交，代號只是把隊名與帳號換掉。這一點和 `cf1000-v0.1` 的合成使用者不同。
- **只收隊伍，而且只收比賽當下的提交。** 個人參賽者、賽後的虛擬參賽與練習都不在裡面，所以名次不連續。
- **Gym 四場的排名是自行計算的**（`contests.jsonl` 的 `standings` 為 `computed`）。Codeforces 的 Gym 排名要登入才拿得到，所以依 ICPC 規則重算：解題數多者優先，其次比罰時；罰時是每題「通過的分鐘數 ＋ 20 × 之前錯誤次數」，編譯錯誤不計。結果可能和官方頁面略有出入。主站三場的排名取自官方。

## 出處與授權

- 資料來源：提交與排名取自 Codeforces 官方 API（`contest.status`、`contest.standings`），擷取日期 2026-12-10；題敘取自各比賽官方公布的題本（見上方表格）；台中區域賽的題本由主辦方提供，NCPC 取自 Kattis 的題目頁面。
- 我們做過的處理：只留隊伍與比賽當下的提交；隊名、帳號與提交編號都換成代號或刪除；時間改成距開賽的秒數。
- 核對：每支隊伍「已通過」的題目都和提交紀錄逐筆對得上；92 題的題名和 Codeforces 一致，每題的範例筆數和題本一致。
- 比賽與題目屬各比賽主辦方與題目作者；題本頁面都沒有寫明可以轉載，這裡只為教學與練習收錄，並標明出處。本資料是為 YTP 黑客松教學與練習整理的；若有權利人要求移除，請聯絡主辦方。
