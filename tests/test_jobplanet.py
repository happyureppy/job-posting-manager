"""잡플래닛 평점: 회사명 열쇠, 사이트맵 목록(필요한 만큼만·30일 보관), 제목 해석, 평점 결과.
값은 2026-12-18 실제 사이트맵·페이지에서 옮겼다.
"""
import gzip
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(ROOT))

from scraper import jobplanet as jp

INDEX_XML = "".join(f"<sitemap><loc>https://www.jobplanet.co.kr/sitemaps/comp-sitemap-{i}.xml</loc></sitemap>"
                    for i in range(4)) + "<sitemap><loc>https://www.jobplanet.co.kr/sitemaps/main-sitemap.xml</loc></sitemap>"
SITEMAPS = {
    0: [["30139", "삼성전자", 1], ["87444", "쿠팡", 1], ["40790", "단암시스템즈", 1], ["1306", "현대오토에버", 1],
        ["70072", "신세계아이앤씨", 1], ["9949", "지에스25-", 1]],
    1: [["318495", "조종환세무회계사무소", 1], ["999", "삼성전자", 1]],
    2: [["198436", "한길플랜트엔지니어링", 1], ["224563", "영동아이앤디", 1], ["1001", "테미스알앤디-", 1]],
    3: [["429539", "에스와이스틸텍-서울지점", 1], ["490662", "린솔", 0]],
}
OG = {
    "30139": "삼성전자(주) 2026년 기업정보 | 기업리뷰 11,534건, 3.8 리뷰평점",
    "198436": "한길플랜트엔지니어링(주) 2026년 기업정보 | 기업리뷰 1건, 2.0 리뷰평점",
    "224563": "영동아이앤디(주) 2026년 기업정보 | 기업리뷰 0건",
    "1001": "잡플래닛 | 점검 중",
    "1306": "현대오토에버 기업리뷰 1,070건 · 평점 3.5 | 잡플래닛",
    "70072": "신세계아이앤씨(주) 2026년 기업정보 | 기업리뷰 412건, 3.1 리뷰평점",
}


class FakeDriver:
    def __init__(self, fail=()):
        self.current_url, self.requested, self.fail = "data:,", [], set(fail)

    def get(self, url):
        self.current_url = url

    def set_script_timeout(self, sec):
        pass

    def execute_async_script(self, js, urls, gap, kind, per_ms):
        out = []
        for u in urls:
            self.requested.append(u)
            if u in self.fail:
                out.append({"status": 503})
            elif u.endswith("/sitemap.xml"):
                out.append({"status": 200, "value": INDEX_XML})
            elif "comp-sitemap-" in u:
                out.append({"status": 200, "value": SITEMAPS[int(u.rsplit("-", 1)[1].split(".")[0])]})
            elif "/reviews" in u:
                out.append({"status": 200, "value": OG.get(u.rsplit("/", 2)[1], "")})
        return out


class KeyTest(unittest.TestCase):
    def test_company_key(self):
        same = [("(주)텔레칩스", "텔레칩스"), ("㈜신세계아이앤씨", "신세계아이앤씨"), ("주식회사 엠디에스테크", "엠디에스테크"),
                ("테미스알앤디-", "테미스알앤디"), ("에스와이스틸텍 서울지점", "에스와이스틸텍-서울지점"),
                ("SK쉴더스", "sk쉴더스"), ("주)나눔테크", "나눔테크"), ("MIK21(주)", "mik21"),
                ("퀘스트글로벌코리아 유한회사", "퀘스트글로벌코리아")]
        for a, b in same:
            self.assertEqual(jp.company_key(a), jp.company_key(b), (a, b))
        self.assertNotEqual(jp.company_key("삼성전자"), jp.company_key("삼성전기"))
        self.assertEqual(jp.company_key("(주)"), "")
        self.assertEqual(jp.spelled_key("신세계I&C"), jp.company_key("신세계아이앤씨"))
        self.assertEqual(jp.spelled_key("GS25"), jp.company_key("지에스25-"))
        self.assertEqual(jp.spelled_key("SK쉴더스(주)"), "에스케이쉴더스")
        self.assertEqual(jp.spelled_key("삼성전자"), "")

    def test_og_title(self):
        self.assertEqual(jp.parse_og_title(OG["30139"]), {"name": "삼성전자(주)", "count": 11534, "rating": 3.8})
        self.assertEqual(jp.parse_og_title(OG["224563"]), {"name": "영동아이앤디(주)", "count": 0, "rating": None})
        self.assertEqual(jp.parse_og_title("A&amp;B(주) 2026년 기업정보 | 기업리뷰 3건, 4.1 리뷰평점")["name"], "A&B(주)")
        self.assertIsNone(jp.parse_og_title(OG["1001"]))
        self.assertEqual(jp.parse_og_title(OG["1306"]), {"name": "현대오토에버", "count": 1070, "rating": 3.5})


class IndexTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "jobplanet_index.json.gz"

    def tearDown(self):
        self.tmp.cleanup()

    def test_stops_when_all_found_and_resumes_later(self):
        d = FakeDriver()
        idx = jp.CompanyIndex.load(self.path)
        ids = jp.find_ids(d, ["삼성전자(주)", "(주)쿠팡"], log=lambda m: None, index=idx)
        self.assertEqual(ids, {"삼성전자(주)": ["30139", 1], "(주)쿠팡": ["87444", 1]})
        self.assertEqual(sum("comp-sitemap" in u for u in d.requested), 3)
        again = jp.CompanyIndex.load(self.path)
        self.assertEqual((again.done, len(again.files)), (3, 4))
        d2 = FakeDriver()
        ids = jp.find_ids(d2, ["삼성전자", "에스와이스틸텍 서울지점"], log=lambda m: None, index=again)
        self.assertEqual(ids["에스와이스틸텍 서울지점"], ["429539", 1])
        self.assertEqual([u for u in d2.requested if "comp-sitemap" in u], [again.files[3]])
        self.assertEqual(ids["삼성전자"], ["30139", 1])

    def test_unknown_name_after_complete_needs_no_requests(self):
        idx = jp.CompanyIndex.load(self.path)
        jp.find_ids(FakeDriver(), ["없는회사"], log=lambda m: None, index=idx)
        self.assertTrue(idx.complete)
        d = FakeDriver()
        self.assertEqual(jp.find_ids(d, ["없는회사"], log=lambda m: None, index=jp.CompanyIndex.load(self.path)),
                         {"없는회사": None})
        self.assertEqual(d.requested, [])

    def test_expires_after_30_days_and_survives_broken_file(self):
        idx = jp.CompanyIndex(self.path, today=datetime(2026, 11, 1))
        idx.files, idx.done, idx.ids = ["a"], 1, {"x": ["1", 1]}
        idx.save()
        self.assertEqual(jp.CompanyIndex.load(self.path, today=datetime(2026, 11, 30)).ids, {"x": ["1", 1]})
        old = json.loads(gzip.decompress(self.path.read_bytes()))
        del old["v"]
        self.path.write_bytes(gzip.compress(json.dumps(old).encode()))
        self.assertEqual(jp.CompanyIndex.load(self.path, today=datetime(2026, 11, 30)).ids, {})
        self.assertEqual(jp.CompanyIndex.load(self.path, today=datetime(2026, 12, 18)).ids, {})
        self.path.write_bytes(b"broken")
        self.assertEqual(jp.CompanyIndex.load(self.path).ids, {})

    def test_failed_sitemap_is_retried_next_time(self):
        files = [f"https://www.jobplanet.co.kr/sitemaps/comp-sitemap-{i}.xml" for i in range(4)]
        idx = jp.CompanyIndex.load(self.path)
        logs = []
        jp.find_ids(FakeDriver(fail={files[1]}), ["에스와이스틸텍"], log=logs.append, index=idx)
        self.assertEqual(idx.done, 0)
        self.assertTrue(any("이어서" in m for m in logs))
        self.assertEqual(json.loads(gzip.decompress(self.path.read_bytes()))["done"], 0)

    def test_unavailable_index_stops_and_allows_retry(self):
        idx = jp.CompanyIndex(self.path)
        driver = FakeDriver(fail=[jp.SITEMAP_URL])
        result = jp.read_ratings(driver, ["삼성전자"], index=idx, interval=0, log=lambda _: None)
        self.assertEqual(driver.requested, [jp.SITEMAP_URL])
        self.assertEqual(result["삼성전자"].rating_status, "failed")
        result = jp.read_ratings(FakeDriver(), ["삼성전자"], index=idx, interval=0, log=lambda _: None)
        self.assertEqual(result["삼성전자"].rating, 3.8)

    def test_truncated_index_is_rebuilt(self):
        self.path.write_bytes(gzip.compress(b"{}")[:-5])
        self.assertEqual(jp.CompanyIndex.load(self.path).ids, {})

    def test_stop_prevents_initial_request(self):
        driver = FakeDriver()
        result = jp.read_ratings(driver, ["삼성전자"], index=jp.CompanyIndex(self.path), stop=lambda: True)
        self.assertEqual((result, driver.requested), ({}, []))


class SharedIndexTest(unittest.TestCase):
    def test_loaded_once_and_reused(self):
        import config
        with tempfile.TemporaryDirectory() as tmp:
            old, config.DATA_DIR = config.DATA_DIR, Path(tmp)
            jp._shared.clear()
            try:
                first = jp.shared_index()
                first.ids["x"] = ["1", 1]
                self.assertIs(jp.shared_index(), first)
                first.built = "2000-01-01"
                self.assertIsNot(jp.shared_index(), first)
            finally:
                config.DATA_DIR = old
                jp._shared.clear()


class RatingTest(unittest.TestCase):
    def test_read_ratings(self):
        with tempfile.TemporaryDirectory() as tmp:
            idx = jp.CompanyIndex.load(Path(tmp) / "i.json.gz")
            seen = []
            d = FakeDriver()
            r = jp.read_ratings(d, ["삼성전자(주)", "한길플랜트엔지니어링(주)", "영동아이앤디", "테미스알앤디",
                                    "잡플래닛에없는회사", "삼성전자(주)", "현대오토에버", "신세계I&C", "(주)린솔"],
                                log=lambda m: None, on_result=lambda n, c: seen.append(n), interval=0, index=idx)
        self.assertEqual((r["삼성전자(주)"].rating, r["삼성전자(주)"].review_count, r["삼성전자(주)"].rating_status),
                         (3.8, 11534, "ok"))
        self.assertEqual(r["삼성전자(주)"].rating_url, "https://www.jobplanet.co.kr/companies/30139/reviews")
        self.assertEqual(r["한길플랜트엔지니어링(주)"].rating, 2.0)
        self.assertEqual(r["영동아이앤디"].rating_status, "no_review")
        self.assertEqual(r["테미스알앤디"].rating_status, "failed")
        self.assertEqual((r["잡플래닛에없는회사"].rating_status, r["잡플래닛에없는회사"].rating_url), ("no_match", None))
        self.assertEqual((r["현대오토에버"].rating, r["현대오토에버"].review_count), (3.5, 1070))
        self.assertEqual((r["신세계I&C"].rating, r["신세계I&C"].rating_url),
                         (3.1, "https://www.jobplanet.co.kr/companies/70072/reviews"))
        self.assertEqual((r["(주)린솔"].rating_status, r["(주)린솔"].review_count), ("no_review", 0))
        self.assertFalse(any("/490662/" in u for u in d.requested))
        self.assertEqual(len(seen), 8)

    def test_search_page_for_people(self):
        self.assertEqual(jp.search_page("텔레칩스"), "https://www.jobplanet.co.kr/search?query=%ED%85%94%EB%A0%88%EC%B9%A9%EC%8A%A4")


class PipelineRatingTest(unittest.TestCase):
    def test_collect_attaches_ratings_once_per_company(self):
        from datetime import date
        import config
        import pipeline
        from models import Company, Job
        from scraper import jobkorea
        old = (jobkorea.search, jobkorea.fill_details, jp.read_ratings, pipeline._Browser._make, config.REQUEST_INTERVAL_SEC)
        calls = []
        try:
            pipeline._Browser._make = staticmethod(FakeDriver)
            config.REQUEST_INTERVAL_SEC = 0
            jobkorea.search = lambda d, kw, *a, start=1, **k: ([Job("jobkorea", str(i), "u", f"공고{i}", "(주)텔레칩스" if i < 3 else "쿠팡",
                                                                    deadline=date(2026, 12, 30)) for i in range(5)], "last")
            jobkorea.fill_details = lambda d, jobs, **k: len(jobs)

            def fake(d, names, **k):
                calls.append(list(names))
                return {"(주)텔레칩스": Company("(주)텔레칩스", rating=3.5, review_count=99, rating_status="ok")}
            jp.read_ratings = fake
            s = pipeline.CollectSettings(keywords=["a"], sources=["jobkorea"], target_count=20, with_rating=True)
            logs = []
            r = pipeline.collect(s, today=date(2026, 12, 18), log=logs.append)
        finally:
            (jobkorea.search, jobkorea.fill_details, jp.read_ratings, make, config.REQUEST_INTERVAL_SEC) = old
            pipeline._Browser._make = staticmethod(make)
        self.assertEqual(calls, [["(주)텔레칩스", "쿠팡"]])
        by = {j.company: j.rating.rating_status for j in r.jobs}
        self.assertEqual(by, {"(주)텔레칩스": "ok", "쿠팡": "failed"})
        self.assertIn("rating", r.seconds)
        self.assertTrue(any("잡플래닛 평점:" in m for m in logs))


class StorageMigrationTest(unittest.TestCase):
    def test_old_blind_ratings_cleared(self):
        from storage import Storage
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "jobs.db"
            st = Storage(path)
            st.conn.execute("INSERT INTO companies(name, blind_url, rating, review_count, rating_status) VALUES "
                            "('A', 'https://www.teamblind.com/kr/company/A', 3.2, 10, 'ok'), "
                            "('B', 'https://www.jobplanet.co.kr/companies/1/reviews', 4.0, 5, 'ok')")
            st.conn.commit()
            st.close()
            st = Storage(path)
            self.assertIsNone(st.company_rating("A"))
            self.assertEqual(st.company_rating("B").rating, 4.0)
            self.assertEqual(st.company_rating("B").rating_url, "https://www.jobplanet.co.kr/companies/1/reviews")
            st.close()


if __name__ == "__main__":
    unittest.main()
