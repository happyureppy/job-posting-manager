"""exe 배포용: 데이터 폴더 위치, 안내 경로, selftest."""
import importlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path[:0] = [str(ROOT)]


def fresh_config(env: dict, frozen: bool = False):
    old = {k: os.environ.get(k) for k in env}
    os.environ.update({k: v for k, v in env.items() if v is not None})
    for k, v in env.items():
        if v is None:
            os.environ.pop(k, None)
    try:
        if frozen:
            sys.frozen = True
        import config
        return importlib.reload(config)
    finally:
        if frozen:
            del sys.frozen
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class DataDirTest(unittest.TestCase):
    def tearDown(self):
        fresh_config({"JOB_MANAGER_DATA": None})

    def test_python_run_uses_job_manager_data(self):
        c = fresh_config({"JOB_MANAGER_DATA": None})
        self.assertEqual(c.DATA_DIR, ROOT.parent / "data")
        self.assertFalse(c.FROZEN)
        self.assertEqual(c.data_path_text("logs", "a.log"), "data\\logs\\a.log")

    def test_exe_uses_localappdata(self):
        c = fresh_config({"JOB_MANAGER_DATA": None, "LOCALAPPDATA": "C:\\Users\\u\\AppData\\Local"}, frozen=True)
        self.assertTrue(c.FROZEN)
        self.assertEqual(c.DATA_DIR, Path("C:\\Users\\u\\AppData\\Local") / "job-manager")
        self.assertEqual(c.KEY_FILE.parent, c.DATA_DIR)
        self.assertEqual(c.DB_PATH.parent, c.DATA_DIR)
        self.assertTrue(c.data_path_text("logs").startswith(str(c.DATA_DIR)))

    def test_env_override(self):
        with tempfile.TemporaryDirectory() as d:
            c = fresh_config({"JOB_MANAGER_DATA": d})
            self.assertEqual(c.DATA_DIR, Path(d))


class SelftestTest(unittest.TestCase):
    def test_version_and_selftest_cli(self):
        env = dict(os.environ)
        with tempfile.TemporaryDirectory() as d:
            env["JOB_MANAGER_DATA"] = d
            v = subprocess.run([sys.executable, str(ROOT / "main.py"), "--version"], capture_output=True, text=True, env=env)
            self.assertEqual(v.returncode, 0)
            self.assertTrue(v.stdout.strip())
            out = Path(d) / "selftest.txt"
            r = subprocess.run([sys.executable, str(ROOT / "main.py"), "--selftest", str(out)], capture_output=True, text=True, env=env)
            text = out.read_text(encoding="utf-8")
            self.assertIn("version", text)
            # 이 작업 환경에는 selenium·tkinter가 없어 문제 목록이 나오는 것이 정상: 형식만 확인
            self.assertEqual(r.returncode, 0 if text.strip().endswith("OK") else 1)
            self.assertFalse((Path(d) / ".selftest").exists())


if __name__ == "__main__":
    unittest.main()
