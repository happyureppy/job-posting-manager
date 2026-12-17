"""API 키 파일과 제출용 zip 테스트."""
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path[:0] = [str(ROOT)]

import config  # noqa: E402

KEY = "0123456789abcdef0123456789abcdef"


class KeyFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_read_variants(self):
        f = self.d / "k.txt"
        for text, want in [
            (config.KEY_TEMPLATE.format(key=KEY), KEY),
            (config.KEY_TEMPLATE.format(key=""), ""),
            (f'KAKAO_REST_API_KEY = "{KEY}"\n', KEY),
            (f"# 설명\n{KEY}\n", KEY),                 # 키만 붙여 넣은 경우
            ("﻿KAKAO_REST_API_KEY=" + KEY, KEY),   # 메모장 BOM
        ]:
            f.write_text(text, encoding="utf-8")
            self.assertEqual(config.read_key_file(f), want, text[:30])
        self.assertEqual(config.read_key_file(self.d / "없음.txt"), "")

    def test_save_roundtrip(self):
        f = self.d / "api_key.txt"
        config.save_kakao_key(f"  {KEY} ", path=f)
        self.assertEqual(config.read_key_file(f), KEY)
        self.assertIn("developers.kakao.com", f.read_text(encoding="utf-8"))

    def test_client_uses_current_key(self):
        from kakao_api import KakaoClient
        old = config.KAKAO_REST_API_KEY
        try:
            c = KakaoClient()
            config.KAKAO_REST_API_KEY = "새키"
            self.assertEqual(c.api_key, "새키")              # 설정 탭에서 바꾸면 바로 반영
            self.assertEqual(KakaoClient(api_key="고정").api_key, "고정")
        finally:
            config.KAKAO_REST_API_KEY = old


if __name__ == "__main__":
    unittest.main()
