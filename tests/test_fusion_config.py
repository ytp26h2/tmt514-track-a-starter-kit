"""在隔離的範例結構驗證 .env 選擇，不讀取或輸出使用者的真實 key。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent


class FusionConfigTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="fusion-config-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.project = self.root / "examples/fusion-lab"
        self.project.mkdir(parents=True)
        (self.root / "common").mkdir()
        for filename in ("config.py", "llm.py"):
            shutil.copyfile(ROOT / "common" / filename, self.root / "common" / filename)
        shutil.copyfile(ROOT / "examples/fusion-lab/serve.py", self.project / "serve.py")
        (self.root / ".env").write_text(
            "LLM_PROVIDER=openai\nLLM_MODEL=root-model\nOPENAI_API_KEY=fake-root-key\nDATAPACK=data/root-pack\n")

    def load(self, extra_env=None, cwd=None):
        env = {k: v for k, v in os.environ.items() if not (
            k.startswith("LLM_") or k.startswith("FUSION_") or k.startswith("OPENAI_")
            or k in ("YTP_ENV_FILE", "DATAPACK", "ANTHROPIC_API_KEY"))}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env.update(extra_env or {})
        script = """
import json, sys
sys.path.insert(0, sys.argv[1])
import serve
print(json.dumps({
    "provider": serve.llm.PROVIDER,
    "model": serve.models()["default"],
    "datapack": str(serve.DATAPACK),
    "env_file": str(serve.config.ENV_FILE),
    "root_key": serve.config.get("OPENAI_API_KEY") == "fake-root-key",
    "local_key": serve.config.get("OPENAI_API_KEY") == "fake-local-key",
    "external_key": serve.config.get("OPENAI_API_KEY") == "fake-external-key",
}))
"""
        result = subprocess.run([sys.executable, "-c", script, str(self.project)], cwd=cwd or self.project,
                                env=env, capture_output=True, text=True, check=True)
        return json.loads(result.stdout)

    def test_project_env_takes_precedence_and_paths_are_relative_to_it(self):
        (self.project / ".env").write_text("LLM_PROVIDER=openai\nLLM_MODEL=project-model\nOPENAI_API_KEY=fake-local-key\nDATAPACK=fixtures\n")
        for cwd in (self.project, self.root):
            with self.subTest(cwd=cwd):
                info = self.load(cwd=cwd)
                self.assertEqual(info["model"], "project-model")
                self.assertEqual(info["datapack"], str(self.project / "fixtures"))
                self.assertTrue(info["local_key"])
                self.assertFalse(info["root_key"])

    def test_root_env_fallback(self):
        info = self.load()
        self.assertEqual(info["model"], "root-model")
        self.assertEqual(info["datapack"], str(self.root / "data/root-pack"))
        self.assertTrue(info["root_key"])

    def test_external_env_overrides_project_env(self):
        (self.project / ".env").write_text("LLM_PROVIDER=openai\nLLM_MODEL=project-model\nOPENAI_API_KEY=fake-local-key\n")
        info = self.load({"LLM_MODEL": "external-model", "OPENAI_API_KEY": "fake-external-key"})
        self.assertEqual(info["model"], "external-model")
        self.assertTrue(info["external_key"])

    def test_local_empty_key_does_not_inherit_root_credentials(self):
        (self.project / ".env").write_text("LLM_PROVIDER=openai\nLLM_MODEL=project-model\nOPENAI_API_KEY=\n")
        info = self.load()
        self.assertFalse(info["root_key"])
        self.assertEqual(info["datapack"], str(self.root / "data/cf1000-v0.1"))

    def test_explicit_env_file(self):
        (self.project / ".env").write_text("LLM_MODEL=project-model\n")
        custom = self.root / "config/custom.env"
        custom.parent.mkdir()
        custom.write_text("LLM_PROVIDER=dry-run\nLLM_MODEL=custom-model\nDATAPACK=pack\n")
        info = self.load({"YTP_ENV_FILE": str(custom)})
        self.assertEqual(info["model"], "custom-model")
        self.assertEqual(info["provider"], "dry-run")
        self.assertEqual(info["datapack"], str(custom.parent / "pack"))
        self.assertFalse(info["root_key"])

    def test_template_is_safe_and_resolves_datapack_from_project(self):
        shutil.copyfile(ROOT / "examples/fusion-lab/.env.example", self.project / ".env")
        info = self.load()
        self.assertEqual(info["provider"], "dry-run")
        self.assertEqual(info["model"], "gpt-6.1-sol")
        self.assertEqual(info["datapack"], str(self.root / "data/cf1000-v0.1"))
        self.assertFalse(info["root_key"])


if __name__ == "__main__":
    unittest.main()
