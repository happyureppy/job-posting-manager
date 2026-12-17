"""사람인 파서·두 사이트 합치기 테스트 (2026-11-22 실제 페이지에서 옮긴 값)."""
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(ROOT))

from filters import merge_cross_site  # noqa: E402
from models import Geo, Job  # noqa: E402
from pipeline import CollectSettings  # noqa: E402
from scraper.saramin import apply_detail, parse_card, parse_detail  # noqa: E402

TODAY = date(2026, 11, 22)
CARDS = [
    {"id": "55583608", "title": "[MDS테크] 임베디드 SW 기술지원 채용(경력)", "company": "(주)엠디에스테크",
     "date": "~ 11/30(월)", "cond": ["경기 성남시 분당구", "경력 3~5년", "대졸↑", "정규직"],
     "sector": "임베디드, C++, C언어, S/W, Python 외 수정일 26/11/16"},
    {"id": "55451018", "title": "[신입/정규직] HW, 임베디드, SW 개발 엔지니어 채용", "company": "(주)인포매직스",
     "date": "채용시", "cond": ["경기 과천시", "신입", "대졸↑", "정규직", "3,700 만원"],
     "sector": "임베디드, C++, Python, SI개발, 라즈베리파이 외 수정일 26/11/05"},
]
DETAIL = {"found": True, "address": "(13493) 경기 성남시 분당구 대왕판교로644번길 49, 9층",
          "lat": "37.4001662034279", "lng": "127.112312371111",
          "period": "시작일 2026.11.16 00:00 마감일 2026.11.30 23:59",
          "summary": ["경력 경력 3~5년", "학력 대졸(4년제) 이상", "근무형태 정규직 수습기간 3개월"]}
ROLLING_DETAIL = {"found": True, "address": "(13840) 경기 과천시 과천대로7길 33 디 테크 타워 과천",
                  "lat": "37.4137969768203", "lng": "126.99", "period": "시작일 2026.11.02 09:00", "summary": []}


class SaraminTest(unittest.TestCase):
    def test_cards(self):
        a, b = [parse_card(c, "임베디드", "임베디드", TODAY) for c in CARDS]
        self.assertEqual((a.source, a.job_id, a.company, a.location, a.career, a.education),
                         ("saramin", "55583608", "(주)엠디에스테크", "경기 성남시 분당구", "경력 3~5년", "대졸↑"))
        self.assertEqual(a.deadline, date(2026, 11, 30))
        self.assertEqual(a.category, "임베디드, C++, C언어, S/W, Python")
        self.assertEqual(a.url, "https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=55583608")
        self.assertEqual((b.deadline, b.deadline_kind, b.deadline_label()), (None, "rolling", "상시"))
        self.assertIsNone(parse_card({"id": "", "title": "광고"}, "k", "f", TODAY))

    def test_detail(self):
        a = parse_card(CARDS[0], "임베디드", "임베디드", TODAY)
        apply_detail(a, parse_detail(DETAIL))
        self.assertEqual(a.address, "경기 성남시 분당구 대왕판교로644번길 49, 9층")
        self.assertEqual((a.geo.level, round(a.geo.lat, 3), round(a.geo.lng, 3)), ("address", 37.4, 127.112))
        self.assertEqual((a.deadline_label(), a.education), ("11/30 23:59", "대졸(4년제) 이상"))

    def test_rolling_detail_keeps_no_deadline(self):
        b = parse_card(CARDS[1], "임베디드", "임베디드", TODAY)
        apply_detail(b, parse_detail(ROLLING_DETAIL))
        self.assertIsNone(b.deadline)
        self.assertTrue(b.address.startswith("경기 과천시"))

    def test_bad_coordinates_ignored(self):
        self.assertNotIn("geo", parse_detail({"lat": "0", "lng": "0", "address": "x"}))
        self.assertNotIn("geo", parse_detail({"lat": "", "lng": ""}))

    def test_sources_required(self):
        self.assertIn("사이트", " ".join(CollectSettings(sources=[]).validate()))


class MergeTest(unittest.TestCase):
    def job(self, source, i, company, title, deadline=None, **kw):
        return Job(source=source, job_id=str(i), url=f"https://{source}/{i}", title=title, company=company,
                   deadline=deadline, **kw)

    def test_same_posting_on_both_sites(self):
        jk = self.job("jobkorea", 1, "㈜엠디에스테크", "[MDS테크] 임베디드 SW 기술지원 채용(경력)", date(2026, 11, 30))
        sr = self.job("saramin", 9, "(주)엠디에스테크", "[MDS테크] 임베디드 SW 기술지원 채용 (경력)", date(2026, 11, 30),
                      address="경기 성남시 분당구 대왕판교로644번길 49", deadline_time="23:59")
        sr.geo = Geo(37.4, 127.11, "address")
        out = merge_cross_site([jk, sr])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].source_label, "잡코리아+사람인")
        self.assertEqual((out[0].address[:6], out[0].geo.level, out[0].deadline_time), ("경기 성남시", "address", "23:59"))

    def test_different_deadline_or_same_site_kept(self):
        a = self.job("jobkorea", 1, "A사", "펌웨어 개발", date(2026, 12, 1))
        b = self.job("saramin", 2, "A사", "펌웨어 개발", date(2026, 12, 20))     # 다른 회차
        c = self.job("jobkorea", 3, "A사", "펌웨어 개발", date(2026, 12, 1))     # 같은 사이트 다른 공고번호
        self.assertEqual(len(merge_cross_site([a, b, c])), 3)


if __name__ == "__main__":
    unittest.main()
