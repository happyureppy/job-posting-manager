"""수집한 공고 정리: 중복 제거, 두 사이트 공고 합치기, 마감일 해석, 조건 필터, 정렬."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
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


# ---------------- 중복 ----------------

def dedupe(jobs: Iterable[Job]) -> list[Job]:
    """같은 (출처, 공고 ID)는 하나만 남기고, 찾은 검색어는 합친다."""
    seen: dict[tuple[str, str], Job] = {}
    for job in jobs:
        kept = seen.setdefault(job.key, job)
        if kept is not job:
            kept.keywords += [kw for kw in job.keywords if kw not in kept.keywords]
    return list(seen.values())


def _normalize(text: str) -> str:
    """회사명·공고명 비교용: 법인 표기·괄호 내용·기호·공백을 뺀다."""
    return re.sub(r"[^0-9a-z가-힣]", "", _NOISE_IN_NAME.sub("", text or "").lower())


def merge_cross_site(jobs: Iterable[Job]) -> list[Job]:
    """두 사이트에 같이 올라온 공고를 하나로 합친다.
    회사명·공고명이 같고 마감일이 같거나 한쪽이 불명이면 같은 공고로 본다.
    먼저 나온 공고를 남기고, 다른 사이트 링크·검색어·주소·마감 시각을 보탠다."""
    kept: list[Job] = []
    index: dict[tuple[str, str], Job] = {}
    for job in jobs:
        key = (_normalize(job.company), _normalize(job.title))
        other = index.get(key) if all(key) else None
        same_posting = (other is not None and other.source != job.source and job.source not in other.also_on
                        and (other.deadline is None or job.deadline is None or other.deadline == job.deadline))
        if not same_posting:
            index.setdefault(key, job)
            kept.append(job)
            continue
        other.also_on[job.source] = job.url
        other.keywords += [kw for kw in job.keywords if kw not in other.keywords]
        if not other.address and job.address:
            other.address, other.geo = job.address, job.geo or other.geo
        if not other.deadline_time and job.deadline_time and other.deadline == job.deadline:
            other.deadline_time = job.deadline_time
    return kept


# ---------------- 마감일 ----------------

def parse_deadline(raw: str, today: date) -> Optional[date]:
    """'12/31(목) 마감', '~12.06 (일)', '2026.12.31(목) 10시', '오늘마감', '내일마감' → 날짜.
    상시채용이거나 판단할 수 없으면 None (추측하지 않는다)."""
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
    # 연도가 없으면 오늘 이후 가장 가까운 날짜로 본다 (12월에 본 '01/12'는 다음 해)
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


def window_end(today: date) -> date:
    """실행일부터 달력 기준 6개월 (8/31 + 6개월 = 2/28처럼 월말을 맞춘다)."""
    return today + relativedelta(months=6)


# ---------------- 조건 ----------------

def within_window(job: Job, today: date) -> bool:
    """마감이 지난 공고는 빼고, 6개월 이내 마감과 상시·날짜 불명 공고는 남긴다."""
    return job.deadline is None or today <= job.deadline <= window_end(today)


def is_domestic(job: Job) -> bool:
    """근무지가 국내인지. 근무지가 비어 있으면 빼지 않고 '확인 필요'로 남긴다."""
    location = job.location.strip()
    return not location or location.startswith(DOMESTIC_PREFIXES)


# 시·도 짧은 이름 → 근무지에 적힐 수 있는 이름들 (사이트마다 '충북'·'충청북도'처럼 다르게 적는다)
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
    return r != "광주" and any(n in loc for n in names)


def _unit_stem(unit: str) -> str:
    """'성남시' → '성남', '강남구' → '강남', '중구'는 그대로 (근무지에 '시'·'구'가 빠져 있어도 맞게)."""
    return unit[:-1] if len(unit) > 2 and unit[-1] in "시군구" else unit


def _unit_in(loc: str, unit: str) -> bool:
    """근무지의 단어 중에 시·군·구가 있는지. '성남시'는 '성남시'·'성남'과 맞고, '서구'는 '달서구'와 맞지 않는다."""
    stem = _unit_stem(unit)
    for word in loc.split()[1:] or loc.split():
        if word in (unit, stem) or (word.startswith(unit) and len(word) > len(unit)):  # '수원시영통구'처럼 붙여 쓴 경우
            return True
    return False


def matches_region(job: Job, regions: Iterable[str]) -> bool:
    """지역 조건이 없거나 근무지가 비어 있으면 통과.
    - '서울'은 '서울 강남구'와, '충북'은 '충청북도 청주시'와 맞는다.
    - '광주'(광주광역시)는 근무지가 '광주'로 시작할 때만 맞는다 ('경기 광주시'와 구분).
    - '서울 강남구', '경기 성남시'처럼 시·군·구까지 적은 조건은 시·도와 시·군·구가 모두 맞아야 한다."""
    regions = [r.strip() for r in regions if r.strip()]
    loc = job.location.strip()
    if not regions or not loc:
        return True
    for r in regions:
        prov, _, unit = r.partition(" ")
        if unit:
            if _province_match(loc, prov) and _unit_in(loc, unit):
                return True
            continue
        names = REGION_NAMES.get(r, (r,))
        if any(loc.startswith(n) for n in names):
            return True
        if r != "광주" and any(n in loc for n in names):
            return True
    return False


def matches_career(job: Job, career: str) -> bool:
    """career: 전체 | 신입 | 경력. '경력무관'·'신입·경력'은 어느 쪽이든 통과."""
    if career in ("", "전체") or not job.career or "무관" in job.career:
        return True
    return career in job.career


def apply_filters(jobs: Iterable[Job], today: date, regions: Iterable[str] = (),
                  career: str = "전체") -> list[Job]:
    """중복 제거 → 국내·6개월·지역·경력 조건 → 마감 임박순 정렬."""
    regions = list(regions)
    out = [job for job in dedupe(jobs)
           if is_domestic(job) and within_window(job, today)
           and matches_region(job, regions) and matches_career(job, career)]
    return sort_jobs(out, "deadline")


# ---------------- 정렬 ----------------

def sort_jobs(jobs: list[Job], key: str = "deadline", now: Optional[datetime] = None) -> list[Job]:
    """key='deadline': 마감 임박순, 상시·불명은 뒤 / key='commute': 통근 짧은 순, 미확인은 뒤.
    now를 주면 마감이 지난 공고는 맨 뒤로 보낸다 (최근에 지난 것부터)."""
    if key == "commute":
        def sort_key(j: Job):
            minutes = j.commute.transit_min if j.commute else None
            km = j.commute.straight_km if j.commute else None
            return (minutes is None, minutes or 0, km is None, km or 0)
    else:
        def sort_key(j: Job):
            return (j.deadline is None, j.deadline or date.max, j.title)
    ordered = sorted(jobs, key=sort_key)
    if now is None:
        return ordered
    live = [j for j in ordered if not j.is_expired(now)]
    expired = sorted((j for j in ordered if j.is_expired(now)), key=lambda j: j.deadline, reverse=True)
    return live + expired
