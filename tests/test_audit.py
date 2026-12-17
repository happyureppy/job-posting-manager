"""오류 점검에서 찾은 문제의 재현 테스트. 고치기 전에는 실패하고, 고친 뒤에는 통과해야 한다."""
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

import config  # noqa: E402
import pipeline  # noqa: E402
from commute import Locator, fill_straight  # noqa: E402
from kakao_api import ApiError  # noqa: E402
from models import Geo, Job  # noqa: E402
from scraper import blind, jobkorea, saramin  # noqa: E402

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
        self.old = (jobkorea.search, saramin.search, jobkorea.fill_detail, saramin.fill_detail,
                    pipeline._Browser._make, config.REQUEST_INTERVAL_SEC)
        pipeline._Browser._make = staticmethod(FakeDriver)
        config.REQUEST_INTERVAL_SEC = 0
        jobkorea.fill_detail = saramin.fill_detail = lambda d, job, **k: True

    def tearDown(self):
        (jobkorea.search, saramin.search, jobkorea.fill_detail, saramin.fill_detail,
         make, config.REQUEST_INTERVAL_SEC) = self.old
        pipeline._Browser._make = staticmethod(make)

    def test_spare_quota_used_when_pages_run_out(self):
        """페이지 상한에서 끝나도, 한 사이트의 남는 공고로 다른 사이트의 모자란 몫을 채운다."""
        jobkorea.search = lambda d, kw, *a, start=1, **k: (make_jobs("jobkorea", 20, start * 100), "ok")
        saramin.search = lambda d, kw, *a, start=1, **k: (make_jobs("saramin", 5, start * 100), "ok")
        s = pipeline.CollectSettings(keywords=["임베디드"], target_count=30, max_pages=1)
        r = pipeline.collect(s, today=TODAY, log=lambda m: None)
        self.assertEqual(len(r.jobs), 25)   # 고치기 전: 20 (잡코리아 15 + 사람인 5)

    def test_same_page_again_stops_keyword(self):
        """마지막 페이지를 넘겨도 사이트가 같은 공고를 다시 주면, 그 검색어를 끝난 것으로 본다."""
        calls = []

        def search(d, kw, *a, start=1, **k):
            calls.append(start)
            return make_jobs("jobkorea", 20), "ok"   # 몇 페이지를 요청해도 같은 20건
        jobkorea.search = search
        s = pipeline.CollectSettings(keywords=["임베디드"], sources=["jobkorea"], target_count=100, max_pages=10)
        pipeline.collect(s, today=TODAY, log=lambda m: None)
        self.assertLessEqual(len(calls), 2)   # 고치기 전: 10페이지 모두 요청


class ScraperTest(unittest.TestCase):
    def test_blind_url_keeps_slash_in_name(self):
        self.assertNotIn("/A/B", blind.company_url("A/B"))

    def test_blind_count_with_comma(self):
        ld = ['{"@type": "EmployerAggregateRating", "ratingValue": "3.4", "ratingCount": "1,234"}']
        self.assertEqual(blind.parse_rating(ld)["count"], 1234)

    def test_jobkorea_structured_requirements_are_ignored(self):
        """JSON-LD의 경력·학력이 문자열이 아닌 객체여도 문자열 칸에 넣지 않는다 (DB·Excel 저장 오류 방지)."""
        job = make_jobs("jobkorea", 1)[0]
        job.career = ""
        jobkorea.apply_detail(job, {"experience": {"@type": "OccupationalExperienceRequirements", "monthsOfExperience": 36},
                                    "education": {"@type": "EducationalOccupationalCredential"}})
        self.assertIsInstance(job.career, str)
        self.assertIsInstance(job.education, str)

    def test_saramin_detail_js_no_document_fallback(self):
        self.assertNotIn("|| document;", saramin.DETAIL_JS)


class DeadlineTest(unittest.TestCase):
    def test_24_00_does_not_crash(self):
        job = make_jobs("saramin", 1)[0]
        job.deadline_time = "24:00"
        self.assertFalse(job.is_expired(datetime.combine(job.deadline, datetime.min.time())))


class LocatorTest(unittest.TestCase):
    def test_stops_calling_after_auth_error(self):
        """키가 틀렸으면 공고마다 API를 다시 부르지 않는다 (50건 × 최대 3번 × 5초 대기 방지)."""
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
        """메시지 처리 중 오류가 나도 나머지 메시지를 계속 처리해 화면이 '수집 중'에서 멈추지 않는다.
        (Qt 화면은 QTimer가 계속 poll을 부르므로, 메시지마다 try로 감싸 두었는지 확인)"""
        src = (ROOT / "qtui/window.py").read_text(encoding="utf-8")
        body = src[src.index("    def poll(self)"):src.index("    def _handle")]
        self.assertIn("self._handle(kind, payload)", body)
        self.assertIn("except Exception", body)
        self.assertIn("self.set_busy(False)", body)


if __name__ == "__main__":
    unittest.main()


class KeywordFairTest(CollectTest):
    def test_small_target_uses_every_keyword(self):
        """목표 건수가 작아도 모든 검색어를 검색해 결과에 고르게 섞는다."""
        def mk(src):
            return lambda d, kw, *a, start=1, **k: (
                [Job(src, f"{kw}{start}-{i}", "u", f"{kw} 공고{i}", f"{src}{kw}회사{i}", location="서울",
                     deadline=TODAY + timedelta(days=5 + i), keywords=[kw]) for i in range(20)], "ok")
        jobkorea.search, saramin.search = mk("jobkorea"), mk("saramin")
        s = pipeline.CollectSettings(keywords=["임베디드", "펌웨어", "MCU", "임베디드 "], target_count=15)
        r = pipeline.collect(s, today=TODAY, log=lambda m: None)
        by = {}
        for j in r.jobs:
            by[(j.source, j.keywords[0])] = by.get((j.source, j.keywords[0]), 0) + 1
        self.assertEqual(len(r.jobs), 15)
        self.assertEqual(len(by), 6)                              # 사이트 2 × 검색어 3 (중복 검색어는 하나로)
        self.assertTrue(all(2 <= n <= 3 for n in by.values()), by)

    def test_short_keyword_gives_share_to_others(self):
        """공고가 적은 검색어의 몫은 다른 검색어가 채운다."""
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
    """통근 조회를 다시 눌러도 이미 조회한 공고는 다시 계산하지 않는다."""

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
            def transit_minutes(self, o, d):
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
        jobs, skipped = self.c.transit_targets(self.jobs, limit=10)
        if jobs:
            self.c.fill_transit(jobs)
        return len(jobs), skipped

    def test_next_ten_each_press(self):
        self.assertEqual(self.press(), (10, 0))
        self.assertEqual(self.press(), (10, 10))
        self.assertEqual(self.press(), (5, 20))
        self.assertEqual(self.press(), (0, 25))
        self.assertEqual(len(self.calls), 25)               # 공고마다 딱 한 번

    def test_kept_after_recollect(self):
        self.press()
        again = make_jobs("saramin", 25)                     # 같은 공고를 다시 수집 (새 객체)
        for i, j in enumerate(again):
            j.geo = Geo(37.5 + i / 100, 127.0, "address")
        self.c.accept_results(again)
        self.jobs = again
        self.assertEqual(self.press(), (10, 10))             # 앞 10건은 건너뛰고 다음 10건

    def test_home_change_requeries(self):
        from controller import UiSettings
        self.press()
        self.assertEqual(self.c.save_settings(UiSettings(keywords=["임베디드"], home_address="강남역")), [])
        self.assertEqual(self.press(), (10, 0))              # 출발지가 바뀌면 처음부터 다시
