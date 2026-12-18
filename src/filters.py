"""수집한 공고 정리: 중복 제거, 여러 사이트에 올라온 같은 공고 합치기, 마감일 해석, 조건 필터, 정렬."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import Iterable, Optional

from dateutil.relativedelta import relativedelta

from models import Job

DOMESTIC_PREFIXES = (
    "서울", "경기", "인천", "부산", "대구", "광주", "대전", "울산", "세종",
    "강원", "충북", "충남", "충청", "전북", "전남", "전라", "경북", "경남", "경상", "제주", "전국",
)

_MONTH_DAY = re.compile(r"(\d{1,2})[./](\d{1,2})")
_YEAR_MONTH_DAY = re.compile(r"(20\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})")
_NOISE_IN_NAME = re.compile(r"\(주\)|㈜|주식회사|\(유\)|\[[^\]]*\]|\([^)]*\)")


def dedupe(jobs: Iterable[Job]) -> list[Job]:
    """같은 (사이트, 공고 번호)는 하나만 남기고 찾은 검색어는 합친다."""
    seen: dict[tuple[str, str], Job] = {}
    for job in jobs:
        kept = seen.setdefault(job.key, job)
        if kept is not job:
            kept.keywords += [kw for kw in job.keywords if kw not in kept.keywords]
    return list(seen.values())


def _normalize(text: str) -> str:
    """회사명·공고명 비교용: 법인 표기·괄호·기호·공백을 뺀다."""
    return re.sub(r"[^0-9a-z가-힣]", "", _NOISE_IN_NAME.sub("", text or "").lower())


def posting_key(job: Job) -> tuple[str, str]:
    """여러 사이트의 같은 공고를 알아보는 열쇠: 정규화한 (회사명, 공고명)."""
    return _normalize(job.company), _normalize(job.title)


def same_posting(kept: Job, job: Job) -> bool:
    """다른 사이트의 같은 공고인지: 마감일이 같거나 한쪽이 불명이어야 한다."""
    return (kept.source != job.source and job.source not in kept.also_on
            and kept.source not in job.also_on and kept.also_on.keys().isdisjoint(job.also_on)
            and (kept.deadline is None or job.deadline is None or kept.deadline == job.deadline))


def absorb(kept: Job, job: Job) -> None:
    """같은 공고로 본 job의 링크·검색어·주소·마감 시각을 kept에 보탠다."""
    kept.also_on[job.source] = job.url
    kept.also_on.update(job.also_on)
    kept.keywords += [kw for kw in job.keywords if kw not in kept.keywords]
    if not kept.address and job.address:
        kept.address, kept.geo = job.address, job.geo or kept.geo
    if kept.deadline is None and job.deadline is not None:
        kept.deadline, kept.deadline_raw, kept.deadline_time = job.deadline, job.deadline_raw, job.deadline_time
    elif not kept.deadline_time and job.deadline_time and kept.deadline == job.deadline:
        kept.deadline_time = job.deadline_time


class PostingIndex:
    """회사명·공고명이 같아도 마감일이나 출처가 다르면 별도 후보로 둔다."""
    def __init__(self):
        self.candidates: dict[tuple[str, str], list[Job]] = {}

    def add(self, job: Job) -> Job:
        """공고를 합친 경우 기존 대표 공고를, 아니면 입력 공고를 반환한다."""
        key = posting_key(job)
        if not all(key):
            return job
        candidates = self.candidates.setdefault(key, [])
        for other in candidates:
            if same_posting(other, job):
                absorb(other, job)
                return other
        candidates.append(job)
        return job


def merge_cross_site(jobs: Iterable[Job]) -> list[Job]:
    """여러 사이트에 같이 올라온 공고를 먼저 나온 공고 하나로 합친다."""
    index = PostingIndex()
    return [job for job in jobs if index.add(job) is job]


def parse_deadline(raw: str, today: date) -> Optional[date]:
    """'12/31(목) 마감', '~12.06 (일)', '오늘마감' 같은 문구 → 날짜.
    연도가 없으면 오늘 이후 가장 가까운 날로 본다. 상시이거나 알 수 없으면 None (추측하지 않음).
    """
    if not raw:
        return None
    text = raw.strip()
    compact = text.replace(" ", "")
    if "상시" in compact or compact.startswith("채용시"):
        return None
    if "오늘마감" in compact:
        return today
    if "내일마감" in compact:
        return today + timedelta(days=1)

    m = _YEAR_MONTH_DAY.search(text)
    if m:
        return _safe_date(*map(int, m.groups()))

    m = _MONTH_DAY.search(text)
    if not m:
        return None
    month, day = map(int, m.groups())
    candidate = _safe_date(today.year, month, day)
    # 12월에 본 '01/12'는 다음 해로 본다 (며칠 지난 마감은 올해로 둔다)
    if candidate and candidate < today - timedelta(days=7):
        candidate = _safe_date(today.year + 1, month, day)
    return candidate


def parse_iso_deadline(value: str) -> Optional[date]:
    """'2026-12-31T10:50' 같은 ISO 일시 → 날짜."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.strip()).date()
    except ValueError:
        return parse_deadline(value, date.today())


def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:
        return None


@lru_cache(maxsize=8)
def window_end(today: date) -> date:
    """실행일부터 달력 기준 6개월 뒤 (월말을 맞춘다)."""
    return today + relativedelta(months=6)


def within_window(job: Job, today: date) -> bool:
    """마감이 지난 공고는 빼고, 6개월 이내 마감과 상시·날짜 불명 공고는 남긴다."""
    return job.deadline is None or today <= job.deadline <= window_end(today)


def normalize_location(text: str) -> str:
    """사이트마다 다른 근무지 표기를 맞춘다. '전남광주 광산구' → '광주 광산구', 끝의 ' 외' 제거."""
    parts = []
    for seg in re.split(r"\s*/\s*", (text or "").strip()):
        seg = re.sub(r"^전남광주", "광주", seg)
        seg = re.sub(r"\s+외(\s*\d+.*)?$", "", seg).strip()
        if seg:
            parts.append(seg)
    return "/".join(parts)


def location_segments(location: str) -> list[str]:
    """'서울/경기/울산'처럼 여러 근무지를 적은 값 → ['서울', '경기', '울산']."""
    return [seg.strip() for seg in re.split(r"[/,]", location or "") if seg.strip()]


def is_domestic(job: Job) -> bool:
    """근무지가 국내인지. 비어 있으면 빼지 않는다."""
    segments = location_segments(job.location)
    return not segments or any(seg.startswith(DOMESTIC_PREFIXES) for seg in segments)


REGION_NAMES = {
    "서울": ("서울",), "부산": ("부산",), "대구": ("대구",), "인천": ("인천",), "광주": ("광주",),
    "대전": ("대전",), "울산": ("울산",), "세종": ("세종",), "경기": ("경기",), "강원": ("강원",),
    "충북": ("충북", "충청북도"), "충남": ("충남", "충청남도"), "전북": ("전북", "전라북도"),
    "전남": ("전남", "전라남도"), "경북": ("경북", "경상북도"), "경남": ("경남", "경상남도"), "제주": ("제주",),
}


def _province_match(loc: str, r: str) -> bool:
    names = REGION_NAMES.get(r, (r,))
    if any(loc.startswith(n) for n in names):
        return True
    # '광주'는 '경기 광주시'와 헷갈리므로 시작할 때만 맞춘다
    return r != "광주" and any(n in loc for n in names)


def _unit_stem(unit: str) -> str:
    """'성남시' → '성남', '강남구' → '강남' ('중구'처럼 두 글자는 그대로)."""
    return unit[:-1] if len(unit) > 2 and unit[-1] in "시군구" else unit


def _unit_in(loc: str, unit: str) -> bool:
    """근무지의 단어 중에 시·군·구가 있는지 ('서구'는 '달서구'와 맞지 않는다)."""
    stem = _unit_stem(unit)
    for word in loc.split()[1:] or loc.split():
        if word in (unit, stem) or (word.startswith(unit) and len(word) > len(unit)):
            return True
    return False


def matches_region(job: Job, regions: Iterable[str]) -> bool:
    """지역 조건 검사. 조건이나 근무지가 없으면 통과, 근무지가 여럿이면 하나라도 맞으면 통과.
    '광주'(광역시)는 근무지가 '광주'로 시작할 때만 맞는다. '서울 강남구'처럼 시·군·구까지 적은 조건은 둘 다 맞아야 한다.
    """
    regions = [r.strip() for r in regions if r.strip()]
    segments = location_segments(job.location)
    if not regions or not segments:
        return True
    # 캐치 목록은 시·도만 주므로 주소를 받기 전에는 시·군·구 조건을 일단 통과시킨다
    loose = job.source == "catch" and not job.address
    return any(_region_hit(seg, r, loose) for seg in segments for r in regions)


def _region_hit(loc: str, r: str, loose: bool = False) -> bool:
    """근무지 한 곳과 지역 조건 하나 비교. loose면 시·도만 적힌 근무지를 일단 통과시킨다."""
    prov, _, unit = r.partition(" ")
    if unit:
        if not _province_match(loc, prov):
            return False
        return (loose and len(loc.split()) == 1) or _unit_in(loc, unit)
    return _province_match(loc, r)


def matches_career(job: Job, career: str) -> bool:
    """career: 전체 | 신입 | 경력. '경력무관'·'신입·경력'은 어느 쪽이든 통과."""
    if career in ("", "전체") or not job.career or "무관" in job.career:
        return True
    return career in job.career


def apply_filters(jobs: Iterable[Job], today: date, regions: Iterable[str] = (),
                  career: str = "전체") -> list[Job]:
    """중복 제거 → 조건 검사 → 마감 임박순 정렬."""
    regions = list(regions)
    out = [job for job in dedupe(jobs) if passes(job, today, regions, career)]
    return sort_jobs(out, "deadline")


def passes(job: Job, today: date, regions: list[str], career: str) -> bool:
    """공고 한 건이 6개월·경력·국내·지역 조건을 모두 만족하는지 (가벼운 검사부터)."""
    return (within_window(job, today) and matches_career(job, career)
            and is_domestic(job) and matches_region(job, regions))


def sort_jobs(jobs: list[Job], key: str = "deadline", now: Optional[datetime] = None) -> list[Job]:
    """deadline: 마감 임박순(상시·불명은 뒤) / commute: 자동차 시간 짧은 순(미확인은 뒤).
    now를 주면 마감이 지난 공고를 맨 뒤로 보낸다.
    """
    if key == "commute":
        def sort_key(j: Job):
            minutes = j.commute.drive_min if j.commute else None
            km = j.commute.straight_km if j.commute else None
            return (minutes is None, minutes or 0, km is None, km or 0)
    else:
        def sort_key(j: Job):
            return (j.deadline is None, j.deadline or date.max, j.title)
    ordered = sorted(jobs, key=sort_key)
    if now is None:
        return ordered
    live, expired = [], []
    for job in ordered:
        (expired if job.is_expired(now) else live).append(job)
    expired.sort(key=lambda j: j.deadline, reverse=True)
    return live + expired
