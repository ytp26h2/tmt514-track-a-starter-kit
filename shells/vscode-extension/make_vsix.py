#!/usr/bin/env python3
"""把這個 VS Code 擴充套件打包成 .vsix，只用 Python 標準函式庫（不需要 npm、vsce）。

    python shells/vscode-extension/make_vsix.py
    → shells/vscode-extension/ytp-starter-kit-vscode-0.2.0.vsix（.gitignore 已經排除 *.vsix，不會被 commit）

安裝：VS Code「擴充功能」面板右上角「⋯」→「從 VSIX 安裝…」，或 code --install-extension <檔名>.vsix
裝好之後一樣要先在 starter kit 根目錄執行 python server/app.py，擴充套件才連得到後端（API key 只放在那裡的 .env）。

新增了檔案（例如 Webview 用的 media/）就加進下面的 FILES；檔名和版本號來自 package.json 的 name、version。

為什麼不用官方的 vsce：vsce 要先裝 Node 套件，而且它是為了上架 Marketplace 設計的，
會要求 repository 欄位、LICENSE，擋下 README 裡的 SVG 圖片。只是要給隊友或評審安裝的話用不到；
真的要上架 Marketplace，再改用 npx @vscode/vsce package。

.vsix 其實是一個 zip：根目錄是 extension.vsixmanifest 與 [Content_Types].xml，擴充套件本體放在 extension/。
"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

# 要打包的檔案或資料夾（相對於這個資料夾）。sample/、launch.json.example 是開發用的，不用放。
FILES = ["package.json", "extension.js"]

# 安裝後在 VS Code「擴充功能」頁面顯示的說明（這個資料夾的 README.md 是寫給按 F5 開發的人看的）
README = """# YTP Starter Kit：VS Code 骨架

1. 先在 starter kit 根目錄執行 `python server/app.py`（API key 放在那裡的 `.env`），擴充套件才連得到後端。
2. 開啟 C++ 或 Python 檔案，在編輯區按右鍵：
   - **YTP：AI 分析目前的程式碼**：猜程式想做什麼、估時間複雜度、指出風險
   - **YTP：用範例測資跑目前的檔案**：用資料包的範例測資在你的電腦上跑
3. 結果顯示在「輸出」面板的 YTP 頻道。檔名是題號（例如 `CF1005D.cpp`）時會自動對應題目；左下角狀態列可以換題。

後端換了埠號，在設定改 `ytp.serverUrl`。程式碼採 MIT 授權（`LICENSE.txt`）。
"""

CONTENT_TYPES = {".css": "text/css", ".js": "application/javascript", ".json": "application/json",
                 ".md": "text/markdown", ".txt": "text/plain", ".html": "text/html", ".svg": "image/svg+xml",
                 ".png": "image/png", ".vsixmanifest": "text/xml"}


def files() -> list[tuple[Path | str, str]]:
    """(來源檔案或文字內容, 在 extension/ 底下的位置)"""
    out: list[tuple[Path | str, str]] = []
    for name in FILES:
        src = HERE / name
        if src.is_dir():
            out += [(p, p.relative_to(HERE).as_posix()) for p in sorted(src.rglob("*"))
                    if p.is_file() and "__pycache__" not in p.parts and not p.name.startswith(".")]
        else:
            out.append((src, name))
    out += [(ROOT / "LICENSE", "LICENSE.txt"), (README, "readme.md")]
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
    <DisplayName>{escape(pkg.get('displayName', pkg['name']))}</DisplayName>
    <Description xml:space="preserve">{escape(pkg.get('description', ''))}</Description>
    <Tags></Tags>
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
    exts = sorted({Path(n).suffix for n in names if Path(n).suffix} | {".vsixmanifest"})
    rows = "".join(f'<Default Extension="{e}" ContentType="{CONTENT_TYPES.get(e, "application/octet-stream")}"/>' for e in exts)
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">{rows}</Types>\n')


def build(out: Path | None = None) -> Path:
    pkg = json.loads((HERE / "package.json").read_text(encoding="utf-8"))
    for key in ("name", "version", "publisher"):
        if not pkg.get(key):
            raise SystemExit(f"package.json 缺少 {key}")
    if not pkg.get("engines", {}).get("vscode"):
        raise SystemExit("package.json 缺少 engines.vscode")
    out = out or HERE / f"{pkg['name']}-{pkg['version']}.vsix"
    entries = files()
    missing = [str(src) for src, _ in entries if isinstance(src, Path) and not src.is_file()]
    if missing:
        raise SystemExit("找不到這些檔案（FILES 寫錯了，或不是在 starter kit 裡執行）：\n  " + "\n  ".join(missing))
    main = Path(pkg.get("main", "extension.js")).as_posix().removeprefix("./")
    if main not in {name for _, name in entries}:
        raise SystemExit(f"package.json 的 main 是 {main}，但它沒有在 FILES 裡")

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
    ap = argparse.ArgumentParser(description="把 VS Code 擴充套件打包成 .vsix")
    ap.add_argument("--out", type=Path, help="輸出的檔名，預設是這個資料夾裡的 <name>-<version>.vsix")
    out = build(ap.parse_args().out)
    print(f"✓ 已打包：{out}（{out.stat().st_size / 1024:.0f} KB）")
    print(f"  安裝：code --install-extension {out.name}，或在 VS Code「擴充功能」→「⋯」→「從 VSIX 安裝…」")


if __name__ == "__main__":
    main()
