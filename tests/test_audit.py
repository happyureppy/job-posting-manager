"""수집 흐름의 경계 상황 점검: 몫 채우기, 같은 페이지 반복, 오류 처리, 통근 대상 고르기."""
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

import config
import pipeline
from commute import Locator, fill_straight
from kakao_api import ApiError
from models import Geo, Job
from scraper import jobkorea, jobplanet, saramin

TODAY = date(2026, 11, 22)


def make_jobs(source, n, start=0):
    return [Job(source=source, job_id=str(start + i), url=f"u{source}{start + i}", title=f"{source} 공고 {start + i}",
                company=f"{source}회사{start + i}", location="서울 강남구",
                deadline=TODAY + timedelta(days=10)) for i in range(n)]


class FakeDriver:
    def quit(self):
        pass


class CollectTest(unittest.TestCase):
    def setUp(self):
        self.old = (jobkorea.search, saramin.search, jobkorea.fill_details, saramin.fill_details,
                    pipeline._Browser._make, config.REQUEST_INTERVAL_SEC)
        pipeline._Browser._make = staticmethod(FakeDriver)
        config.REQUEST_INTERVAL_SEC = 0
        jobkorea.fill_details = saramin.fill_details = lambda d, jobs, **k: len(jobs)

    def tearDown(self):
        (jobkorea.search, saramin.search, jobkorea.fill_details, saramin.fill_details,
         make, config.REQUEST_INTERVAL_SEC) = self.old
        pipeline._Browser._make = staticmethod(make)

    def test_spare_quota_used_when_pages_run_out(self):
        jobkorea.search = lambda d, kw, *a, start=1, **k: (make_jobs("jobkorea", 20, start * 100), "ok")
        saramin.search = lambda d, kw, *a, start=1, **k: (make_jobs("saramin", 5, start * 100), "ok")
        s = pipeline.CollectSettings(keywords=["임베디드"], sources=["jobkorea", "saramin"], target_count=30, max_pages=1)
        r = pipeline.collect(s, today=TODAY, log=lambda m: None)
        self.assertEqual(len(r.jobs), 25)

    def test_quota_reassigned_resumes_at_next_unread_page(self):
        calls = []

        def search(d, kw, *args, start=1, **kwargs):
            calls.append(start)
            return make_jobs("jobkorea", 10, start * 100), "ok"

        jobkorea.search = search
        saramin.search = lambda d, kw, *a, start=1, **k: (
            make_jobs("saramin", 2, start * 100), "ok" if start == 1 else "last")
        settings = pipeline.CollectSettings(keywords=["개발"], sources=["jobkorea", "saramin"],
                                            target_count=20, max_pages=2)
        result = pipeline.collect(settings, today=TODAY, log=lambda _: None)
        self.assertEqual(calls, [1, 2])
        self.assertEqual(len(result.jobs), 20)

    def test_same_page_again_stops_keyword(self):
        calls = []

        def search(d, kw, *a, start=1, **k):
            calls.append(start)
            return make_jobs("jobkorea", 20), "ok"
        jobkorea.search = search
        s = pipeline.CollectSettings(keywords=["임베디드"], sources=["jobkorea"], target_count=100, max_pages=10)
        pipeline.collect(s, today=TODAY, log=lambda m: None)
        self.assertLessEqual(len(calls), 2)


class ScraperTest(unittest.TestCase):
    def test_keywords_follow_merged_job_and_correct_deadline(self):
        pool = pipeline._Pool(pipeline.CollectSettings(), TODAY)
        a, b = make_jobs("jobkorea", 2)
        b.company, b.title = a.company, a.title
        b.deadline += timedelta(days=1)
        c, d = make_jobs("saramin", 1)[0], make_jobs("saramin", 1)[0]
        for item, kw in ((c, "개발"), (d, "펌웨어")):
            item.company, item.title, item.deadline, item.keywords = b.company, b.title, b.deadline, [kw]
        pool.add([a, b, c, d])
        self.assertEqual(pool.accepted, [a, b])
        self.assertEqual(b.keywords, ["개발", "펌웨어"])
        self.assertEqual(b.also_on, {"saramin": c.url})

    def test_rating_search_page_keeps_slash_in_name(self):
        self.assertNotIn("/A/B", jobplanet.search_page("A/B"))

    def test_rating_count_with_comma(self):
        info = jobplanet.parse_og_title("삼성전자(주) 2026년 기업정보 | 기업리뷰 11,534건, 3.8 리뷰평점")
        self.assertEqual(info["count"], 11534)

    def test_jobkorea_structured_requirements_are_ignored(self):
        job = make_jobs("jobkorea", 1)[0]
        job.career = ""
        jobkorea.apply_detail(job, {"experience": {"@type": "OccupationalExperienceRequirements", "monthsOfExperience": 36},
                                    "education": {"@type": "EducationalOccupationalCredential"}})
        self.assertIsInstance(job.career, str)
        self.assertIsInstance(job.education, str)

    def test_saramin_detail_no_document_fallback(self):
        from scraper.common import FETCH_JS
        body = FETCH_JS[FETCH_JS.index("saramin_detail"):FETCH_JS.index("jp_sitemap")]
        self.assertIn("{found: false}", body)
        self.assertNotIn("|| document", body)


class DeadlineTest(unittest.TestCase):
    def test_24_00_does_not_crash(self):
        job = make_jobs("saramin", 1)[0]
        job.deadline_time = "24:00"
        self.assertFalse(job.is_expired(datetime.combine(job.deadline, datetime.min.time())))


class LocatorTest(unittest.TestCase):
    def test_stops_calling_after_auth_error(self):
        calls = []

        class BadClient:
            def geocode_address(self, q):
                calls.append(q)
                raise ApiError("auth", "HTTP 401")
            search_place = geocode_address

        jobs = make_jobs("jobkorea", 20)
        for j in jobs:
            j.address = f"서울 강남구 테헤란로 {j.job_id}"
        fill_straight(jobs, Geo(37.5, 127.0, "address"), Locator(BadClient()))
        self.assertLessEqual(len(calls), 3)
        self.assertTrue(all(j.commute.status == "failed" for j in jobs))


class PollTest(unittest.TestCase):
    def test_poll_survives_handler_error(self):
        src = (ROOT / "qtui/window.py").read_text(encoding="utf-8")
        body = src[src.index("    def poll(self)"):src.index("    def _handle")]
        self.assertIn("self._handle(kind, payload)", body)
        self.assertIn("except Exception", body)
        self.assertIn("self.set_busy(False)", body)


class KeywordFairTest(CollectTest):
    def test_small_target_uses_every_keyword(self):
        def mk(src):
            return lambda d, kw, *a, start=1, **k: (
                [Job(src, f"{kw}{start}-{i}", "u", f"{kw} 공고{i}", f"{src}{kw}회사{i}", location="서울",
                     deadline=TODAY + timedelta(days=5 + i), keywords=[kw]) for i in range(20)], "ok")
        jobkorea.search, saramin.search = mk("jobkorea"), mk("saramin")
        s = pipeline.CollectSettings(keywords=["임베디드", "펌웨어", "MCU", "임베디드 "], sources=["jobkorea", "saramin"],
                                     target_count=21)
        r = pipeline.collect(s, today=TODAY, log=lambda m: None)
        by = {}
        for j in r.jobs:
            by[(j.source, j.keywords[0])] = by.get((j.source, j.keywords[0]), 0) + 1
        self.assertEqual(len(r.jobs), 21)
        self.assertEqual(len(by), 6)
        self.assertTrue(all(3 <= n <= 4 for n in by.values()), by)

    def test_short_keyword_gives_share_to_others(self):
        def search(d, kw, *a, start=1, **k):
            n = 2 if kw == "희귀" else 20
            return [Job("jobkorea", f"{kw}{start}-{i}", "u", f"{kw} 공고{i}", f"{kw}회사{start}{i}", location="서울",
                        deadline=TODAY + timedelta(days=5 + i), keywords=[kw]) for i in range(n)], \
                ("last" if kw == "희귀" else "ok")
        jobkorea.search = search
        s = pipeline.CollectSettings(keywords=["희귀", "흔함"], sources=["jobkorea"], target_count=30)
        r = pipeline.collect(s, today=TODAY, log=lambda m: None)
        by = {kw: sum(1 for j in r.jobs if j.keywords[0] == kw) for kw in ("희귀", "흔함")}
        self.assertEqual(by, {"희귀": 2, "흔함": 28})


class FinalQuotaTest(unittest.TestCase):
    def test_final_quotas(self):
        def picked(target, counts):
            q = pipeline.final_quotas(target, list(counts), counts)
            return {s: min(q[s], counts[s]) for s in counts}
        self.assertEqual(picked(30, {"a": 20, "b": 5}), {"a": 20, "b": 5})
        self.assertEqual(picked(30, {"a": 40, "b": 3}), {"a": 27, "b": 3})
        self.assertEqual(picked(15, {"a": 40, "b": 40}), {"a": 8, "b": 7})
        self.assertEqual(picked(10, {"a": 0, "b": 1, "c": 50}), {"a": 0, "b": 1, "c": 9})
        self.assertEqual(picked(10, {"a": 0}), {"a": 0})


class TransitRepeatTest(unittest.TestCase):
    def setUp(self):
        from controller import Controller, UiSettings
        from storage import Storage
        self.tmp = tempfile.TemporaryDirectory()
        self.old_key, config.KAKAO_REST_API_KEY = config.KAKAO_REST_API_KEY, "test-key"
        self.calls = []
        calls = self.calls

        class Client:
            class counter:
                limit = 900
                @staticmethod
                def used_today():
                    return len(calls)
            def drive_minutes(self, o, d):
                calls.append(d)
                return 30, "ok"
            def geocode_address(self, q):
                return (37.5, 127.0)
            search_place = geocode_address
        self.c = Controller(Storage(Path(self.tmp.name) / "t.db"), Client())
        self.c.settings = UiSettings(keywords=["임베디드"], home_address="서울역")
        self.jobs = make_jobs("saramin", 25)
        for i, j in enumerate(self.jobs):
            j.geo = Geo(37.5 + i / 100, 127.0, "address")
        self.c.accept_results(self.jobs)

    def tearDown(self):
        self.c.storage.close()
        self.tmp.cleanup()
        config.KAKAO_REST_API_KEY = self.old_key

    def press(self):
        jobs, skipped = self.c.drive_targets(self.jobs, limit=10)
        if jobs:
            self.c.fill_drive(jobs)
        return len(jobs), skipped

    def test_next_ten_each_press(self):
        self.assertEqual(self.press(), (10, 0))
        self.assertEqual(self.press(), (10, 10))
        self.assertEqual(self.press(), (5, 20))
        self.assertEqual(self.press(), (0, 25))
        self.assertEqual(len(self.calls), 25)

    def test_kept_after_recollect(self):
        self.press()
        again = make_jobs("saramin", 25)
        for i, j in enumerate(again):
            j.geo = Geo(37.5 + i / 100, 127.0, "address")
        self.c.accept_results(again)
        self.jobs = again
        self.assertEqual(self.press(), (10, 10))

    def test_home_change_requeries(self):
        from controller import UiSettings
        self.press()
        self.assertEqual(self.c.save_settings(UiSettings(keywords=["임베디드"], home_address="강남역")), [])
        self.assertEqual(self.press(), (10, 0))

    def test_stop_during_routing(self):
        self.c.fill_drive(self.jobs, stop=lambda: len(self.calls) >= 2)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.c.drive_targets(self.jobs)[1], 2)


if __name__ == "__main__":
    unittest.main()
