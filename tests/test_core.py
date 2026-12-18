"""기본 기능: 마감일·D-day, 필터, 잡코리아 파서, 통근 계산, 저장, Excel, 잡플래닛 제목 해석."""
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(ROOT))

from commute import Locator, clean_address, clean_company, commute_text, district_of, fill_straight, fill_drive, haversine_km
from export import export_xlsx
from filters import (apply_filters, dedupe, is_domestic, matches_career, parse_deadline,
                     sort_jobs, window_end, within_window)
from kakao_api import ApiError, UsageCounter, parse_drive
from models import Commute, Company, Geo, Job
from scraper.jobplanet import company_key, parse_og_title
from scraper.jobkorea import apply_detail, parse_card, parse_jobposting
from storage import Storage

TODAY = date(2026, 11, 22)

CARDS = [
    {"href": "https://www.jobkorea.co.kr/Recruit/GI_Read/50089017?Oem_Code=C1&listno=1",
     "title": "임베디드엔지니어링 직무 인재모집", "company": "신세계I&C",
     "lines": ["스크랩", "임베디드엔지니어링 직무 인재모집", "신세계I&C신세계그룹", "서울 강남구 외 1",
               "솔루션·SI·CRM·ERP, 시스템엔지니어", "홈페이지 지원", "경력", "10/01(목) 등록", "•", "12/31(목) 마감"]},
    {"href": "https://www.jobkorea.co.kr/Recruit/GI_Read/50111111?x=1",
     "title": "[(주)스트라티오코리아] 임베디드 소프트웨어 개발자", "company": "스트라티오코리아",
     "lines": ["스크랩", "[(주)스트라티오코리아] 임베디드 소프트웨어 개발자", "스트라티오코리아", "경기 성남시",
               "전기·전자·제어, 전기·전자엔지니어", "즉시 지원", "경력무관", "11/19(목) 등록", "•", "상시채용"]},
    {"href": "https://www.jobkorea.co.kr/Recruit/GI_Read/50122222",
     "title": "Embedded System Engineer (임베디드 시스템 엔지니어)", "company": "㈜앤서레이",
     "lines": ["신입 지원 가능", "스크랩", "Embedded System Engineer (임베디드 시스템 엔지니어)", "㈜앤서레이",
               "경기 안양시", "전기·전자·제어, 전기·전자엔지니어, R&D·연구원", "연봉 3,000만원~", "즉시 지원",
               "신입·경력", "11/13(금) 등록", "•", "01/12(화) 마감"]},
]

JOBPOSTING_LD = json.dumps({
    "@context": "https://schema.org", "@type": "JobPosting", "title": "임베디드엔지니어링 직무 인재모집",
    "datePosted": "2026-10-01", "validThrough": "2026-12-31T10:50", "experienceRequirements": "경력",
    "educationRequirements": "학력무관", "hiringOrganization": {"@type": "Organization", "name": "신세계I&C"},
    "jobLocation": {"@type": "Place", "address": {"@type": "PostalAddress",
                                                  "streetAddress": "서울특별시 강남구 테헤란로 231  (역삼동) "}},
    "identifier": {"@type": "PropertyValue", "name": "JobKorea", "value": "50089017"}}, ensure_ascii=False)


def job(i, **kw):
    base = dict(source="jobkorea", job_id=str(i), url=f"https://x/{i}", title=f"임베디드 {i}", company=f"회사{i}")
    base.update(kw)
    return Job(**base)


class DeadlineTest(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_deadline("12/31(목) 마감", TODAY), date(2026, 12, 31))
        self.assertEqual(parse_deadline("~12.06 (일)", TODAY), date(2026, 12, 6))
        self.assertEqual(parse_deadline("2026.12.31(목) 10시 50분", TODAY), date(2026, 12, 31))
        self.assertEqual(parse_deadline("오늘마감", TODAY), TODAY)
        self.assertEqual(parse_deadline("내일마감", TODAY), date(2026, 11, 23))

    def test_year_rollover(self):
        self.assertEqual(parse_deadline("01/12(화) 마감", TODAY), date(2027, 1, 12))
        self.assertEqual(parse_deadline("01/12(화) 마감", date(2026, 12, 30)), date(2027, 1, 12))

    def test_unknown_is_none(self):
        for raw in ("상시채용", "채용시 마감", "", "마감일 미정", "02/30(월) 마감"):
            self.assertIsNone(parse_deadline(raw, TODAY), raw)

    def test_six_month_window_month_end(self):
        self.assertEqual(window_end(date(2026, 8, 31)), date(2027, 2, 28))
        self.assertEqual(window_end(TODAY), date(2027, 5, 22))

    def test_within_window(self):
        self.assertTrue(within_window(job(1, deadline=date(2027, 5, 22)), TODAY))
        self.assertFalse(within_window(job(2, deadline=date(2027, 5, 23)), TODAY))
        self.assertFalse(within_window(job(3, deadline=date(2026, 11, 21)), TODAY))
        self.assertTrue(within_window(job(4, deadline_raw="상시채용"), TODAY))


class DdayTest(unittest.TestCase):
    def test_labels(self):
        from datetime import datetime
        now = datetime(2026, 12, 2, 15, 20)
        cases = [
            (date(2026, 12, 5), "", "D-3"),
            (date(2026, 12, 2), "18:00", "D-day"),
            (date(2026, 12, 2), "10:00", "D+0"),
            (date(2026, 12, 2), "", "D-day"),
            (date(2026, 11, 22), "23:59", "D+10"),
        ]
        for d, t, want in cases:
            j = job(1, deadline=d, deadline_time=t)
            self.assertEqual(j.d_day_label(now), want, (d, t))
        self.assertEqual(job(2, deadline_raw="상시채용").d_day_label(now), "")
        self.assertFalse(job(3, deadline_raw="상시채용").is_expired(now))

    def test_expired_sorted_last_recent_first(self):
        from datetime import datetime
        now = datetime(2026, 12, 2, 15, 20)
        jobs = [job(1, deadline=date(2026, 11, 22)), job(2, deadline=date(2026, 12, 20)),
                job(3, deadline_raw="상시채용"), job(4, deadline=date(2026, 11, 30)), job(5, deadline=date(2026, 12, 3))]
        self.assertEqual([j.job_id for j in sort_jobs(jobs, "deadline", now=now)], ["5", "2", "3", "4", "1"])
        self.assertEqual([j.job_id for j in sort_jobs(jobs, "deadline")], ["1", "4", "5", "2", "3"])


class FilterTest(unittest.TestCase):
    def test_dedupe_merges_keywords(self):
        a, b = job(1, keywords=["임베디드"]), job(1, keywords=["펌웨어"])
        out = dedupe([a, b, job(2)])
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0].keywords, ["임베디드", "펌웨어"])

    def test_domestic(self):
        self.assertTrue(is_domestic(job(1, location="서울 강남구 외 1")))
        self.assertTrue(is_domestic(job(2, location="전국")))
        self.assertFalse(is_domestic(job(3, location="미국")))
        self.assertTrue(is_domestic(job(4, location="")))

    def test_career(self):
        self.assertTrue(matches_career(job(1, career="경력무관"), "신입"))
        self.assertTrue(matches_career(job(2, career="신입·경력"), "신입"))
        self.assertFalse(matches_career(job(3, career="경력2년↑"), "신입"))

    def test_apply_and_sort(self):
        jobs = [job(1, deadline=date(2026, 12, 31)), job(2, deadline=date(2026, 12, 1)),
                job(3, deadline_raw="상시채용"), job(4, deadline=date(2026, 11, 1)), job(5, location="일본")]
        self.assertEqual([j.job_id for j in apply_filters(jobs, TODAY)], ["2", "1", "3"])

    def test_sort_commute_unknown_last(self):
        a, b, c = job(1), job(2), job(3)
        a.commute, b.commute = Commute(straight_km=10, drive_min=50), Commute(straight_km=3, drive_min=20)
        self.assertEqual([j.job_id for j in sort_jobs([a, c, b], "commute")], ["2", "1", "3"])


class JobKoreaParseTest(unittest.TestCase):
    def test_cards(self):
        j1, j2, j3 = [parse_card(c, "임베디드", "임베디드", TODAY) for c in CARDS]
        self.assertEqual((j1.job_id, j1.company, j1.location, j1.career), ("50089017", "신세계I&C", "서울 강남구 외 1", "경력"))
        self.assertEqual(j1.deadline, date(2026, 12, 31))
        self.assertEqual(j1.url, "https://www.jobkorea.co.kr/Recruit/GI_Read/50089017")
        self.assertEqual((j2.location, j2.career, j2.deadline_kind), ("경기 성남시", "경력무관", "rolling"))
        self.assertEqual((j3.location, j3.career, j3.deadline), ("경기 안양시", "신입·경력", date(2027, 1, 12)))
        self.assertTrue(j3.category.startswith("전기·전자"))

    def test_badge_and_benefits(self):
        raw = {"href": "https://www.jobkorea.co.kr/Recruit/GI_Read/50161317?x=1", "title": "물류자동화 시스템 펌웨어 엔지니어",
               "company": "㈜알티올",
               "lines": ["합격축하금 100만원", "스크랩", "물류자동화 시스템 펌웨어 엔지니어", "㈜알티올", "인천 연수구",
                         "솔루션·SI·CRM·ERP, 하드웨어엔지니어", "즉시 지원", "경력3년↑", "•",
                         "경조사 지원, 명절선물/명절상여 지원, 유연근무, 생일 이벤트, 연차제도, 4대보험",
                         "10/13(화) 등록", "•", "11/30(월) 마감"]}
        j = parse_card(raw, "펌웨어", "임베디드", TODAY)
        self.assertEqual((j.location, j.career, j.deadline), ("인천 연수구", "경력3년↑", date(2026, 11, 30)))
        self.assertEqual(j.category, "솔루션·SI·CRM·ERP, 하드웨어엔지니어")

    def test_rolling_ignores_placeholder_valid_through(self):
        j = parse_card(CARDS[1], "임베디드", "임베디드", TODAY)
        apply_detail(j, {"address": "경기 성남시 분당구 판교로 1", "valid_through": "2027-10-27T15:00"})
        self.assertIsNone(j.deadline)
        self.assertEqual((j.deadline_kind, j.deadline_time, j.deadline_label()), ("rolling", "", "상시"))
        self.assertTrue(within_window(j, TODAY))

    def test_no_id(self):
        self.assertIsNone(parse_card({"href": "https://x", "title": "t", "lines": []}, "k", "f", TODAY))

    def test_jobposting(self):
        info = parse_jobposting(["not json", JOBPOSTING_LD])
        self.assertEqual(info["address"], "서울특별시 강남구 테헤란로 231 (역삼동)")
        j = parse_card(CARDS[0], "임베디드", "임베디드", TODAY)
        apply_detail(j, info)
        self.assertEqual((j.deadline, j.education, j.deadline_time), (date(2026, 12, 31), "학력무관", "10:50"))
        self.assertEqual(j.deadline_label(), "12/31 10:50")
        self.assertEqual(j.deadline_label(with_year=True), "2026-12-31 10:50")


class CommuteTest(unittest.TestCase):
    def test_haversine(self):
        seoul_stn, gangnam_stn = (37.5547, 126.9707), (37.4979, 127.0276)
        self.assertAlmostEqual(haversine_km(seoul_stn, gangnam_stn), 8.1, delta=0.2)
        self.assertEqual(haversine_km(seoul_stn, seoul_stn), 0)

    def test_clean_address(self):
        cases = {
            "경기 성남시 중원구 갈마치로 208 (상대원동) 702호": "경기 성남시 중원구 갈마치로 208",
            "경기 용인시 기흥구 탑실로35번길 63 (공세동) 인텍에프에이": "경기 용인시 기흥구 탑실로35번길 63",
            "경기 안양시 동안구 흥안대로 457-25 (평촌동) 1001호~1004호": "경기 안양시 동안구 흥안대로 457-25",
            "서울 종로구 대학로 57 (연건동, 홍익대학교대학로캠퍼스) 14층, 15층": "서울 종로구 대학로 57",
            "서울특별시 강남구 테헤란로 231 (역삼동)": "서울특별시 강남구 테헤란로 231",
            "경기 화성시 남양읍 남양리 123-4 2층": "경기 화성시 남양읍 남양리 123-4",
        }
        for raw, want in cases.items():
            self.assertEqual(clean_address(raw), want, raw)

    def test_text_helpers(self):
        self.assertEqual(district_of("서울 강남구 외 1"), "서울 강남구")
        self.assertEqual(clean_company("㈜앤서레이"), "앤서레이")
        self.assertEqual(commute_text(Commute(12.3, 48, "ok")), "12.3km · 48분")
        self.assertEqual(commute_text(Commute(12.3, None, "approx")), "12.3km · 대략")
        self.assertEqual(commute_text(Commute(None, None, "failed")), "조회 실패")

    def test_locator_fallback_order(self):
        class Fake:
            calls = []
            def geocode_address(self, q):
                self.calls.append(("addr", q))
                return (37.5, 127.0) if q == "서울 강남구" else None
            def search_place(self, q):
                self.calls.append(("place", q))
                return None
        fake = Fake()
        loc = Locator(fake)
        geo, status = loc.locate(job(1, company="㈜없는회사", location="서울 강남구 외 1", address="엉터리 주소"))
        self.assertEqual((geo.level, status), ("district", "approx"))
        self.assertEqual(fake.calls, [("addr", "엉터리 주소"), ("place", "서울 강남구 없는회사"), ("addr", "서울 강남구")])

    def test_api_error_not_zero(self):
        class Broken:
            def geocode_address(self, q): raise ApiError("failed", "x")
            def search_place(self, q): raise ApiError("failed", "x")
        j = job(1, address="서울 어딘가")
        fill_straight([j], Geo(37.5, 127.0, "address"), Locator(Broken()))
        self.assertEqual((j.commute.straight_km, j.commute.status), (None, "failed"))

    def test_drive(self):
        class Route:
            def drive_minutes(self, o, d): return 47, "ok"
        j = job(1)
        j.geo = Geo(37.49, 127.03, "district")
        fill_drive([j], Geo(37.6, 127.06, "address"), Route())
        self.assertEqual((j.commute.drive_min, j.commute.status), (47, "approx"))

    def test_parse_drive(self):
        ok = {"trans_id": "x", "routes": [{"result_code": 0, "result_msg": "길찾기 성공",
                                            "summary": {"distance": 23810, "duration": 2712}}]}
        self.assertEqual(parse_drive(ok), (45, "ok"))
        self.assertEqual(parse_drive({"routes": [{"result_code": 0, "summary": {"duration": 20}}]}), (1, "ok"))
        self.assertEqual(parse_drive({"routes": [{"result_code": 104, "result_msg": "출발지와 도착지가 5 m 이내"}]}),
                         (None, "no_route"))
        self.assertEqual(parse_drive({"routes": [{"result_code": 1}]}), (None, "no_route"))
        self.assertEqual(parse_drive({"routes": [{"result_code": 999}]}), (None, "failed"))
        self.assertEqual(parse_drive({"routes": []}), (None, "failed"))

    def test_drive_stops_on_auth_or_repeated_failure(self):
        for answers, stop, calls_expected in (([(None, "auth")], "auth", 1),
                                              ([(None, "failed")] * 5, "failed", 3),
                                              ([(None, "failed"), (30, "ok")] * 3, None, 6)):
            calls = []

            class Route:
                def drive_minutes(self, o, d, answers=answers, calls=calls):
                    calls.append(d)
                    return answers[len(calls) - 1]
            jobs = [job(i) for i in range(6)]
            for j in jobs:
                j.geo = Geo(37.5, 127.0, "address")
            self.assertEqual(fill_drive(jobs, Geo(37.6, 127.06, "address"), Route()), stop)
            self.assertEqual(len(calls), calls_expected)
            if stop:
                self.assertEqual(jobs[-1].commute.status, stop)

    def test_usage_counter(self):
        with tempfile.TemporaryDirectory() as d:
            c = UsageCounter(Path(d) / "u.json", limit=2)
            c.add(); c.add()
            self.assertFalse(c.can_call())


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Storage(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_save_rescan_unsave(self):
        j = job(1, deadline=date(2026, 12, 31))
        self.assertFalse(self.db.save_user_record(j))
        j.memo = "포트폴리오 준비"
        self.assertTrue(self.db.save_user_record(j))
        again = job(1, title="제목 바뀜", deadline=date(2027, 1, 5))
        self.db.refresh_collected(again)
        self.assertEqual((again.memo, again.saved), ("포트폴리오 준비", True))
        saved = self.db.load_saved()
        self.assertEqual((saved[0].title, saved[0].deadline, saved[0].memo), ("제목 바뀜", date(2027, 1, 5), "포트폴리오 준비"))
        self.db.unsave(j.key)
        self.assertEqual(self.db.load_saved(), [])
        fresh = job(1)
        self.db.refresh_collected(fresh)
        self.assertFalse(fresh.saved)

    def test_deadline_time_saved_and_old_db_migrated(self):
        import sqlite3
        j = job(1, deadline=date(2026, 12, 9), deadline_time="14:00", applied=True)
        self.db.save_user_record(j)
        self.assertEqual(self.db.load_saved()[0].deadline_label(), "12/09 14:00")
        old = Path(self.tmp.name) / "old.db"
        con = sqlite3.connect(old)
        con.executescript("CREATE TABLE saved_jobs (source TEXT, job_id TEXT, url TEXT, title TEXT, company_id INTEGER,"
                          " location TEXT, career TEXT, education TEXT, category TEXT, deadline TEXT, deadline_raw TEXT,"
                          " address TEXT, field_name TEXT, interested INTEGER, applied INTEGER, memo TEXT, geo_level TEXT,"
                          " straight_km REAL, collected_at TEXT, last_seen_at TEXT, PRIMARY KEY (source, job_id));"
                          "INSERT INTO saved_jobs(source, job_id, url, title, memo, interested, applied)"
                          " VALUES('jobkorea','9','u','예전 공고','메모',1,0);")
        con.commit(); con.close()
        s2 = Storage(old)
        self.assertEqual(s2.load_saved()[0].memo, "메모")
        s2.close()

    def test_clearing_record_unsaves(self):
        j = job(1, interested=True)
        self.db.save_user_record(j)
        j.interested = False
        self.assertFalse(self.db.save_user_record(j))
        self.assertEqual(self.db.load_saved(), [])

    def test_company_kept_when_shared(self):
        a, b = job(1, company="같은회사", applied=True), job(2, company="같은회사", interested=True)
        a.rating = Company("같은회사", rating=3.2, review_count=904, rating_status="ok")
        self.db.save_user_record(a); self.db.save_user_record(b)
        self.db.unsave(a.key)
        self.assertEqual(self.db.load_saved()[0].rating.rating, 3.2)

    def test_failed_rating_keeps_previous(self):
        a = job(1, company="C", applied=True)
        a.rating = Company("C", rating=4.0, review_count=10, rating_status="ok", rating_at="2026-11-22T10:00:00")
        self.db.save_user_record(a)
        a.rating = Company("C", rating_status="failed")
        self.db.save_user_record(a)
        r = self.db.load_saved()[0].rating
        self.assertEqual((r.rating, r.rating_status, r.rating_at), (4.0, "failed", "2026-11-22T10:00:00"))

    def test_settings(self):
        self.db.set_setting("keywords", ["임베디드", "펌웨어"])
        self.assertEqual(self.db.get_setting("keywords"), ["임베디드", "펌웨어"])
        self.assertEqual(self.db.get_setting("없음", "기본"), "기본")


class ExportAndBlindTest(unittest.TestCase):
    def test_export_untrusted_text(self):
        from openpyxl import load_workbook
        item = job(1, title="=1+2", memo="=메모\x01", url="file:///example")
        with tempfile.TemporaryDirectory() as d:
            ws = load_workbook(export_xlsx([item], Path(d) / "jobs.xlsx")).active
            self.assertEqual((ws["B2"].value, ws["B2"].data_type), ("=1+2", "s"))
            self.assertEqual((ws["N2"].value, ws["N2"].data_type), ("=메모", "s"))
            self.assertIsNone(ws["P2"].hyperlink)

    def test_export_expired_gray(self):
        from datetime import datetime
        from openpyxl import load_workbook
        a = job(1, deadline=date(2026, 11, 22), deadline_time="23:59", memo="메모")
        with tempfile.TemporaryDirectory() as d:
            p = export_xlsx([a], Path(d) / "o.xlsx", now=datetime(2026, 12, 2, 15, 0))
            ws = load_workbook(p).active
            self.assertEqual(ws.cell(2, 7).value, "D+10")
            self.assertEqual(ws.cell(2, 1).font.color.rgb[-6:], "9A9A9A")

    def test_export(self):
        from openpyxl import load_workbook
        j = job(1, deadline=date(2026, 11, 25), deadline_time="18:00", memo="메모", applied=True)
        j.commute = Commute(12.3, 48, "ok")
        j.rating = Company("회사1", rating=3.2, review_count=904, rating_status="ok")
        with tempfile.TemporaryDirectory() as d:
            p = export_xlsx([j, job(2, deadline_raw="상시채용")], Path(d) / "o.xlsx", today=TODAY)
            ws = load_workbook(p).active
            self.assertEqual(ws["A1"].value, "회사")
            self.assertEqual([ws.cell(2, c).value for c in (6, 7, 8, 10, 11)], ["2026-11-25 18:00", "D-3", 3.2, 12.3, 48])
            self.assertEqual(ws.cell(3, 6).value, "상시채용")
            self.assertEqual(ws.cell(2, 16).hyperlink.target, "https://x/1")
            self.assertEqual(ws.max_column, 17)
            self.assertNotIn("관심", [c.value for c in ws[1]])
            self.assertEqual(ws.cell(2, 1).font.color.rgb[-6:], "1E8E3E")
            self.assertNotIn("1E8E3E", str(getattr(ws.cell(3, 1).font.color, "rgb", "")))

    def test_jobplanet_parse(self):
        info = parse_og_title("한길플랜트엔지니어링(주) 2026년 기업정보 | 기업리뷰 1건, 2.0 리뷰평점")
        self.assertEqual(info, {"name": "한길플랜트엔지니어링(주)", "count": 1, "rating": 2.0})
        self.assertIsNone(parse_og_title("잡플래닛"))
        self.assertEqual(company_key("㈜신세계아이앤씨"), company_key("신세계아이앤씨"))


if __name__ == "__main__":
    unittest.main()
