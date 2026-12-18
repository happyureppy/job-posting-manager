"""캐치(진학사) 채용공고. 화면이 쓰는 JSON API를 페이지 없이 받는다.

목록: /api/v1.0/recruit/information/getRecruitList (50건씩), 근무지: /api/v1.0/recruit/infoDetail/workArea.
robots.txt가 막는 /Search·/Company·log API는 쓰지 않고, log API를 부르는 상세 화면도 열지 않는다.
대기업·중견기업 위주라 검색어마다 공고가 적어, 모자란 몫은 pipeline이 다른 사이트에 넘긴다.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Optional
from urllib.parse import quote

from filters import normalize_location
from models import Job, now_iso

SOURCE = "catch"
ORIGIN = "https://www.catch.co.kr"
LIST_URL = ORIGIN + "/api/v1.0/recruit/information/getRecruitList?Keyword={kw}&Sort=0&curpage={page}&pageSize={size}&onRecruitYN=Y"
WORK_URL = ORIGIN + "/api/v1.0/recruit/infoDetail/workArea?recruitID={job_id}"
DETAIL_URL = ORIGIN + "/NCS/RecruitInfoDetails/{job_id}"
PER_PAGE = 50
KST = timezone(timedelta(hours=9))


def list_url(keyword: str, page: int) -> str:
    return LIST_URL.format(kw=quote(keyword), page=page, size=PER_PAGE)


def _deadline(item: dict) -> tuple[Optional[date], str, str]:
    """(마감일, 시각, 문구). 마감 일시는 UTC라 한국 시간으로 바꾼다. 상시채용이면 마감일 없음."""
    code = (item.get("ApplyEndCode") or "").strip()
    if "상시" in code:
        return None, "", "상시채용"
    try:
        # API의 마감 일시는 UTC (14:59Z = 한국 23:59)
        end = datetime.fromisoformat((item.get("ApplyEndDatetime") or "").replace("Z", "+00:00")).astimezone(KST)
    except ValueError:
        return None, "", code
    if end.tzinfo is None:
        end = end.replace(tzinfo=KST)
    hidden = bool(item.get("ApplyEndTimeHide"))
    when = "" if hidden else f"{end:%H:%M}"
    raw = f"~{end:%m/%d}" + (f" ({code})" if code else "")
    return end.date(), when, raw


def _career(item: dict) -> str:
    """'신입', '경력 3년↑', '신입/경력', '경력무관'."""
    gubun = (item.get("CareerGubunCode") or item.get("ExperienceText") or "").strip()
    rng = (item.get("ExperienceRange") or "").strip()
    return f"{gubun} {rng}".strip() if gubun == "경력" and rng else gubun


def parse_item(item: dict, keyword: str, field_name: str, today: date) -> Optional[Job]:
    """목록 API 한 건 → Job."""
    job_id = str(item.get("RecruitID") or "").strip()
    if not job_id.isdigit():
        return None
    deadline, when, raw = _deadline(item)
    return Job(source=SOURCE, job_id=job_id, url=DETAIL_URL.format(job_id=job_id),
               title=(item.get("RecruitTitle") or "").strip(), company=(item.get("CompName") or "").strip(),
               location=normalize_location(item.get("WorkArea") or ""), career=_career(item),
               category=(item.get("AssignedTaskNameListString") or item.get("Depth") or "").strip(),
               deadline=deadline, deadline_time=when, deadline_raw=raw,
               field_name=field_name, keywords=[keyword], collected_at=now_iso())


def apply_work_area(job: Job, areas) -> bool:
    """근무지 API 결과로 주소를 채운다. 근무지가 시·도 하나뿐이면 시·군·구까지 적는다.
    '서울 강남구'처럼 도로명이 없으면 주소로 쓰지 않는다 (통근 계산이 회사명 검색으로 위치를 찾게).
    """
    if not isinstance(areas, list) or not areas or not isinstance(areas[0], dict):
        return False
    first = areas[0]
    address = " ".join((first.get("WorkAddress") or "").split())
    sido, sigungu = (first.get("WorkSido") or "").strip(), " ".join((first.get("WorkSigungu") or "").split())
    if address and address != f"{sido} {sigungu}".strip():
        job.address = address
    if sido and "/" not in job.location and (not job.location or job.location == sido):
        job.location = normalize_location(f"{sido} {sigungu}".strip())
    return bool(address or sido)


def search(driver, keyword: str, field_name: str, today: date, timeout: float = 15, log=print,
           start: int = 1) -> tuple[list[Job], str]:
    """검색어 하나의 start 페이지(50건). 전체 건수에 닿으면 마지막 페이지."""
    from scraper.common import run_fetch_search

    def is_last(value, page: int) -> bool:
        total = value.get("intTotalRecordCount") if isinstance(value, dict) else None
        return isinstance(total, int) and page * PER_PAGE >= total

    return run_fetch_search(driver, site="캐치", origin=ORIGIN, url=list_url(keyword, start), kind="json",
                            items=lambda v: (v.get("recruitData") if isinstance(v, dict) else None) or [],
                            parse=lambda r: parse_item(r, keyword, field_name, today) if isinstance(r, dict) else None,
                            per_page=PER_PAGE, keyword=keyword, page=start, timeout=timeout, log=log,
                            is_last=is_last)


def fill_details(driver, jobs: list[Job], interval: float = 0.3, timeout: float = 15,
                 *, stop=lambda: False) -> int:
    """여러 공고의 근무지를 한 번에 채운다. 성공한 건수."""
    from scraper.common import run_fetch_details
    return run_fetch_details(driver, jobs, origin=ORIGIN, url_of=lambda j: WORK_URL.format(job_id=j.job_id),
                             kind="json", apply=apply_work_area, gap=interval, timeout=timeout, stop=stop)
