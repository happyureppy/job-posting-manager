"""지역 필터: 시·도 짧은 이름 ↔ 근무지 표기."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path[:0] = [str(ROOT)]
from filters import matches_region  # noqa: E402
from models import Job  # noqa: E402


def job(loc):
    return Job(source="x", job_id="1", url="u", title="t", company="c", location=loc)


class RegionTest(unittest.TestCase):
    def test_cases(self):
        cases = [("서울 강남구", ["서울"], True), ("경기 광주시", ["광주"], False), ("광주 서구", ["광주"], True),
                 ("광주광역시 북구", ["광주"], True), ("충청북도 청주시", ["충북"], True), ("충북 청주시", ["충북"], True),
                 ("경기 성남시", ["서울"], False), ("", ["서울"], True), ("경기 광주시", ["경기"], True),
                 ("강원특별자치도 춘천시", ["강원"], True), ("전북특별자치도 전주시", ["전북"], True),
                 ("경상남도 창원시", ["경남", "부산"], True), ("부산 해운대구", [], True),
                 # 시·군·구 단위
                 ("서울 강남구", ["서울 강남구"], True), ("서울 서초구", ["서울 강남구"], False),
                 ("경기 성남시 분당구", ["경기 성남시"], True), ("경기 광주시", ["경기 광주시"], True),
                 ("광주 서구", ["경기 광주시"], False), ("서울 중구", ["서울 중구"], True), ("부산 중구", ["서울 중구"], False),
                 ("서울", ["서울 강남구"], False), ("경기도 화성시", ["경기 화성시"], True),
                 ("경기 수원시 영통구", ["경기 수원시"], True), ("서울 중랑구", ["서울 중구"], False),
                 ("대구 달서구", ["대구 서구"], False), ("대구 서구", ["대구 서구"], True),
                 ("경기 수원시영통구", ["경기 수원시"], True), ("인천 미추홀구", ["인천 미추홀구"], True),
                 ("강원 고성군", ["경남 고성군"], False), ("경기 성남", ["경기 성남시"], True),
                 ("서울 강서구", ["서울 서구"], False)]
        for loc, regions, expected in cases:
            with self.subTest(loc=loc, regions=regions):
                self.assertEqual(matches_region(job(loc), regions), expected)


if __name__ == "__main__":
    unittest.main()
