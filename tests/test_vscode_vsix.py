"""shells/vscode-extension/make_vsix.py 打出來的 .vsix 格式正確、只放該放的檔案。不需要 npm 或 VS Code。"""
import importlib.util
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("shell_make_vsix", ROOT / "shells/vscode-extension/make_vsix.py")
make_vsix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(make_vsix)
NS = "{http://schemas.microsoft.com/developer/vsx-schema/2011}"


class ShellVsixTest(unittest.TestCase):
    def build(self, tmp, files=None):
        with mock.patch.object(make_vsix, "FILES", files or make_vsix.FILES):
            return zipfile.ZipFile(make_vsix.build(Path(tmp) / "x.vsix"))

    def test_package(self):
        with tempfile.TemporaryDirectory() as tmp, self.build(tmp) as z:
            names = set(z.namelist())
            self.assertEqual(names, {"extension.vsixmanifest", "[Content_Types].xml", "extension/package.json",
                                     "extension/extension.js", "extension/LICENSE.txt", "extension/readme.md"})
            pkg = json.loads(z.read("extension/package.json"))
            root = ET.fromstring(z.read("extension.vsixmanifest"))
            ident = root.find(f".//{NS}Identity")
            self.assertEqual((ident.get("Id"), ident.get("Version"), ident.get("Publisher")),
                             (pkg["name"], pkg["version"], pkg["publisher"]))
            engine = root.find(f".//{NS}Property[@Id='Microsoft.VisualStudio.Code.Engine']").get("Value")
            self.assertEqual(engine, pkg["engines"]["vscode"])
            types = z.read("[Content_Types].xml").decode()
            for ext in (".js", ".json", ".md", ".txt", ".vsixmanifest"):
                self.assertIn(f'Extension="{ext}"', types)

    def test_folders_and_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.build(tmp, ["package.json", "extension.js", "sample"]) as z:  # 資料夾會整個放進去
                self.assertIn("extension/sample/CF1005B.cpp", z.namelist())
            with self.assertRaises(SystemExit):  # 寫錯檔名
                self.build(tmp, ["package.json", "extension.js", "nope.js"])
            with self.assertRaises(SystemExit):  # package.json 的 main 沒有被打包
                self.build(tmp, ["package.json"])


if __name__ == "__main__":
    unittest.main()
