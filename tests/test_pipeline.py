"""수집 흐름의 오류 처리 테스트: 한 단계가 실패해도 계속하고, Chrome 연결이 끊기면 새 창으로 이어간다."""
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

import config  # noqa: E402
import errlog  # noqa: E402
import pipeline  # noqa: E402
import test_core as T  # noqa: E402
from scraper import jobkorea  # noqa: E402

TODAY = date(2026, 11, 22)
STACK = ("Message: timeout: Timed out receiving message from renderer: 29.5\n"
         "Stacktrace:\nSymbols not available. Dumping unresolved backtrace:\n\t(No symbol) [0x7ff657e90f05]")


class WebDriverException(Exception):  # selenium 없이 같은 모양의 예외를 흉내 낸다
    pass


class FakeDriver:
    made = 0

    def __init__(self):
        FakeDriver.made += 1
        self.alive = True

    def quit(self):
        self.alive = False


class PipelineErrorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = (config.LOG_DIR, jobkorea.search, jobkorea.fill_detail, pipeline._Browser._make)
        self.old_interval = config.REQUEST_INTERVAL_SEC
        config.LOG_DIR = Path(self.tmp.name)
        config.REQUEST_INTERVAL_SEC = 0
        FakeDriver.made = 0
        pipeline._Browser._make = staticmethod(FakeDriver)
        self.logs = []

    def tearDown(self):
        config.LOG_DIR, jobkorea.search, jobkorea.fill_detail, pipeline._Browser._make = (
            self.old[0], self.old[1], self.old[2], staticmethod(self.old[3]))
        config.REQUEST_INTERVAL_SEC = self.old_interval
        self.tmp.cleanup()

    def run_collect(self, **kw):
        s = pipeline.CollectSettings(keywords=["임베디드", "펌웨어"], sources=["jobkorea"], **kw)
        return pipeline.collect(s, today=TODAY, log=self.logs.append)

    def test_short_message(self):
        e = WebDriverException(STACK)
        self.assertEqual(errlog.short(e), "WebDriverException: timeout: Timed out receiving message from renderer: 29.5")
        self.assertFalse(errlog.is_dead_session(e))
        self.assertTrue(errlog.is_dead_session(WebDriverException("Message: invalid session id")))

    def test_one_keyword_error_does_not_stop(self):
        def search(d, kw, *a, **k):
            if kw == "임베디드":
                raise WebDriverException(STACK)
            return [jobkorea.parse_card(c, kw, "f", TODAY) for c in T.CARDS], "ok"
        jobkorea.search = search
        jobkorea.fill_detail = lambda d, job, **k: True
        r = self.run_collect()
        self.assertEqual(len(r.jobs), 3)
        self.assertEqual(r.statuses["jobkorea:임베디드"], "error")
        self.assertTrue(any("건너뜀" in l for l in self.logs))
        log_file = next(Path(self.tmp.name).glob("error_*.log"))
        self.assertIn("Timed out receiving message", log_file.read_text(encoding="utf-8"))

    def test_dead_session_gets_new_window(self):
        jobkorea.search = lambda d, kw, *a, **k: ([jobkorea.parse_card(c, kw, "f", TODAY) for c in T.CARDS], "ok")
        calls = []

        def detail(d, job, **k):
            calls.append(job.job_id)
            if len(calls) == 2:
                raise WebDriverException("Message: invalid session id")
            return True
        jobkorea.fill_detail = detail
        r = self.run_collect()
        self.assertEqual(FakeDriver.made, 2)                 # 새 창을 한 번 더 열었다
        self.assertEqual(len(r.jobs), 3)
        self.assertEqual(calls.count(calls[1]), 2)           # 끊긴 공고를 새 창에서 다시 시도
        self.assertTrue(any("새 창" in l for l in self.logs))

    def test_window_keeps_dying_returns_partial(self):
        jobkorea.search = lambda d, kw, *a, **k: ([jobkorea.parse_card(c, kw, "f", TODAY) for c in T.CARDS], "ok")

        def detail(d, job, **k):
            raise WebDriverException("Message: no such window: target window already closed")
        jobkorea.fill_detail = detail
        r = self.run_collect()
        self.assertIn("중단", r.statuses)
        self.assertEqual(len(r.jobs), 3)                      # 목록에서 모은 공고는 돌려준다
        self.assertTrue(any("중단" in l for l in self.logs))

    def fake_site(self, last_page=4, per_page=20):
        """검색어마다 last_page쪽까지 있는 가짜 사이트. 요청한 (검색어, 페이지)를 기록한다."""
        from datetime import timedelta
        from models import Job
        self.requested = []

        def search(d, kw, field, today, pages=1, start=1, **k):
            self.requested.append((kw, start))
            jobs = [Job("jobkorea", f"{kw}-{start}-{i}", f"u{kw}{start}{i}", f"공고{start}-{i}", f"회사{i}",
                        deadline=TODAY + timedelta(days=1 + (start * 37 + i * 7) % 150), keywords=[kw])
                    for i in range(per_page)]
            return jobs, ("last" if start >= last_page else "ok")
        jobkorea.search = search
        self.opened = []
        jobkorea.fill_detail = lambda d, job, **k: self.opened.append(job.job_id) or True

    def test_stops_when_target_count_reached(self):
        self.fake_site()
        r = self.run_collect(target_count=100)                 # 검색어 2개를 번갈아 한 쪽(20건)씩, 검색어마다 몫 50
        self.assertEqual(len(r.jobs), 100)
        self.assertEqual(r.raw_count, 120)
        self.assertEqual(self.requested, [("임베디드", 1), ("펌웨어", 1), ("임베디드", 2), ("펌웨어", 2),
                                          ("임베디드", 3), ("펌웨어", 3)])
        by_kw = {kw: sum(1 for j in r.jobs if j.keywords[0] == kw) for kw in ("임베디드", "펌웨어")}
        self.assertEqual(by_kw, {"임베디드": 50, "펌웨어": 50})
        self.assertEqual(len(self.opened), 100)                 # 상세 페이지도 100건만
        self.assertEqual([j.deadline for j in r.jobs], sorted(j.deadline for j in r.jobs))
        self.assertTrue(any("100/100" in l for l in self.logs))

    def test_field_is_matching_keywords(self):
        from scraper import jobkorea as jk
        jk.search = lambda d, kw, *a, **k: ([jk.parse_card(c, kw, "", TODAY) for c in T.CARDS[:2]]
                                            + ([jk.parse_card(T.CARDS[2], kw, "", TODAY)] if kw == "펌웨어" else []), "last")
        jk.fill_detail = lambda d, job, **k: True
        r = self.run_collect()
        by_id = {j.job_id: j.field_name for j in r.jobs}
        self.assertEqual(by_id["50089017"], "임베디드·펌웨어")   # 두 검색어 모두에서 나온 공고
        self.assertEqual(by_id["50122222"], "펌웨어")
        self.assertEqual(pipeline.keyword_label(["a", "b", "a", ""]), "a·b")

    def test_small_target_requests_fewer_pages(self):
        self.fake_site()
        r = self.run_collect(target_count=30)
        self.assertEqual((len(r.jobs), len(self.requested)), (30, 2))

    def test_runs_out_of_pages(self):
        self.fake_site(last_page=2)
        r = self.run_collect(target_count=250)
        self.assertEqual(len(r.jobs), 80)                       # 2개 검색어 × 2쪽 × 20건
        self.assertEqual(len(self.requested), 4)                # 마지막 쪽 뒤로는 요청하지 않음
        self.assertTrue(any("목표 250건보다 적습니다" in l for l in self.logs))

    def test_target_count_range(self):
        ok = lambda n: not pipeline.CollectSettings(keywords=["a"], target_count=n).validate()
        self.assertEqual([ok(n) for n in (9, 10, 250, 251, 500)], [False, True, True, False, False])
        self.assertIn("10~250", pipeline.CollectSettings(keywords=["a"], target_count=500).validate()[0])


    def two_sites(self, saramin_per_page=40, saramin_last=4):
        """잡코리아(20건/쪽)와 사람인(40건/쪽) 가짜 사이트."""
        from datetime import timedelta
        from models import Job
        from scraper import saramin
        self.requested = []
        old = (saramin.search, saramin.fill_detail)
        self.addCleanup(lambda: setattr(saramin, "search", old[0]) or setattr(saramin, "fill_detail", old[1]))

        def make(source, per_page, last):
            def search(d, kw, field, today, pages=1, start=1, **k):
                self.requested.append((source, kw, start))
                # 잡코리아 공고가 모두 마감이 더 빠르게 만들어, 마감순만으로 뽑으면 한쪽에 쏠리게 한다
                base = 1 if source == "jobkorea" else 60
                jobs = [Job(source, f"{kw}-{start}-{i}", f"u{source}{kw}{start}{i}", f"{source}공고{kw}{start}-{i}",
                            f"{source}회사{kw}{start}{i}", deadline=TODAY + timedelta(days=base + i % 50), keywords=[kw])
                        for i in range(per_page)]
                return jobs, ("last" if start >= last else "ok")
            return search
        jobkorea.search = make("jobkorea", 20, 4)
        saramin.search = make("saramin", saramin_per_page, saramin_last)
        jobkorea.fill_detail = saramin.fill_detail = lambda d, job, **k: True

    def test_fair_between_sites_small_target(self):
        self.two_sites()
        s = pipeline.CollectSettings(keywords=["임베디드", "펌웨어"], sources=["jobkorea", "saramin"], target_count=15)
        r = pipeline.collect(s, today=TODAY, log=self.logs.append)
        by = {src: sum(1 for j in r.jobs if j.source == src) for src in ("jobkorea", "saramin")}
        self.assertEqual(by, {"jobkorea": 8, "saramin": 7})
        self.assertEqual(self.requested, [("jobkorea", "임베디드", 1), ("saramin", "임베디드", 1),
                                          ("jobkorea", "펌웨어", 1), ("saramin", "펌웨어", 1)])
        by_kw = {kw: sum(1 for j in r.jobs if j.keywords[0] == kw) for kw in ("임베디드", "펌웨어")}
        self.assertEqual(by_kw, {"임베디드": 8, "펌웨어": 7})       # 묶음 몫 4·4·4·3
        self.assertTrue(any("잡코리아 8/8, 사람인 7/7" in l for l in self.logs))

    def test_short_site_gives_its_share_to_other(self):
        self.two_sites(saramin_per_page=3, saramin_last=1)       # 사람인은 공고가 3건뿐
        s = pipeline.CollectSettings(keywords=["임베디드"], sources=["jobkorea", "saramin"], target_count=30)
        r = pipeline.collect(s, today=TODAY, log=self.logs.append)
        by = {src: sum(1 for j in r.jobs if j.source == src) for src in ("jobkorea", "saramin")}
        self.assertEqual(by, {"jobkorea": 27, "saramin": 3})
        self.assertEqual(len(r.jobs), 30)
        self.assertEqual(r.jobs, sorted(r.jobs, key=lambda j: j.deadline))  # 합친 뒤에도 마감순

    def test_quota_math(self):
        q = pipeline.fair_quotas
        self.assertEqual(q(15, ["a", "b"], {}, set()), {"a": 8, "b": 7})
        self.assertEqual(q(15, ["a", "b"], {"b": 2}, {"b"}), {"a": 13, "b": 2})
        self.assertEqual(q(10, ["a", "b", "c"], {"a": 1}, {"a"}), {"a": 1, "b": 5, "c": 4})
        self.assertEqual(q(100, ["a"], {}, set()), {"a": 100})


if __name__ == "__main__":
    unittest.main()
