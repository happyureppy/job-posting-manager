"""예외 처리: 잘못된 파일·응답·환경에서도 멈추지 않는지."""
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

import config
import errlog
import kakao_api
import pipeline
from controller import Controller
from scraper import jobkorea, saramin
from storage import Storage


class TmpDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()


class KeyFileTest(TmpDir):
    def test_key_file_saved_as_cp949(self):
        p = self.dir / "api_key.txt"
        p.write_bytes("# 카카오 키 파일\nKAKAO_REST_API_KEY=abcdefabcdefabcdefabcdefabcdef12\n".encode("cp949"))
        self.assertEqual(config.read_key_file(p), "abcdefabcdefabcdefabcdefabcdef12")

    def test_key_file_binary_garbage(self):
        p = self.dir / "api_key.txt"
        p.write_bytes(bytes(range(256)))
        self.assertIsInstance(config.read_key_file(p), str)


class StorageTest(TmpDir):
    def test_locked_database_is_not_replaced(self):
        db = self.dir / "jobs.db"
        store = Storage(db)
        store.set_setting("marker", 42)
        store.close()
        with patch.object(Storage, "_open", side_effect=sqlite3.OperationalError("database is locked")):
            with self.assertRaises(sqlite3.OperationalError):
                Storage(db)
        self.assertEqual(list(self.dir.glob("*.broken-*")), [])
        store = Storage(db)
        try:
            self.assertEqual(store.get_setting("marker"), 42)
        finally:
            store.close()

    def test_corrupt_db_is_moved_aside(self):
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
        for data in ({"documents": [{"y": "abc", "x": "1"}]}, {"documents": [{}]}, {"documents": "x"}, []):
            with self.assertRaises(kakao_api.ApiError):
                self.client(data).geocode_address("서울 강남구 테헤란로 1")

    def test_drive_request(self):
        seen = {}

        class Session(FakeSession):
            def get(self, url, params=None, headers=None, **k):
                seen.update(url=url, params=params, headers=headers)
                return FakeResponse(self.data)
        ok = {"routes": [{"result_code": 0, "summary": {"distance": 9000, "duration": 1500}}]}
        counter = kakao_api.UsageCounter(self.dir / "usage.json", limit=900)
        c = kakao_api.KakaoClient(api_key="k" * 32, session=Session(ok), counter=counter)
        self.assertEqual(c.drive_minutes((37.62, 127.06), (37.50, 127.03)), (25, "ok"))
        self.assertEqual(seen["url"], "https://apis-navi.kakaomobility.com/v1/directions")
        self.assertEqual((seen["params"]["origin"], seen["params"]["destination"]), ("127.06,37.62", "127.03,37.5"))
        self.assertEqual(seen["headers"]["Authorization"], "KakaoAK " + "k" * 32)
        self.assertEqual(counter.used_today(), 1)

    def test_malformed_drive(self):
        for route in ({"result_code": []}, {"result_code": 0, "summary": "bad"},
                      {"result_code": 0, "summary": {"duration": float("nan")}},
                      {"result_code": 0, "summary": {"duration": True}}):
            self.assertEqual(kakao_api.parse_drive({"routes": [route]}), (None, "failed"))
        for data in ([], {"routes": "x"}, {"routes": [None, {"summary": None}]},
                     {"routes": [{"result_code": 0, "summary": {"duration": "x"}}]}):
            self.assertEqual(self.client(data).drive_minutes((37.5, 127.0), (37.6, 127.1)), (None, "failed"))

    def test_usage_file_not_dict(self):
        p = self.dir / "usage.json"
        p.write_text("[1, 2]", encoding="utf-8")
        c = kakao_api.UsageCounter(p, limit=900)
        self.assertEqual(c.used_today(), 0)
        c.add()
        self.assertEqual(c.used_today(), 1)

    def test_corrupt_usage_and_limit(self):
        p = self.dir / "usage.json"
        p.write_text(json.dumps({date.today().isoformat(): "invalid"}), encoding="utf-8")
        counter = kakao_api.UsageCounter(p, limit=1)
        self.assertTrue(counter.add())
        self.assertFalse(counter.add())
        self.assertEqual(counter.used_today(), 1)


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
        old = (jobkorea.search, saramin.search, pipeline._Browser._make, config.REQUEST_INTERVAL_SEC)
        try:
            class D:
                def quit(self):
                    pass
            pipeline._Browser._make = staticmethod(D)
            config.REQUEST_INTERVAL_SEC = 0
            jobkorea.search = saramin.search = lambda *a, **k: ([], "error")
            logs = []
            r = pipeline.collect(pipeline.CollectSettings(keywords=["임베디드"], sources=["jobkorea", "saramin"], target_count=20),
                                 today=date(2026, 12, 4), log=logs.append)
            self.assertEqual(r.jobs, [])
            self.assertTrue(any("인터넷" in m for m in logs), logs)
        finally:
            jobkorea.search, saramin.search, make, config.REQUEST_INTERVAL_SEC = old
            pipeline._Browser._make = staticmethod(make)


if __name__ == "__main__":
    unittest.main()
