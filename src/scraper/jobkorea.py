"""잡코리아 공개 채용검색 수집.

페이지 구조
- 검색 결과: 페이지당 20건. 공고 제목 링크는 a[data-sentry-component="Title"], href에 /Recruit/GI_Read/<공고ID>
  카드 텍스트 줄: 제목 / 회사 / 근무지 / 직무 / (연봉) / 지원방법 / 경력 / 'MM/DD(요일) 등록' / 'MM/DD(요일) 마감' 또는 '상시채용'
- 상세: JSON-LD(JobPosting)의 jobLocation.address.streetAddress, validThrough, educationRequirements,
  experienceRequirements
- robots.txt는 검색(/Search/)과 상세(/Recruit/GI_Read/)를 막지 않는다.
화면의 class 이름은 자주 바뀌므로 쓰지 않고, 위 속성과 텍스트 규칙으로만 읽는다.
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Optional
from urllib.parse import quote

from filters import parse_deadline, parse_iso_deadline
from models import Job, now_iso

SEARCH_URL = "https://www.jobkorea.co.kr/Search/?stext={kw}&tabType=recruit&Page_No={page}"
DETAIL_URL = "https://www.jobkorea.co.kr/Recruit/GI_Read/{job_id}"
TITLE_SELECTOR = 'a[data-sentry-component="Title"]'

# 검색 결과 카드에서 (링크, 제목, 회사, 카드 텍스트 줄)을 꺼내는 스크립트
CARD_JS = r"""
return [...document.querySelectorAll('a[data-sentry-component="Title"]')].map(t => {
  // 카드 = 제목 링크를 하나만 품은 가장 큰 조상 (다음 공고가 섞이기 직전까지 올라간다)
  let c = t;
  while (c.parentElement && c.parentElement.querySelectorAll('a[data-sentry-component="Title"]').length === 1) c = c.parentElement;
  const anchors = [...c.querySelectorAll('a[href*="/Recruit/GI_Read/"]')];
  const ca = anchors.find(a => a !== t && !a.contains(t) && a.innerText.trim());
  const company = ca ? ((ca.querySelector('span') || ca).innerText.trim()) : '';
  return {href: t.href, title: t.innerText.trim(), company, lines: c.innerText.split('\n').map(s => s.trim()).filter(Boolean)};
});
"""

# 카드 텍스트 중 공고 정보가 아닌 줄
NOISE = {"스크랩", "•", "신입 지원 가능", "즉시 지원", "홈페이지 지원", "이메일 지원", "우편 지원", "방문 지원"}
_CAREER = re.compile(r"신입|경력")
BENEFIT_WORDS = ("보험", "연차", "휴가", "이벤트", "지원,", "식사")
_JOB_ID = re.compile(r"/Recruit/GI_Read/(\d+)")


def job_id_from_url(url: str) -> Optional[str]:
    m = _JOB_ID.search(url or "")
    return m.group(1) if m else None


def parse_card(raw: dict, keyword: str, field_name: str, today: date) -> Optional[Job]:
    """CARD_JS 결과 한 건 → Job. 공고 ID가 없으면 None."""
    job_id = job_id_from_url(raw.get("href", ""))
    if not job_id:
        return None
    title, company = raw.get("title", ""), raw.get("company", "")
    lines = raw.get("lines", [])
    if title in lines:  # 제목 앞의 배지('합격축하금 100만원', '신입 지원 가능' 등)는 버린다
        lines = lines[lines.index(title) + 1:]
    rest = [line for line in lines
            if line not in NOISE and line != title and not line.endswith("등록")
            and not (company and line.startswith(company))]

    deadline_raw = next((s for s in rest if "마감" in s or "상시" in s), "")
    career = next((s for s in rest if _CAREER.search(s) and len(s) <= 12), "")
    salary = next((s for s in rest if s.startswith("연봉") or "만원" in s), "")
    # 남은 줄 중 복리후생('4대보험, 반차제도, …')을 빼면 근무지, 직무 순서
    others = [s for s in rest if s not in (deadline_raw, career, salary)
              and not any(w in s for w in BENEFIT_WORDS)]
    location = others[0] if others else ""
    category = others[1] if len(others) > 1 else ""

    return Job(source="jobkorea", job_id=job_id, url=DETAIL_URL.format(job_id=job_id), title=title,
               company=company, location=location, career=career, category=category,
               deadline=parse_deadline(deadline_raw, today), deadline_raw=deadline_raw,
               field_name=field_name, keywords=[keyword], collected_at=now_iso())


def parse_jobposting(ld_texts: list[str]) -> dict:
    """상세 페이지 JSON-LD 중 JobPosting을 찾아 필요한 값만 돌려준다."""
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
    """JSON-LD 값 중 문자열만 쓴다. (경력·학력이 객체로 오는 경우도 있어 그대로 넣으면 DB·Excel 저장에서 오류)"""
    return value.strip() if isinstance(value, str) else ""


def apply_detail(job: Job, info: dict) -> None:
    """상세 정보로 빈 칸을 채우고 마감일시를 정확히 맞춘다."""
    if not info:
        return
    job.address = _text(info.get("address")) or job.address
    # 상시채용 공고의 validThrough는 '등록일+1년' 같은 임시 날짜라서 쓰지 않는다
    if isinstance(info.get("valid_through"), str) and info["valid_through"] and job.deadline_kind != "rolling":
        job.deadline = parse_iso_deadline(info["valid_through"]) or job.deadline
        m = re.search(r"T(\d{1,2}):(\d{2})", info["valid_through"])
        job.deadline_time = f"{int(m.group(1)):02d}:{m.group(2)}" if m else job.deadline_time
    job.education = _text(info.get("education")) or job.education
    job.career = job.career or _text(info.get("experience"))
    job.company = job.company or _text(info.get("company"))


# ---------------- Selenium으로 페이지 읽기 ----------------


def search(driver, keyword: str, field_name: str, today: date, pages: int = 2,
           interval: float = 1.5, timeout: float = 15, log=print, start: int = 1) -> tuple[list[Job], str]:
    """검색어 하나를 start 페이지부터 pages개 수집. (공고 목록, 상태) 상태: ok | last | timeout | error"""
    from scraper.common import run_search
    return run_search(driver, site="잡코리아", url_for=lambda p: SEARCH_URL.format(kw=quote(keyword), page=p),
                      ready_selector=TITLE_SELECTOR, card_js=CARD_JS,
                      parse=lambda r: parse_card(r, keyword, field_name, today), per_page=20,
                      keyword=keyword, pages=pages, interval=interval, timeout=timeout, log=log, start=start)


def fill_detail(driver, job: Job, interval: float = 1.0, timeout: float = 15) -> bool:
    """상세 페이지 JSON-LD로 주소·마감일시·학력을 채운다. 성공 여부를 돌려준다."""
    from scraper.common import LD_JS, run_detail
    return run_detail(driver, job, ready_selector='script[type="application/ld+json"]',
                      read=lambda d: parse_jobposting(d.execute_script(LD_JS) or []),
                      apply=apply_detail, interval=interval, timeout=timeout)
