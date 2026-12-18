"""수집 흐름: 오류가 나도 계속 수집, Chrome 다시 열기, 몫 나누기와 페이지 수."""
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

import config
import errlog
import pipeline
import test_core as T
from scraper import jobkorea

TODAY = date(2026, 11, 22)
STACK = ("Message: timeout: Timed out receiving message from renderer: 29.5\n"
         "Stacktrace:\nSymbols not available. Dumping unresolved backtrace:\n\t(No symbol) [0x7ff657e90f05]")


class WebDriverException(Exception):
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
        self.old = (config.LOG_DIR, jobkorea.search, jobkorea.fill_details, pipeline._Browser._make)
        self.old_interval = config.REQUEST_INTERVAL_SEC
        config.LOG_DIR = Path(self.tmp.name)
        config.REQUEST_INTERVAL_SEC = 0
        FakeDriver.made = 0
        pipeline._Browser._make = staticmethod(FakeDriver)
        self.logs = []

    def tearDown(self):
        config.LOG_DIR, jobkorea.search, jobkorea.fill_details, pipeline._Browser._make = (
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
        jobkorea.fill_details = lambda d, jobs, **k: len(jobs)
        r = self.run_collect()
        self.assertEqual(len(r.jobs), 3)
        self.assertEqual(r.statuses["jobkorea:임베디드"], "error")
        self.assertTrue(any("건너뜀" in l for l in self.logs))
        log_file = next(Path(self.tmp.name).glob("error_*.log"))
        self.assertIn("Timed out receiving message", log_file.read_text(encoding="utf-8"))

    def test_dead_session_gets_new_window(self):
        jobkorea.search = lambda d, kw, *a, **k: ([jobkorea.parse_card(c, kw, "f", TODAY) for c in T.CARDS], "ok")
        calls = []

        def detail(d, jobs, **k):
            calls.append([j.job_id for j in jobs])
            if len(calls) == 1:
                raise WebDriverException("Message: invalid session id")
            return len(jobs)
        jobkorea.fill_details = detail
        r = self.run_collect()
        self.assertEqual(FakeDriver.made, 2)
        self.assertEqual(len(r.jobs), 3)
        self.assertEqual(calls[0], calls[1])
        self.assertTrue(any("새 창" in l for l in self.logs))

    def test_window_keeps_dying_returns_partial(self):
        jobkorea.search = lambda d, kw, *a, **k: ([jobkorea.parse_card(c, kw, "f", TODAY) for c in T.CARDS], "ok")

        def detail(d, jobs, **k):
            raise WebDriverException("Message: no such window: target window already closed")
        jobkorea.fill_details = detail
        r = self.run_collect()
        self.assertIn("중단", r.statuses)
        self.assertEqual(len(r.jobs), 3)
        self.assertTrue(any("중단" in l for l in self.logs))

    def fake_site(self, last_page=4, per_page=20):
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
        jobkorea.fill_details = lambda d, jobs, **k: len([self.opened.append(j.job_id) for j in jobs])

    def test_stops_when_target_count_reached(self):
        self.fake_site()
        r = self.run_collect(target_count=100)
        self.assertEqual(len(r.jobs), 100)
        self.assertEqual(r.raw_count, 120)
        self.assertEqual(self.requested, [("임베디드", 1), ("펌웨어", 1), ("임베디드", 2), ("펌웨어", 2),
                                          ("임베디드", 3), ("펌웨어", 3)])
        by_kw = {kw: sum(1 for j in r.jobs if j.keywords[0] == kw) for kw in ("임베디드", "펌웨어")}
        self.assertEqual(by_kw, {"임베디드": 50, "펌웨어": 50})
        self.assertEqual(len(self.opened), 100)
        self.assertEqual([j.deadline for j in r.jobs], sorted(j.deadline for j in r.jobs))
        self.assertTrue(any("100/100" in l for l in self.logs))

    def test_field_is_matching_keywords(self):
        from scraper import jobkorea as jk
        jk.search = lambda d, kw, *a, **k: ([jk.parse_card(c, kw, "", TODAY) for c in T.CARDS[:2]]
                                            + ([jk.parse_card(T.CARDS[2], kw, "", TODAY)] if kw == "펌웨어" else []), "last")
        jk.fill_details = lambda d, jobs, **k: len(jobs)
        r = self.run_collect()
        by_id = {j.job_id: j.field_name for j in r.jobs}
        self.assertEqual(by_id["50089017"], "임베디드·펌웨어")
        self.assertEqual(by_id["50122222"], "펌웨어")
        self.assertEqual(pipeline.keyword_label(["a", "b", "a", ""]), "a·b")

    def test_small_target_requests_fewer_pages(self):
        self.fake_site()
        r = self.run_collect(target_count=30)
        self.assertEqual((len(r.jobs), len(self.requested)), (30, 2))

    def test_runs_out_of_pages(self):
        self.fake_site(last_page=2)
        r = self.run_collect(target_count=250)
        self.assertEqual(len(r.jobs), 80)
        self.assertEqual(len(self.requested), 4)
        self.assertTrue(any("목표 250건보다 적습니다" in l for l in self.logs))

    def test_target_count_range(self):
        ok = lambda n: not pipeline.CollectSettings(keywords=["a"], target_count=n).validate()
        self.assertEqual([ok(n) for n in (10, 19, 20, 250, 251)], [False, False, True, True, False])
        self.assertIn("20~250", pipeline.CollectSettings(keywords=["a"], target_count=500).validate()[0])


    def two_sites(self, saramin_per_page=40, saramin_last=4):
        from datetime import timedelta
        from models import Job
        from scraper import saramin
        self.requested = []
        old = (saramin.search, saramin.fill_details)
        self.addCleanup(lambda: setattr(saramin, "search", old[0]) or setattr(saramin, "fill_details", old[1]))

        def make(source, per_page, last):
            def search(d, kw, field, today, pages=1, start=1, **k):
                self.requested.append((source, kw, start))
                base = 1 if source == "jobkorea" else 60
                jobs = [Job(source, f"{kw}-{start}-{i}", f"u{source}{kw}{start}{i}", f"{source}공고{kw}{start}-{i}",
                            f"{source}회사{kw}{start}{i}", deadline=TODAY + timedelta(days=base + i % 50), keywords=[kw])
                        for i in range(per_page)]
                return jobs, ("last" if start >= last else "ok")
            return search
        jobkorea.search = make("jobkorea", 20, 4)
        saramin.search = make("saramin", saramin_per_page, saramin_last)
        jobkorea.fill_details = saramin.fill_details = lambda d, jobs, **k: len(jobs)

    def test_fair_between_sites_small_target(self):
        self.two_sites()
        s = pipeline.CollectSettings(keywords=["임베디드", "펌웨어"], sources=["jobkorea", "saramin"], target_count=21)
        r = pipeline.collect(s, today=TODAY, log=self.logs.append)
        by = {src: sum(1 for j in r.jobs if j.source == src) for src in ("jobkorea", "saramin")}
        self.assertEqual(by, {"jobkorea": 11, "saramin": 10})
        self.assertEqual(self.requested, [("jobkorea", "임베디드", 1), ("saramin", "임베디드", 1),
                                          ("jobkorea", "펌웨어", 1), ("saramin", "펌웨어", 1)])
        by_kw = {kw: sum(1 for j in r.jobs if j.keywords[0] == kw) for kw in ("임베디드", "펌웨어")}
        self.assertEqual(by_kw, {"임베디드": 11, "펌웨어": 10})
        self.assertTrue(any("잡코리아 11/11, 사람인 10/10" in l for l in self.logs))

    def test_short_site_gives_its_share_to_other(self):
        self.two_sites(saramin_per_page=3, saramin_last=1)
        s = pipeline.CollectSettings(keywords=["임베디드"], sources=["jobkorea", "saramin"], target_count=30)
        r = pipeline.collect(s, today=TODAY, log=self.logs.append)
        by = {src: sum(1 for j in r.jobs if j.source == src) for src in ("jobkorea", "saramin")}
        self.assertEqual(by, {"jobkorea": 27, "saramin": 3})
        self.assertEqual(len(r.jobs), 30)
        self.assertEqual(r.jobs, sorted(r.jobs, key=lambda j: j.deadline))

    def test_quota_math(self):
        q = pipeline.fair_quotas
        self.assertEqual(q(15, ["a", "b"], {}, set()), {"a": 8, "b": 7})
        self.assertEqual(q(15, ["a", "b"], {"b": 2}, {"b"}), {"a": 13, "b": 2})
        self.assertEqual(q(10, ["a", "b", "c"], {"a": 1}, {"a"}), {"a": 1, "b": 5, "c": 4})
        self.assertEqual(q(100, ["a"], {}, set()), {"a": 100})


if __name__ == "__main__":
    unittest.main()
