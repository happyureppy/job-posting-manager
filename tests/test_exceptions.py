"""예외 처리 점검: 잘못된 파일·응답·환경을 일부러 만들어 프로그램이 멈추지 않는지 확인한다."""
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

import config  # noqa: E402
import errlog  # noqa: E402
import kakao_api  # noqa: E402
import pipeline  # noqa: E402
from controller import Controller  # noqa: E402
from models import Job  # noqa: E402
from scraper import jobkorea, saramin  # noqa: E402
from storage import Storage  # noqa: E402


class TmpDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()


class KeyFileTest(TmpDir):
    def test_key_file_saved_as_cp949(self):
        """메모장에서 ANSI(cp949)로 저장한 api_key.txt도 읽는다 (예전: UnicodeDecodeError로 프로그램이 안 켜짐)."""
        p = self.dir / "api_key.txt"
        p.write_bytes("# 카카오 키 파일\nKAKAO_REST_API_KEY=abcdefabcdefabcdefabcdefabcdef12\n".encode("cp949"))
        self.assertEqual(config.read_key_file(p), "abcdefabcdefabcdefabcdefabcdef12")

    def test_key_file_binary_garbage(self):
        p = self.dir / "api_key.txt"
        p.write_bytes(bytes(range(256)))
        self.assertIsInstance(config.read_key_file(p), str)


class StorageTest(TmpDir):
    def test_corrupt_db_is_moved_aside(self):
        """jobs.db가 깨져 있으면 옆으로 옮겨 두고 새 DB로 시작한다 (예전: 프로그램이 안 켜짐)."""
        db = self.dir / "jobs.db"
        db.write_bytes(b"this is not a sqlite database" * 100)
        s = Storage(db)
        self.assertIsNotNone(s.recovered_from)
        self.assertTrue(Path(s.recovered_from).exists())
        self.assertEqual(s.load_saved(), [])
        s.close()

    def test_bad_setting_json(self):
        db = self.dir / "jobs.db"
        s = Storage(db)
        s.conn.execute("INSERT INTO settings(key, value) VALUES('target_count', '{not json')")
        s.conn.commit()
        self.assertEqual(s.get_setting("target_count", 50), 50)
        s.close()

    def test_wrong_setting_types_fall_back_to_default(self):
        """DB의 설정값 형식이 틀리면 기본값을 쓴다 (예전: int('abc')로 수집 시작에서 오류)."""
        s = Storage(self.dir / "jobs.db")
        s.set_setting("target_count", "abc")
        s.set_setting("keywords", "임베디드")
        s.set_setting("auto_rating", "yes")
        c = Controller(storage=s)
        self.assertEqual(c.settings.target_count, config.TARGET_COUNT)
        self.assertEqual(c.settings.keywords, list(config.DEFAULT_KEYWORDS))
        self.assertIs(c.settings.auto_rating, True)
        self.assertIsInstance(c.settings.validate(), list)
        s.close()


class FakeResponse:
    def __init__(self, data, status=200):
        self.data, self.status_code, self.text = data, status, json.dumps(data)

    def json(self):
        return self.data


class FakeSession:
    def __init__(self, data):
        self.data = data

    def get(self, *a, **k):
        return FakeResponse(self.data)


class KakaoTest(TmpDir):
    def client(self, data):
        counter = kakao_api.UsageCounter(self.dir / "usage.json", limit=900)
        return kakao_api.KakaoClient(api_key="k" * 32, session=FakeSession(data), counter=counter)

    def test_malformed_geocode_is_api_error(self):
        """좌표 칸이 이상한 응답은 '조회 실패'로 처리한다 (예전: KeyError가 수집 결과까지 날려버림)."""
        for data in ({"documents": [{"y": "abc", "x": "1"}]}, {"documents": [{}]}, {"documents": "x"}, []):
            with self.assertRaises(kakao_api.ApiError):
                self.client(data).geocode_address("서울 강남구 테헤란로 1")

    def test_malformed_transit(self):
        for data in ([], {"routes": "x"}, {"routes": [None, {"properties": None}]}):
            self.assertEqual(self.client(data).transit_minutes((37.5, 127.0), (37.6, 127.1)), (None, "no_route")
                             if isinstance(data, dict) else (None, "failed"))

    def test_usage_file_not_dict(self):
        p = self.dir / "usage.json"
        p.write_text("[1, 2]", encoding="utf-8")
        c = kakao_api.UsageCounter(p, limit=900)
        self.assertEqual(c.used_today(), 0)
        c.add()
        self.assertEqual(c.used_today(), 1)


class HintTest(unittest.TestCase):
    def test_friendly_hints(self):
        class SessionNotCreatedException(Exception):
            pass
        self.assertIn("Chrome", errlog.hint(SessionNotCreatedException("session not created: cannot find Chrome binary")))
        self.assertIn("requirements.txt", errlog.hint(ModuleNotFoundError("No module named 'selenium'")))
        self.assertIn("인터넷", errlog.hint(Exception("net::ERR_INTERNET_DISCONNECTED")))
        self.assertIn("Excel", errlog.hint(PermissionError(13, "Permission denied", "저장공고.xlsx")))
        self.assertEqual(errlog.hint(ValueError("x")), "")


class CollectFailTest(unittest.TestCase):
    def test_all_pages_fail_gives_network_hint(self):
        """모든 검색이 실패하면 '0건'만 말하지 않고 인터넷·Chrome을 확인하라고 알려준다."""
        old = (jobkorea.search, saramin.search, pipeline._Browser._make, config.REQUEST_INTERVAL_SEC)
        try:
            class D:
                def quit(self):
                    pass
            pipeline._Browser._make = staticmethod(D)
            config.REQUEST_INTERVAL_SEC = 0
            jobkorea.search = saramin.search = lambda *a, **k: ([], "error")
            logs = []
            r = pipeline.collect(pipeline.CollectSettings(keywords=["임베디드"], target_count=20),
                                 today=date(2026, 12, 4), log=logs.append)
            self.assertEqual(r.jobs, [])
            self.assertTrue(any("인터넷" in m for m in logs), logs)
        finally:
            jobkorea.search, saramin.search, make, config.REQUEST_INTERVAL_SEC = old
            pipeline._Browser._make = staticmethod(make)


if __name__ == "__main__":
    unittest.main()
