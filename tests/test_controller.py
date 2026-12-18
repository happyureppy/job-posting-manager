"""화면 뒤의 동작 규칙(Controller): 설정, 저장, 통근, 평점."""
import sqlite3
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(ROOT))

from controller import Controller, UiSettings
from kakao_api import UsageCounter
from models import Commute, Job
from storage import Storage


def job(i, **kw):
    base = dict(source="jobkorea", job_id=str(i), url=f"https://x/{i}", title=f"공고{i}", company=f"회사{i}",
                deadline=date(2026, 12, i))
    base.update(kw)
    return Job(**base)


class FakeClient:
    def __init__(self, d):
        self.counter = UsageCounter(Path(d) / "u.json", limit=900)
        self.api_key = "x"

    def geocode_address(self, q):
        return (37.62, 127.06) if "광운로" in q else (37.50, 127.03)

    def search_place(self, q):
        return None

    def drive_minutes(self, o, d):
        self.counter.add()
        return 55, "ok"


class ControllerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.c = Controller(Storage(Path(self.tmp.name) / "t.db"), FakeClient(self.tmp.name))

    def tearDown(self):
        self.c.storage.close()
        self.tmp.cleanup()

    def test_settings_roundtrip_and_validation(self):
        s = UiSettings(keywords=["데이터 엔지니어", "ETL"], regions=["서울"], home_address="광운로 20")
        self.assertEqual(self.c.save_settings(s), [])
        again = Controller(self.c.storage, self.c.client).settings
        self.assertEqual((again.keywords, again.home_address), (["데이터 엔지니어", "ETL"], "광운로 20"))
        self.assertFalse(hasattr(again, "blind_aliases"))
        self.assertTrue(self.c.save_settings(UiSettings(keywords=[" "])))
        self.assertFalse(hasattr(again, "field_name"))
        self.assertTrue(again.auto_commute)
        s.auto_commute = False
        self.c.save_settings(s)
        self.assertFalse(Controller(self.c.storage, self.c.client).load_settings().auto_commute)

    def test_record_flow_between_tabs(self):
        jobs = [job(1), job(2)]
        self.c.accept_results(jobs)
        self.assertTrue(self.c.set_record(jobs[0], True, False, " 포트폴리오 "))
        self.assertEqual([j.job_id for j in self.c.saved], ["1"])
        self.assertEqual(self.c.saved[0].memo, "포트폴리오")
        again = [job(1, title="제목 변경"), job(3)]
        self.c.accept_results(again)
        self.assertTrue(again[0].interested and again[0].saved)
        self.assertEqual(self.c.saved[0].title, "제목 변경")
        self.c.unsave(self.c.saved[0])
        self.assertFalse(again[0].saved or again[0].interested)
        self.assertEqual(self.c.saved, [])

    def test_clearing_all_fields_unsaves(self):
        j = job(1)
        self.c.accept_results([j])
        self.c.set_record(j, False, True, "")
        self.assertFalse(self.c.set_record(j, False, False, "  "))
        self.assertEqual(self.c.saved, [])

    def test_view_commute_filter_and_sort(self):
        a, b, c = job(1), job(2), job(3)
        a.commute, b.commute = Commute(10, 70, "ok"), Commute(5, 30, "ok")
        self.c.accept_results([a, b, c])
        self.c.settings.max_commute_min = 60
        from datetime import datetime
        now = datetime(2026, 11, 22, 12, 0)
        self.assertEqual([j.job_id for j in self.c.view("latest", "commute", True, now=now)], ["2", "3"])
        self.assertEqual([j.job_id for j in self.c.view("latest", "deadline", now=now)], ["1", "2", "3"])
        later = datetime(2026, 12, 2, 15, 0)
        self.assertEqual([j.job_id for j in self.c.view("latest", "deadline", now=later)], ["2", "3", "1"])

    def test_drive_and_route_url(self):
        self.c.settings.home_address = "서울 노원구 광운로 20"
        import config
        old, config.KAKAO_REST_API_KEY = config.KAKAO_REST_API_KEY, "x"
        try:
            j = job(1, address="서울특별시 강남구 테헤란로 231 (역삼동)")
            self.c.accept_results([j])
            msg = self.c.fill_drive([j])
        finally:
            config.KAKAO_REST_API_KEY = old
        self.assertIn("자동차 시간 1/1건", msg)
        self.assertEqual((j.commute.drive_min, j.geo.level), (55, "address"))
        self.assertTrue(self.c.route_url(j).startswith("https://map.kakao.com/link/by/car/"))
        j.company = "A/B"
        self.assertEqual(self.c.route_url(j).count("/"), 7)

    def test_home_missing_message(self):
        self.assertIn("출발지", self.c.fill_drive([job(1)]))

    def test_export_saved_only(self):
        from openpyxl import load_workbook
        a, b = job(1), job(2)
        self.c.accept_results([a, b])
        self.c.set_record(b, False, True, "")
        p = self.c.export(Path(self.tmp.name) / "o.xlsx", today=date(2026, 11, 22))
        ws = load_workbook(p).active
        self.assertEqual(ws.max_row, 2)
        self.assertEqual(ws["B2"].value, "공고2")

    def test_ratings(self):
        from models import Company
        a, b, c = job(1, company="가회사"), job(2, company="가회사"), job(3, company="나회사")
        self.c.accept_results([a, b, c])
        self.assertEqual(self.c.rating_targets([a, b, c]), ["가회사", "나회사"])
        self.c.set_record(a, True, False, "")
        self.c.apply_rating("가회사", Company("가회사", rating=3.5, review_count=40, rating_status="ok"))
        self.c.apply_rating("나회사", Company("나회사", rating=4.0, review_count=9, rating_status="ok"))
        self.assertEqual((a.rating.rating, b.rating.rating, c.rating.rating), (3.5, 3.5, 4.0))
        self.assertEqual(self.c.saved[0].rating.rating, 3.5)
        self.assertEqual(self.c.rating_targets([a, b, c]), [])
        self.assertEqual(self.c.rating_targets([a], force=True), ["가회사"])
        self.c.apply_rating("가회사", Company("가회사", rating_status="failed"))
        self.assertEqual((a.rating.rating, a.rating.rating_status), (3.5, "failed"))
        fresh = Controller(self.c.storage, self.c.client)
        self.assertEqual(fresh.saved[0].rating.rating, 3.5)
        self.assertIsNone(self.c.storage.company_rating("나회사"))
        d = job(4, company="나회사")
        self.c.accept_results([d])
        self.assertEqual(d.rating.rating, 4.0)

    def test_save_button(self):
        a, b, c = job(1), job(2), job(3)
        self.c.accept_results([a, b, c])
        self.assertEqual(self.c.save_jobs([a, b, a]), 2)
        self.assertTrue(a.saved and a.interested and b.saved and not c.saved)
        self.assertEqual(len(self.c.saved), 2)
        self.assertEqual(self.c.save_jobs([a, c]), 1)
        self.assertEqual(len(self.c.saved), 3)
        self.assertEqual(self.c.save_jobs([]), 0)
        self.c.unsave(a)
        self.assertEqual(len(self.c.saved), 2)

    def test_bulk_actions_commit_once_each(self):
        jobs = [job(i) for i in range(1, 21)]
        self.c.accept_results(jobs)
        statements = []
        self.c.storage.conn.set_trace_callback(statements.append)
        self.c.save_jobs(jobs)
        self.assertEqual(statements.count("COMMIT"), 1)
        statements.clear()
        self.c.accept_results([job(i) for i in range(1, 21)])
        self.assertEqual(statements.count("COMMIT"), 1)
        self.assertTrue(all(j.saved for j in self.c.latest))
        statements.clear()
        self.c.unsave_jobs(self.c.saved)
        self.assertEqual(statements.count("COMMIT"), 1)
        self.assertFalse(any(j.saved for j in self.c.latest))
        self.assertEqual(self.c.saved, [])

    def test_batch_failure_leaves_database_and_tabs_unchanged(self):
        jobs = [job(1), job(2)]
        self.c.accept_results(jobs)
        conn = self.c.storage.conn
        conn.execute("CREATE TRIGGER refuse BEFORE INSERT ON saved_jobs WHEN NEW.job_id='2' "
                     "BEGIN SELECT RAISE(ABORT, 'test'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.c.save_jobs(jobs)
        self.assertFalse(conn.in_transaction)
        self.assertFalse(any(j.saved or j.interested for j in jobs))
        self.assertEqual(self.c.storage.load_saved(), [])
        self.assertEqual(conn.execute("SELECT count(*) FROM companies").fetchone()[0], 0)

    def test_changing_origin_clears_saved_distances_on_restart(self):
        self.c.save_settings(UiSettings(keywords=["개발"], home_address="서울역"))
        self.c.save_jobs([job(1, commute=Commute(10, 20, "ok"))])
        self.assertEqual(self.c.saved[0].commute.straight_km, 10)
        self.c.save_settings(UiSettings(keywords=["개발"], home_address="강남역"))
        again = Controller(self.c.storage, self.c.client)
        self.assertIsNone(again.saved[0].commute)

    def test_manual_commute_syncs_both_tabs(self):
        j = job(1)
        self.c.accept_results([j])
        self.c.save_jobs([j])
        self.c.saved[0].commute = Commute(10, 20, "ok")
        self.c.sync_drive(self.c.saved)
        self.assertEqual(j.commute.drive_min, 20)

    def test_moved_workplace_invalidates_saved_distance(self):
        self.c.save_jobs([job(1, address="서울역", commute=Commute(10, 20, "ok"))])
        self.c.accept_results([job(1, address="강남역")])
        self.assertIsNone(self.c.saved[0].commute)
        self.assertEqual(self.c.saved[0].address, "강남역")

    def test_ratings_collected_with_jobs(self):
        from models import Company
        r = Company("가회사", rating=3.9, review_count=12, rating_status="ok")
        a, b = job(1, company="가회사"), job(2, company="가회사")
        a.rating = b.rating = r
        self.c.accept_results([a, b])
        self.assertEqual(self.c.rating_targets([a, b]), [])
        self.c.set_record(a, True, False, "")
        self.assertEqual(self.c.saved[0].rating.rating, 3.9)
        self.assertTrue(self.c.settings.to_collect().with_rating)

    def test_old_alias_setting_is_ignored(self):
        self.c.storage.set_setting("blind_aliases", {"신세계I&C": "신세계아이앤씨"})
        again = Controller(self.c.storage, self.c.client).settings
        self.assertFalse(hasattr(again, "blind_aliases"))


if __name__ == "__main__":
    unittest.main()
