"""사람인 공개 채용검색 (robots.txt 허용: /zf_user/search/, /zf_user/jobs/view, /zf_user/jobs/relay/view).

검색 결과는 페이지당 40건 (div.item_recruit). 상세는 본문이 HTML에 들어 있는 /zf_user/jobs/view에서 읽는다.
한 화면에 다른 공고가 이어 붙을 수 있어 이 공고 번호가 붙은 구역(section.jview-…-번호)만 읽는다.
검색·상세 모두 페이지를 그리지 않는다 (FETCH_JS의 saramin_cards·saramin_detail).
"""
from __future__ import annotations

import re
from datetime import date
from typing import Optional
from urllib.parse import quote

from filters import parse_deadline
from models import Geo, Job, now_iso

SOURCE = "saramin"
SEARCH_URL = "https://www.saramin.co.kr/zf_user/search/recruit?searchword={kw}&recruitPage={page}"
DETAIL_URL = "https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx={job_id}"
VIEW_URL = "https://www.saramin.co.kr/zf_user/jobs/view?rec_idx={job_id}"
ORIGIN = "https://www.saramin.co.kr"
PER_PAGE = 40

_SECTOR_TAIL = re.compile(r"\s*외?\s*(수정일|등록일)\s*\d{2}/\d{2}/\d{2}\s*$")
_END = re.compile(r"마감일\s*(20\d{2})\.(\d{1,2})\.(\d{1,2})(?:\s+(\d{1,2}):(\d{2}))?")


def parse_card(raw: dict, keyword: str, field_name: str, today: date) -> Optional[Job]:
    """검색 카드 한 건 → Job. 공고 번호가 없으면 None."""
    job_id = (raw.get("id") or "").strip()
    if not job_id.isdigit():
        return None
    cond = raw.get("cond") or []
    date_raw = raw.get("date", "").strip()
    return Job(source=SOURCE, job_id=job_id, url=DETAIL_URL.format(job_id=job_id), title=raw.get("title", "").strip(),
               company=raw.get("company", "").strip(),
               location=cond[0] if len(cond) > 0 else "", career=cond[1] if len(cond) > 1 else "",
               education=cond[2] if len(cond) > 2 else "",
               category=_SECTOR_TAIL.sub("", raw.get("sector", "")).strip(),
               deadline=parse_deadline(date_raw, today), deadline_raw=date_raw,
               field_name=field_name, keywords=[keyword], collected_at=now_iso())


def parse_detail(info: dict) -> dict:
    """상세 구역 → {address, geo, deadline, time, education} 중 읽은 값만."""
    out: dict = {}
    if not info:
        return out
    addr = re.sub(r"^\(\d{5}\)\s*", "", (info.get("address") or "").strip())
    if addr:
        out["address"] = addr
    try:
        lat, lng = float(info.get("lat") or ""), float(info.get("lng") or "")
        if 33 < lat < 39 and 124 < lng < 132:
            out["geo"] = Geo(lat, lng, "address")
    except ValueError:
        pass
    m = _END.search(info.get("period") or "")
    if m:
        try:
            out["deadline"] = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
        if m.group(4):
            out["time"] = f"{int(m.group(4)):02d}:{m.group(5)}"
    for line in info.get("summary") or []:
        if line.startswith("학력 "):
            out["education"] = line[3:].strip()
    return out


def apply_detail(job: Job, parsed: dict) -> bool:
    """상세 정보로 빈 칸을 채운다. 사람인이 준 좌표가 있으면 주소 검색 없이 그대로 쓴다."""
    job.address = parsed.get("address") or job.address
    if parsed.get("geo"):
        job.geo = parsed["geo"]
    if job.deadline_kind != "rolling" and parsed.get("deadline"):
        job.deadline = parsed["deadline"]
        job.deadline_time = parsed.get("time", job.deadline_time)
    job.education = parsed.get("education") or job.education
    return bool(parsed)


def search(driver, keyword: str, field_name: str, today: date, timeout: float = 15, log=print,
           start: int = 1) -> tuple[list[Job], str]:
    """검색어 하나의 start 페이지(40건)."""
    from scraper.common import run_fetch_search
    return run_fetch_search(driver, site="사람인", origin=ORIGIN, url=SEARCH_URL.format(kw=quote(keyword), page=start),
                            kind="saramin_cards", items=lambda v: v,
                            parse=lambda r: parse_card(r, keyword, field_name, today),
                            per_page=PER_PAGE, keyword=keyword, page=start, timeout=timeout, log=log)


def fill_details(driver, jobs: list[Job], interval: float = 0.5, timeout: float = 15,
                 *, stop=lambda: False) -> int:
    """여러 공고의 주소·좌표·마감 일시·학력을 한 번에 채운다. 성공한 건수."""
    from scraper.common import run_fetch_details
    return run_fetch_details(driver, jobs, origin=ORIGIN, url_of=lambda j: VIEW_URL.format(job_id=j.job_id),
                             kind="saramin_detail", apply=lambda job, info: apply_detail(job, parse_detail(info)),
                             gap=interval, timeout=timeout, stop=stop)
