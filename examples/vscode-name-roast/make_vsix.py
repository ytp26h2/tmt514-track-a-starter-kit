#!/usr/bin/env python3
"""把「函式命名銳評」打包成 .vsix，只用 Python 標準函式庫（不需要 npm、vsce）。

    python3 examples/vscode-name-roast/make_vsix.py
    → examples/vscode-name-roast/ytp-name-roast-0.1.0.vsix（.gitignore 已經排除 *.vsix，不會被 commit）

安裝：VS Code「擴充功能」面板右上角「⋯」→「從 VSIX 安裝…」，或 code --install-extension ytp-name-roast-0.1.0.vsix

.vsix 其實是一個 zip：根目錄是 extension.vsixmanifest 與 [Content_Types].xml，擴充套件本體放在 extension/。
裝好之後，擴充套件會被複製到 ~/.vscode/extensions/，碰不到 starter kit 的檔案，所以後端要用的東西一起打包：
server.py、common/ 的 config.py、llm.py、datapack.py，以及 10 題的小資料包 data/sample-v0.1。
API key 不打包：.env 留在 starter kit，擴充套件啟動後端時再告訴它 .env 在哪（設定 nameRoast.envFile，或自動往上找）。
"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

# 安裝後在 VS Code「擴充功能」頁面顯示的說明（完整的 README.md 是寫給在 starter kit 裡按 F5 開發的人看的）
README = """# YTP 範例：函式命名銳評

在 C++ 檔案裡，對函式名稱按右鍵 →「銳評這個函式名稱」，右邊會開出面板：分數、一句銳評、為什麼。
接著換你取名：程式邊打字邊檢查，送出後 AI 用同一把尺替你的名字打分，再對照它的建議，一鍵改名。

第一次用：按 Ctrl+Shift+P（macOS：Cmd+Shift+P）執行「YTP: 函式命名銳評：開始使用」，跟著引導走一遍。

- 需要 Python 3.10 以上：第一次使用時，擴充套件會在背景啟動打包在裡面的後端（`server.py`）。
- 沒有設定 LLM 時是 dry-run：整個流程都能跑，內容是範例資料。
- 要真的銳評：執行「YTP: 函式命名銳評：設定 LLM（.env）」。它會問 .env 放哪裡、用哪一家，從範本建立 .env，游標停在要貼 API key 的那一行；存檔後自動重新啟動後端並測試連線。已經有 starter kit 的 `.env` 的話，選「選擇一份已經有的 .env…」指過去就好。
- .env 要填的欄位：`LLM_PROVIDER`（`anthropic` 或 `openai`），加上那一家的金鑰（`ANTHROPIC_API_KEY` 或 `OPENAI_API_KEY`）；用 `openai` 還要填 `LLM_MODEL`，不是 OpenAI 官方服務再填 `OPENAI_BASE_URL`。
- 手邊沒有 C++ 檔案：執行「YTP: 函式命名銳評：打開練習檔」，或「YTP: 從資料包抽一份 C++ 提交來銳評」。
- 動畫太慢或不想要：面板右上角的「動畫」選「快」或「關」；播放中點一下面板也能直接看結果。

完整說明在 starter kit 的 `examples/vscode-name-roast/README.md`。
資料包 `data/sample-v0.1` 的出處與授權見 `data/README.md`；程式碼採 MIT 授權（`LICENSE.txt`）。
"""

CONTENT_TYPES = {".css": "text/css", ".js": "application/javascript", ".json": "application/json",
                 ".md": "text/markdown", ".txt": "text/plain", ".svg": "image/svg+xml", ".vsixmanifest": "text/xml"}


def files() -> list[tuple[Path | str, str]]:
    """(來源檔案或文字內容, 在 extension/ 底下的位置)"""
    out: list[tuple[Path | str, str]] = [(HERE / n, n) for n in ("package.json", "extension.js", "server.py")]
    out += [(p, p.relative_to(HERE).as_posix()) for p in sorted((HERE / "media").rglob("*")) if p.is_file()]
    out += [(p, f"doc/{p.name}") for p in sorted((HERE / "doc").glob("*.svg"))]  # 「開始使用」引導頁的圖
    out.append((HERE / "sample/roast-me.cpp", "sample/roast-me.cpp"))  # 「打開練習檔」用
    out += [(ROOT / "common" / n, f"common/{n}") for n in ("config.py", "llm.py", "datapack.py")]
    out += [(p, f"data/sample-v0.1/{p.name}") for p in sorted((ROOT / "data/sample-v0.1").glob("*.jsonl"))]
    out += [(ROOT / "data/README.md", "data/README.md"), (ROOT / "LICENSE", "LICENSE.txt"), (README, "readme.md")]
    return out


def manifest(pkg: dict) -> str:
    props = {"Microsoft.VisualStudio.Code.Engine": pkg["engines"]["vscode"],
             "Microsoft.VisualStudio.Code.ExtensionDependencies": "", "Microsoft.VisualStudio.Code.ExtensionPack": "",
             "Microsoft.VisualStudio.Code.ExtensionKind": "workspace", "Microsoft.VisualStudio.Code.LocalizedLanguages": "",
             "Microsoft.VisualStudio.Code.EnabledApiProposals": "", "Microsoft.VisualStudio.Code.ExecutesCode": "true",
             "Microsoft.VisualStudio.Services.GitHubFlavoredMarkdown": "true",
             "Microsoft.VisualStudio.Services.Content.Pricing": "Free"}
    prop_xml = "\n".join(f'      <Property Id="{k}" Value="{escape(v)}" />' for k, v in props.items())
    return f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{escape(pkg['name'])}" Version="{escape(pkg['version'])}" Publisher="{escape(pkg['publisher'])}" />
    <DisplayName>{escape(pkg['displayName'])}</DisplayName>
    <Description xml:space="preserve">{escape(pkg['description'])}</Description>
    <Tags>c++</Tags>
    <Categories>{escape(",".join(pkg.get("categories", [])))}</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
{prop_xml}
    </Properties>
    <License>extension/LICENSE.txt</License>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code"/>
  </Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/readme.md" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.License" Path="extension/LICENSE.txt" Addressable="true" />
  </Assets>
</PackageManifest>
"""


def content_types(names: list[str]) -> str:
    exts = sorted({Path(n).suffix for n in names} | {".vsixmanifest"})
    rows = "".join(f'<Default Extension="{e}" ContentType="{CONTENT_TYPES.get(e, "application/octet-stream")}"/>' for e in exts)
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">{rows}</Types>\n')


def build(out: Path | None = None) -> Path:
    pkg = json.loads((HERE / "package.json").read_text(encoding="utf-8"))
    out = out or HERE / f"{pkg['name']}-{pkg['version']}.vsix"
    entries = files()
    missing = [str(src) for src, _ in entries if isinstance(src, Path) and not src.is_file()]
    if missing:
        raise SystemExit("找不到這些檔案，請在 starter kit 裡執行：\n  " + "\n  ".join(missing))

    def add(z: zipfile.ZipFile, name: str, data: bytes) -> None:
        info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))  # 固定時間：同樣的檔案打出同樣的 .vsix
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        z.writestr(info, data)

    with zipfile.ZipFile(out, "w") as z:
        add(z, "extension.vsixmanifest", manifest(pkg).encode("utf-8"))
        add(z, "[Content_Types].xml", content_types([name for _, name in entries]).encode("utf-8"))
        for src, name in entries:
            add(z, f"extension/{name}", src.read_bytes() if isinstance(src, Path) else src.encode("utf-8"))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="把函式命名銳評打包成 .vsix")
    ap.add_argument("--out", type=Path, help="輸出的檔名，預設是這個資料夾裡的 <name>-<version>.vsix")
    out = build(ap.parse_args().out)
    print(f"✓ 已打包：{out}（{out.stat().st_size / 1024:.0f} KB）")
    print(f"  安裝：code --install-extension {out.name}，或在 VS Code「擴充功能」→「⋯」→「從 VSIX 安裝…」")


if __name__ == "__main__":
    main()
