"""잡코리아 공개 채용검색 (robots.txt 허용: /Search/, /Recruit/GI_Read/).

검색 결과는 페이지당 20건. 카드 줄을 화면 글자 배치로 나눠 읽으므로 검색은 페이지를 열어 읽는다.
화면 class 이름은 자주 바뀌어 쓰지 않고, 제목 링크 속성과 줄 규칙으로만 읽는다.
상세는 HTML 안의 JSON-LD(JobPosting)에서 주소·마감 일시·학력을 읽는다.
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Optional
from urllib.parse import quote

from filters import parse_deadline, parse_iso_deadline
from models import Job, now_iso

ORIGIN = "https://www.jobkorea.co.kr"
SEARCH_URL = ORIGIN + "/Search/?stext={kw}&tabType=recruit&Page_No={page}"
DETAIL_URL = ORIGIN + "/Recruit/GI_Read/{job_id}"
PER_PAGE = 20
TITLE_SELECTOR = 'a[data-sentry-component="Title"]'

CARD_JS = r"""
return [...document.querySelectorAll('a[data-sentry-component="Title"]')].map(t => {
  let c = t;
  while (c.parentElement && c.parentElement.querySelectorAll('a[data-sentry-component="Title"]').length === 1) c = c.parentElement;
  const anchors = [...c.querySelectorAll('a[href*="/Recruit/GI_Read/"]')];
  const ca = anchors.find(a => a !== t && !a.contains(t) && a.innerText.trim());
  const company = ca ? ((ca.querySelector('span') || ca).innerText.trim()) : '';
  return {href: t.href, title: t.innerText.trim(), company, lines: c.innerText.split('\n').map(s => s.trim()).filter(Boolean)};
});
"""

NOISE = {"스크랩", "•", "신입 지원 가능", "즉시 지원", "홈페이지 지원", "이메일 지원", "우편 지원", "방문 지원"}
_CAREER = re.compile(r"신입|경력")
BENEFIT_WORDS = ("보험", "연차", "휴가", "이벤트", "지원,", "식사")
_JOB_ID = re.compile(r"/Recruit/GI_Read/(\d+)")


def job_id_from_url(url: str) -> Optional[str]:
    """'/Recruit/GI_Read/50089017' → '50089017'."""
    m = _JOB_ID.search(url or "")
    return m.group(1) if m else None


def parse_card(raw: dict, keyword: str, field_name: str, today: date) -> Optional[Job]:
    """검색 카드 한 건 → Job. 줄 중 마감·경력·연봉을 먼저 고르고, 복리후생을 뺀 나머지가 근무지·직무 순서."""
    job_id = job_id_from_url(raw.get("href", ""))
    if not job_id:
        return None
    title, company = raw.get("title", ""), raw.get("company", "")
    lines = raw.get("lines", [])
    if title in lines:
        lines = lines[lines.index(title) + 1:]
    rest = [line for line in lines
            if line not in NOISE and line != title and not line.endswith("등록")
            and not (company and line.startswith(company))]

    deadline_raw = next((s for s in rest if "마감" in s or "상시" in s), "")
    career = next((s for s in rest if _CAREER.search(s) and len(s) <= 12), "")
    salary = next((s for s in rest if s.startswith("연봉") or "만원" in s), "")
    others = [s for s in rest if s not in (deadline_raw, career, salary)
              and not any(w in s for w in BENEFIT_WORDS)]
    location = others[0] if others else ""
    category = others[1] if len(others) > 1 else ""

    return Job(source="jobkorea", job_id=job_id, url=DETAIL_URL.format(job_id=job_id), title=title,
               company=company, location=location, career=career, category=category,
               deadline=parse_deadline(deadline_raw, today), deadline_raw=deadline_raw,
               field_name=field_name, keywords=[keyword], collected_at=now_iso())


def parse_jobposting(ld_texts: list[str]) -> dict:
    """상세 JSON-LD 중 JobPosting에서 필요한 값만."""
    for text in ld_texts:
        try:
            data = json.loads(text)
        except ValueError:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            types = item.get("@type")
            types = types if isinstance(types, list) else [types]
            if "JobPosting" not in types:
                continue
            loc = item.get("jobLocation") or {}
            if isinstance(loc, list):
                loc = loc[0] if loc else {}
            addr = (loc.get("address") or {}) if isinstance(loc, dict) else {}
            street = addr.get("streetAddress", "") if isinstance(addr, dict) else str(addr)
            org = item.get("hiringOrganization") or {}
            return {
                "address": re.sub(r"\s+", " ", street or "").strip(),
                "valid_through": item.get("validThrough", ""),
                "education": item.get("educationRequirements", "") or "",
                "experience": item.get("experienceRequirements", "") or "",
                "company": org.get("name", "") if isinstance(org, dict) else "",
                "title": item.get("title", ""),
            }
    return {}


def _text(value) -> str:
    """JSON-LD 값 중 문자열만 쓴다 (경력·학력이 객체로 오는 경우가 있다)."""
    return value.strip() if isinstance(value, str) else ""


def apply_detail(job: Job, info: dict) -> bool:
    """상세 정보로 빈 칸을 채우고 마감 일시를 맞춘다. 상시채용의 validThrough는 임시 날짜라 쓰지 않는다."""
    if not info:
        return False
    job.address = _text(info.get("address")) or job.address
    if isinstance(info.get("valid_through"), str) and info["valid_through"] and job.deadline_kind != "rolling":
        job.deadline = parse_iso_deadline(info["valid_through"]) or job.deadline
        m = re.search(r"T(\d{1,2}):(\d{2})", info["valid_through"])
        job.deadline_time = f"{int(m.group(1)):02d}:{m.group(2)}" if m else job.deadline_time
    job.education = _text(info.get("education")) or job.education
    job.career = job.career or _text(info.get("experience"))
    job.company = job.company or _text(info.get("company"))
    return True


def search(driver, keyword: str, field_name: str, today: date, timeout: float = 15, log=print,
           start: int = 1) -> tuple[list[Job], str]:
    """검색어 하나의 start 페이지."""
    from scraper.common import run_search
    return run_search(driver, site="잡코리아", url=SEARCH_URL.format(kw=quote(keyword), page=start),
                      ready_selector=TITLE_SELECTOR, card_js=CARD_JS,
                      parse=lambda r: parse_card(r, keyword, field_name, today), per_page=PER_PAGE,
                      keyword=keyword, page=start, timeout=timeout, log=log)


def fill_details(driver, jobs: list[Job], interval: float = 0.5, timeout: float = 15,
                 *, stop=lambda: False) -> int:
    """여러 공고의 상세를 HTML만 받아 한 번에 채운다. 성공한 건수."""
    from scraper.common import run_fetch_details
    return run_fetch_details(driver, jobs, origin=ORIGIN, url_of=lambda j: j.url, kind="ld",
                             apply=lambda job, ld: apply_detail(job, parse_jobposting(ld)),
                             gap=interval, timeout=timeout, stop=stop)
