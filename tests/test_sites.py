"""인크루트·캐치 파서, 검색어 → 사이트 2단계 배분, 수집 중 합치기·요청 간격, 페이지 없이 받기.
카드·API 값은 2026-12-18 실제 응답에서 옮겼다.
"""
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import config
import pipeline
from filters import is_domestic, matches_region, normalize_location
from models import Job
from scraper import catch, incruit, jobkorea, saramin

TODAY = date(2026, 12, 18)

INCRUIT_CARDS = [
    {"id": "2611200001938", "title": "[판교 사옥] Embedded S/W Engineer", "company": "(주)텔레칩스",
     "cond": ["서울 송파구", "경력 3~15년", "학력무관", "정규직"], "sector": "시스템엔지니어, IT기술지원, 응용개발자",
     "date": "상시(28일전 등록)"},
    {"id": "2612020004607", "title": "유명 반도체 팹리스 Embedded S/W Engineer (S)", "company": "라인서치",
     "cond": ["경기 성남시 분당구", "경력 3~15년", "대졸↑", "정규직"], "sector": "전자·반도체, 소프트웨어·하드웨어",
     "date": "~01.01 (금)(16일전 등록)"},
    {"id": "2608240001132", "title": "[신세계아이앤씨] 임베디드엔지니어링 직무 인재모집(채용 시 마감)",
     "company": "(주)신세계아이앤씨", "cond": ["서울 중구", "경력 3~8년", "학력무관", "정규직"],
     "sector": "시스템엔지니어, 전자·반도체", "date": "채용시(2026.08.24 등록)"},
    {"id": "2612020001919", "title": "펌웨어 개발자 모집", "company": "(주)신성테크",
     "cond": ["전남광주 광산구", "경력 3년↑", "학력무관", "정규직"], "sector": "전자·반도체, 시스템엔지니어",
     "date": "23시 마감(16일전 등록)"},
    {"id": "2611090004089", "title": "[응용연구LAB] AI활용 임베디드 개발 (신입/경력)", "company": "(주)제이티",
     "cond": ["충남 외", "신입/경력(3년↑)", "초대졸", "정규직"], "sector": "시스템엔지니어, AI·빅데이터",
     "date": "~12.31 (목)(9일전 수정)"},
]
INCRUIT_LD = ['{ "@context" : "https://schema.org/","@type" : "JobPosting","title" : "[판교 사옥] Embedded S/W Engineer",'
              '"description" : "(주)텔레칩스<br><br>경력: 경력&nbsp;3~15년<br>학력: 학력무관<br>고용형태: 정규직<br>'
              '접수기간: 2026.11.20 ~ 2027.01.18<br><br>이 공고의\n다양한 정보가 궁금하세요?",'
              '"hiringOrganization" : {"@type" : "Organization","name" : "텔레칩스"},'
              '"jobLocation" : {"@type" : "Place","address" : {"@type" : "PostalAddress",'
              '"streetAddress": "서울 송파구 올림픽로35다길 42 (신천동)","addressRegion": "서울"}}}']

CATCH_ITEMS = [
    {"RecruitID": 587662, "RecruitTitle": "안광학 의료기기 전자회로 및 하드웨어 개발 담당 채용", "CompName": "휴비츠",
     "ApplyEndDatetime": "2027-01-31T14:59:59.000Z", "ApplyEndCode": "", "ApplyEndTimeHide": False,
     "CareerGubunCode": "경력무관", "ExperienceText": "경력무관", "ExperienceRange": None, "WorkArea": "경기",
     "AssignedTaskNameListString": "전자회로 및 하드웨어 개발 담당"},
    {"RecruitID": 587635, "RecruitTitle": "2026년 AP시스템 스마트_PLC제어팀 경력 채용", "CompName": "에이피시스템",
     "ApplyEndDatetime": "2026-12-31T14:00:00.000Z", "ApplyEndCode": "", "ApplyEndTimeHide": False,
     "CareerGubunCode": "경력", "ExperienceRange": "8년↑", "WorkArea": "경기", "AssignedTaskNameListString": "PLC제어"},
    {"RecruitID": 587835, "RecruitTitle": "클라우드 플랫폼 운영 경력직원 채용", "CompName": "현대HDS",
     "ApplyEndDatetime": "2027-01-03T03:00:00.000Z", "ApplyEndCode": "", "ApplyEndTimeHide": True,
     "CareerGubunCode": "경력", "ExperienceRange": "4년↑", "WorkArea": "서울"},
    {"RecruitID": 587837, "RecruitTitle": "에이앤에이사업부 신입/경력 채용", "CompName": "대성산업",
     "ApplyEndDatetime": "2026-12-21T14:59:59.000Z", "ApplyEndCode": "채용시 마감", "ApplyEndTimeHide": False,
     "CareerGubunCode": "신입/경력", "WorkArea": "서울/부산"},
    {"RecruitID": 500001, "RecruitTitle": "상시 채용", "CompName": "어느회사", "ApplyEndDatetime": "2027-12-31T14:59:59.000Z",
     "ApplyEndCode": "상시채용", "CareerGubunCode": "신입", "WorkArea": "대전/울산/부산/경남/전남광주"},
]
CATCH_WORK = [{"WorkAddress": "경기 안양시 동안구 부림로170번길 38", "WorkSido": "경기", "WorkPostCode": None,
               "WorkSigungu": "안양시 동안구", "WorkAddressDetail": None}]


class IncruitTest(unittest.TestCase):
    def setUp(self):
        self.jobs = [incruit.parse_card(c, "임베디드", "", TODAY) for c in INCRUIT_CARDS]

    def test_cards(self):
        a, b, c, d, e = self.jobs
        self.assertEqual((a.source, a.job_id, a.company, a.location, a.career, a.education),
                         ("incruit", "2611200001938", "(주)텔레칩스", "서울 송파구", "경력 3~15년", "학력무관"))
        self.assertEqual(a.url, "https://job.incruit.com/jobdb_info/jobpost.asp?job=2611200001938")
        self.assertEqual((a.deadline, a.deadline_kind), (None, "rolling"))
        self.assertEqual(b.deadline, date(2027, 1, 1))
        self.assertEqual(b.deadline_raw, "~01.01 (금)")
        self.assertEqual((c.deadline, c.deadline_kind), (None, "rolling"))
        self.assertEqual((d.deadline, d.deadline_time, d.location), (TODAY, "23:00", "광주 광산구"))
        self.assertEqual((e.location, e.deadline), ("충남", date(2026, 12, 31)))
        self.assertIsNone(incruit.parse_card({"id": "", "title": "x"}, "k", "", TODAY))

    def test_search_url_pages(self):
        self.assertTrue(incruit.search_url("임베디드", 1).endswith("startno=0"))
        self.assertTrue(incruit.search_url("임베디드", 3).endswith("startno=60"))
        self.assertIn("kw=%EC%9E%84", incruit.search_url("임베디드", 1))

    def test_detail(self):
        info = incruit.parse_detail(INCRUIT_LD)
        self.assertEqual(info, {"address": "서울 송파구 올림픽로35다길 42 (신천동)", "deadline": date(2027, 1, 18),
                                "company": "텔레칩스"})
        a, b = self.jobs[0], self.jobs[1]
        self.assertTrue(incruit.apply_detail(a, info))
        self.assertEqual((a.address, a.deadline), ("서울 송파구 올림픽로35다길 42 (신천동)", None))
        incruit.apply_detail(b, {"deadline": date(2027, 1, 2), "time": "18:00"})
        self.assertEqual((b.deadline, b.deadline_time), (date(2027, 1, 2), "18:00"))
        self.assertEqual(incruit.parse_detail(["{broken", "[]"]), {})
        self.assertFalse(incruit.apply_detail(a, {}))


class CatchTest(unittest.TestCase):
    def setUp(self):
        self.jobs = [catch.parse_item(i, "임베디드", "", TODAY) for i in CATCH_ITEMS]

    def test_items(self):
        a, b, c, d, e = self.jobs
        self.assertEqual((a.source, a.job_id, a.company, a.location, a.career),
                         ("catch", "587662", "휴비츠", "경기", "경력무관"))
        self.assertEqual(a.url, "https://www.catch.co.kr/NCS/RecruitInfoDetails/587662")
        self.assertEqual((a.deadline, a.deadline_time), (date(2027, 1, 31), "23:59"))
        self.assertEqual((b.deadline, b.deadline_time, b.career), (date(2026, 12, 31), "23:00", "경력 8년↑"))
        self.assertEqual((c.deadline, c.deadline_time), (date(2027, 1, 3), ""))
        self.assertEqual((d.location, d.deadline, d.deadline_raw), ("서울/부산", date(2026, 12, 21), "~12/21 (채용시 마감)"))
        self.assertEqual((e.deadline, e.deadline_kind, e.location), (None, "rolling", "대전/울산/부산/경남/광주"))
        self.assertIsNone(catch.parse_item({"RecruitID": None}, "k", "", TODAY))

    def test_work_area(self):
        a, d = self.jobs[0], self.jobs[3]
        self.assertTrue(catch.apply_work_area(a, CATCH_WORK))
        self.assertEqual((a.address, a.location), ("경기 안양시 동안구 부림로170번길 38", "경기 안양시 동안구"))
        catch.apply_work_area(d, CATCH_WORK)
        self.assertEqual(d.location, "서울/부산")
        e = self.jobs[2]
        catch.apply_work_area(e, [{"WorkAddress": "서울 강남구", "WorkSido": "서울", "WorkSigungu": "강남구 "}])
        self.assertEqual((e.address, e.location), ("", "서울 강남구"))
        self.assertFalse(catch.apply_work_area(a, []))
        self.assertFalse(catch.apply_work_area(a, {"error": 1}))

    def test_list_paging(self):
        self.assertIn("curpage=2&pageSize=50", catch.list_url("임베디드", 2))


class LocationTest(unittest.TestCase):
    def job(self, loc, source="saramin", address=""):
        return Job(source, "1", "u", "t", "c", location=loc, address=address)

    def test_normalize(self):
        self.assertEqual(normalize_location("전남광주 북구"), "광주 북구")
        self.assertEqual(normalize_location("경기 용인시 기흥구 외"), "경기 용인시 기흥구")
        self.assertEqual(normalize_location("서울/경기/울산/전국"), "서울/경기/울산/전국")

    def test_multi_area(self):
        self.assertTrue(matches_region(self.job("경기/부산"), ["부산"]))
        self.assertFalse(matches_region(self.job("서울/경기"), ["부산"]))
        self.assertTrue(is_domestic(self.job("서울/부산")))

    def test_catch_province_only_waits_for_detail(self):
        self.assertFalse(matches_region(self.job("서울"), ["서울 강남구"]))
        self.assertTrue(matches_region(self.job("서울", "catch"), ["서울 강남구"]))
        self.assertFalse(matches_region(self.job("서울 서초구", "catch", "서울 서초구 …"), ["서울 강남구"]))
        self.assertFalse(matches_region(self.job("부산", "catch"), ["서울 강남구"]))


class QuotaTest(unittest.TestCase):
    G = [(s, k) for k in ("A", "B") for s in ("jk", "sr", "in", "ca")]

    def test_nested_even(self):
        q = pipeline.nested_quotas(20, self.G, {}, set())
        self.assertEqual(sum(q.values()), 20)
        self.assertEqual(sum(v for g, v in q.items() if g[1] == "A"), 10)
        self.assertEqual(q[("jk", "A")], 3)

    def test_short_site_stays_in_keyword(self):
        q = pipeline.nested_quotas(20, self.G, {("ca", "A"): 1}, {("ca", "A")})
        self.assertEqual(sum(v for g, v in q.items() if g[1] == "A"), 10)
        self.assertEqual(sum(v for g, v in q.items() if g[1] == "B"), 10)
        self.assertEqual(q[("ca", "A")], 1)

    def test_whole_keyword_short_goes_to_other_keyword(self):
        counts = {("jk", "A"): 1, ("sr", "A"): 1, ("in", "A"): 0, ("ca", "A"): 0}
        q = pipeline.nested_quotas(20, self.G, counts, {g for g in self.G if g[1] == "A"})
        self.assertEqual(sum(v for g, v in q.items() if g[1] == "A"), 2)
        self.assertEqual(sum(v for g, v in q.items() if g[1] == "B"), 18)

    def test_final(self):
        counts = {g: (1 if g[0] == "ca" else 9) for g in self.G}
        q = pipeline.nested_quotas(20, self.G, counts, set(), final=True)
        self.assertEqual(sum(q.values()), 20)
        self.assertTrue(all(q[g] <= counts[g] for g in self.G))


class PacerTest(unittest.TestCase):
    def test_waits_only_for_same_site(self):
        now = [0.0]
        slept = []
        p = pipeline._Pacer(1.5, clock=lambda: now[0], sleep=lambda s: slept.append(round(s, 2)) or now.__setitem__(0, now[0] + s))
        for site, step in (("a", 0.4), ("b", 0.4), ("c", 0.4), ("d", 0.4), ("a", 0.0), ("a", 0.0)):
            p.wait(site)
            now[0] += step
        self.assertEqual(slept, [1.5])


class FakeFetchDriver:
    def __init__(self, responses):
        self.responses, self.calls, self.current_url = responses, [], "data:,"

    def get(self, url):
        self.current_url = url

    def set_script_timeout(self, sec):
        self.timeout = sec

    def execute_async_script(self, js, urls, gap, kind, per_ms):
        self.calls.append((urls, kind))
        return [self.responses(u) for u in urls]

    def quit(self):
        pass


class FetchScraperTest(unittest.TestCase):
    def test_malformed_card_does_not_drop_good_cards(self):
        page = {"recruitData": [CATCH_ITEMS[0], {"RecruitID": 42, "RecruitTitle": []},
                                {"RecruitID": 43, "RecruitTitle": 123}]}
        d = FakeFetchDriver(lambda _: {"status": 200, "value": page})
        jobs, status = catch.search(d, "개발", "", TODAY, log=lambda _: None)
        self.assertEqual((len(jobs), status), (2, "last"))

    def test_stop_between_detail_batches(self):
        jobs = [catch.parse_item(CATCH_ITEMS[0], "개발", "", TODAY) for _ in range(12)]
        d = FakeFetchDriver(lambda _: {"status": 200, "value": CATCH_WORK})
        count = catch.fill_details(d, jobs, interval=0, stop=lambda: bool(d.calls))
        self.assertEqual((count, len(d.calls)), (10, 1))

    def test_incruit_search_and_details(self):
        d = FakeFetchDriver(lambda u: {"status": 200, "value": INCRUIT_CARDS} if "search.asp" in u
                            else {"status": 200, "value": INCRUIT_LD})
        jobs, status = incruit.search(d, "임베디드", "", TODAY, start=1)
        self.assertEqual((len(jobs), status), (5, "last"))
        self.assertEqual(d.current_url, "https://search.incruit.com/robots.txt")
        n = incruit.fill_details(d, jobs[:2], interval=0)
        self.assertEqual(n, 2)
        self.assertEqual(d.current_url, "https://job.incruit.com/robots.txt")
        self.assertEqual(len(d.calls), 2)

    def test_catch_search_paging_and_errors(self):
        page = {"recruitData": CATCH_ITEMS, "intTotalRecordCount": 120}
        d = FakeFetchDriver(lambda u: {"status": 200, "value": page})
        jobs, status = catch.search(d, "개발", "", TODAY, start=1)
        self.assertEqual((len(jobs), status), (5, "last"))
        page["recruitData"] = CATCH_ITEMS * 10
        _, status = catch.search(d, "개발", "", TODAY, start=2)
        self.assertEqual(status, "ok")
        _, status = catch.search(d, "개발", "", TODAY, start=3)
        self.assertEqual(status, "last")
        bad = FakeFetchDriver(lambda u: {"status": 500})
        logs = []
        self.assertEqual(catch.search(bad, "개발", "", TODAY, log=logs.append), ([], "error"))
        self.assertTrue(any("HTTP 500" in m for m in logs))
        slow = FakeFetchDriver(lambda u: {"status": 0, "error": "AbortError: aborted"})
        self.assertEqual(catch.search(slow, "개발", "", TODAY, log=logs.append)[1], "timeout")

    def test_saramin_search_and_details_without_drawing(self):
        import test_saramin as S
        d = FakeFetchDriver(lambda u: {"status": 200, "value": S.CARDS} if "search/recruit" in u
                            else {"status": 200, "value": S.DETAIL})
        jobs, status = saramin.search(d, "임베디드", "", date(2026, 11, 22), start=2)
        self.assertEqual((len(jobs), status), (2, "last"))
        self.assertIn("recruitPage=2", d.calls[0][0][0])
        self.assertEqual(d.calls[0][1], "saramin_cards")
        self.assertEqual(saramin.fill_details(d, jobs[:1], interval=0), 1)
        self.assertEqual(d.calls[1], (["https://www.saramin.co.kr/zf_user/jobs/view?rec_idx=55583608"], "saramin_detail"))
        self.assertEqual((jobs[0].address, jobs[0].deadline_time), ("경기 성남시 분당구 대왕판교로644번길 49, 9층", "23:59"))
        self.assertEqual(jobs[0].url, "https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=55583608")

    def test_jobkorea_details_without_drawing(self):
        import test_core as C
        job = jobkorea.parse_card(C.CARDS[0], "임베디드", "", date(2026, 11, 22))
        d = FakeFetchDriver(lambda u: {"status": 200, "value": [C.JOBPOSTING_LD]})
        self.assertEqual(jobkorea.fill_details(d, [job], interval=0), 1)
        self.assertEqual(d.calls[0], ([job.url], "ld"))
        self.assertEqual(d.current_url, "https://www.jobkorea.co.kr/robots.txt")
        self.assertTrue(job.address.startswith("서울특별시 강남구 테헤란로 231"))

    def test_detail_failures_do_not_stop_batch(self):
        jobs = [catch.parse_item(i, "k", "", TODAY) for i in CATCH_ITEMS[:3]]
        answers = iter([{"status": 200, "value": CATCH_WORK}, {"status": 404}, {"status": 200, "value": "이상한 값"}])
        d = FakeFetchDriver(lambda u: next(answers))
        self.assertEqual(catch.fill_details(d, jobs, interval=0), 1)


class CollectFourSitesTest(unittest.TestCase):
    def setUp(self):
        self.saved = {m: (m.search, m.fill_details) for m in (jobkorea, saramin, incruit, catch)}
        self.old = (pipeline._Browser._make, config.REQUEST_INTERVAL_SEC)
        pipeline._Browser._make = staticmethod(lambda: FakeFetchDriver(lambda u: {}))
        config.REQUEST_INTERVAL_SEC = 0
        self.details = {}

    def tearDown(self):
        for m, (s, f) in self.saved.items():
            m.search, m.fill_details = s, f
        pipeline._Browser._make, config.REQUEST_INTERVAL_SEC = staticmethod(self.old[0]), self.old[1]

    def site(self, mod, source, n_per_page, last_page, same_as=None):
        def search(d, kw, field, today, start=1, **k):
            jobs = [Job(source, f"{kw}{start}-{i}", f"u{source}{kw}{start}{i}", f"{kw} 공고{start}-{i}",
                        f"{(same_as or source)}회사{kw}{start}{i}", location="서울 강남구",
                        deadline=TODAY + timedelta(days=3 + i), keywords=[kw]) for i in range(n_per_page)]
            return jobs, ("last" if start >= last_page else "ok")
        mod.search = search
        mod.fill_details = lambda d, jobs, **k: self.details.setdefault(source, []).append(len(jobs)) or len(jobs)

    def test_catch_short_share_goes_to_same_keyword(self):
        self.site(jobkorea, "jobkorea", 20, 5)
        self.site(saramin, "saramin", 40, 5)
        self.site(incruit, "incruit", 30, 5)
        self.site(catch, "catch", 2, 1)
        s = pipeline.CollectSettings(keywords=["임베디드", "펌웨어"], target_count=40)
        logs = []
        r = pipeline.collect(s, today=TODAY, log=logs.append)
        self.assertEqual(len(r.jobs), 40)
        by_kw = {kw: sum(1 for j in r.jobs if j.keywords[0] == kw) for kw in ("임베디드", "펌웨어")}
        self.assertEqual(by_kw, {"임베디드": 20, "펌웨어": 20})
        by_site = {src: sum(1 for j in r.jobs if j.source == src) for src in ("jobkorea", "saramin", "incruit", "catch")}
        self.assertEqual(by_site["catch"], 4)
        self.assertEqual(by_site["jobkorea"] + by_site["saramin"] + by_site["incruit"], 36)
        self.assertEqual(self.details["incruit"], [by_site["incruit"]])
        self.assertEqual(self.details["catch"], [4])
        self.assertTrue(any("사이트별:" in m for m in logs))

    def test_same_posting_on_two_sites_counted_once(self):
        self.site(jobkorea, "jobkorea", 20, 1)
        self.site(saramin, "saramin", 20, 1, same_as="jobkorea")
        s = pipeline.CollectSettings(keywords=["임베디드"], sources=["jobkorea", "saramin"], target_count=40)
        logs = []
        r = pipeline.collect(s, today=TODAY, log=logs.append)
        self.assertEqual(len(r.jobs), 20)
        self.assertTrue(all(j.also_on.get("saramin") for j in r.jobs))
        self.assertNotIn("saramin", self.details)
        self.assertTrue(any("하나로 합쳤습니다" in m for m in logs))


class SettingsMigrationTest(unittest.TestCase):
    def test_new_sites_turned_on_once(self):
        import tempfile
        from controller import Controller
        from storage import Storage
        with tempfile.TemporaryDirectory() as tmp:
            st = Storage(Path(tmp) / "jobs.db")
            st.set_setting("sources", ["saramin"])
            c = Controller(storage=st, client=object())
            self.assertEqual(c.settings.sources, ["saramin", "incruit", "catch"])
            st.set_setting("sources", ["saramin"])
            self.assertEqual(Controller(storage=st, client=object()).settings.sources, ["saramin"])
            st.conn.close()


if __name__ == "__main__":
    unittest.main()
