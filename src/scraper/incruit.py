"""인크루트 공개 채용검색 (robots.txt 허용: search.incruit.com/list/, job.incruit.com/jobdb_info/jobpost.asp).

검색 결과는 페이지당 30건(startno), EUC-KR. 카드 ul.c_row[jobno].
상세 JSON-LD에서 주소와 연도가 붙은 접수 마감일('접수기간: 2026.11.20 ~ 2027.01.18')을 읽는다.
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Optional
from urllib.parse import quote

from filters import normalize_location, parse_deadline
from models import Job, now_iso

SOURCE = "incruit"
SEARCH_ORIGIN = "https://search.incruit.com"
DETAIL_ORIGIN = "https://job.incruit.com"
SEARCH_URL = SEARCH_ORIGIN + "/list/search.asp?col=job&kw={kw}&startno={start}"
DETAIL_URL = DETAIL_ORIGIN + "/jobdb_info/jobpost.asp?job={job_id}"
PER_PAGE = 30

_REGISTERED = re.compile(r"\([^()]*(등록|수정)\)\s*$")
_HOUR_TODAY = re.compile(r"^(\d{1,2})시\s*마감")
_PERIOD = re.compile(r"접수기간\s*:?\s*[\d.]+\s*~\s*(20\d{2})\.(\d{1,2})\.(\d{1,2})(?:\s+(\d{1,2}):(\d{2}))?")


def search_url(keyword: str, page: int) -> str:
    return SEARCH_URL.format(kw=quote(keyword), start=(page - 1) * PER_PAGE)


def parse_card(raw: dict, keyword: str, field_name: str, today: date) -> Optional[Job]:
    """검색 카드 한 건 → Job. '(5일전 등록)' 꼬리는 떼고, '23시 마감'은 오늘 23시로 본다."""
    job_id = (raw.get("id") or "").strip()
    if not job_id.isdigit():
        return None
    cond = raw.get("cond") or []
    date_raw = _REGISTERED.sub("", (raw.get("date") or "").strip()).strip()
    deadline, deadline_time = parse_deadline(date_raw, today), ""
    m = _HOUR_TODAY.match(date_raw)
    if m and 0 <= int(m.group(1)) <= 24:
        deadline, deadline_time = today, f"{int(m.group(1)):02d}:00"
    return Job(source=SOURCE, job_id=job_id, url=DETAIL_URL.format(job_id=job_id),
               title=(raw.get("title") or "").strip(), company=(raw.get("company") or "").strip(),
               location=normalize_location(cond[0]) if cond else "",
               career=cond[1] if len(cond) > 1 else "", education=cond[2] if len(cond) > 2 else "",
               category=(raw.get("sector") or "").strip(), deadline=deadline, deadline_raw=date_raw,
               deadline_time=deadline_time, field_name=field_name, keywords=[keyword], collected_at=now_iso())


def parse_detail(ld_texts: list[str]) -> dict:
    """상세 JSON-LD → {address, deadline, time, company} 중 읽은 값만."""
    for text in ld_texts or []:
        try:
            data = json.loads(text, strict=False)
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if not isinstance(item, dict) or item.get("@type") != "JobPosting":
                continue
            out: dict = {}
            loc = item.get("jobLocation") or {}
            loc = loc[0] if isinstance(loc, list) and loc else loc
            addr = loc.get("address") if isinstance(loc, dict) else None
            street = addr.get("streetAddress") if isinstance(addr, dict) else None
            if isinstance(street, str) and street.strip():
                out["address"] = re.sub(r"\s+", " ", street).strip()
            m = _PERIOD.search(item.get("description") or "")
            if m:
                try:
                    out["deadline"] = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                except ValueError:
                    pass
                if m.group(4):
                    out["time"] = f"{int(m.group(4)):02d}:{m.group(5)}"
            org = item.get("hiringOrganization")
            if isinstance(org, dict) and isinstance(org.get("name"), str):
                out["company"] = org["name"].strip()
            return out
    return {}


def apply_detail(job: Job, info: dict) -> bool:
    """주소를 채우고 연도가 붙은 마감일로 맞춘다 (상시·채용시 공고는 그대로)."""
    if not info:
        return False
    job.address = info.get("address") or job.address
    if job.deadline_kind != "rolling" and info.get("deadline"):
        job.deadline = info["deadline"]
        job.deadline_time = info.get("time", job.deadline_time)
    job.company = job.company or info.get("company", "")
    return True


def search(driver, keyword: str, field_name: str, today: date, timeout: float = 15, log=print,
           start: int = 1) -> tuple[list[Job], str]:
    """검색어 하나의 start 페이지(30건)."""
    from scraper.common import run_fetch_search
    return run_fetch_search(driver, site="인크루트", origin=SEARCH_ORIGIN, url=search_url(keyword, start),
                            kind="incruit_cards", items=lambda v: v,
                            parse=lambda r: parse_card(r, keyword, field_name, today),
                            per_page=PER_PAGE, keyword=keyword, page=start, timeout=timeout, log=log)


def fill_details(driver, jobs: list[Job], interval: float = 0.4, timeout: float = 15,
                 *, stop=lambda: False) -> int:
    """여러 공고의 상세를 한 번에 채운다. 성공한 건수."""
    from scraper.common import run_fetch_details
    return run_fetch_details(driver, jobs, origin=DETAIL_ORIGIN, url_of=lambda j: j.url, kind="ld",
                             apply=lambda job, ld: apply_detail(job, parse_detail(ld)),
                             gap=interval, timeout=timeout, stop=stop)
