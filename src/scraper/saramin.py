"""사람인 공개 채용검색 수집.

페이지 구조
- 검색 결과: 페이지당 40건. 카드 div.item_recruit[value=<공고번호>]
    .job_tit a[title]           공고명
    .corp_name a                회사명
    .job_date .date             '~ 11/30(월)', '채용시', '상시채용', '오늘마감'
    .job_condition > span       [근무지, 경력, 학력, 고용형태, (연봉)]
    .job_sector                 직무 키워드 '임베디드, C언어 … 외 수정일 26/11/05'
- 상세: 한 화면에 다른 공고가 이어 붙으므로 section.jview-<순번>-<공고번호> 안에서만 읽는다.
    .jv_location[data-address][data-latitude][data-longitude]   근무지 주소와 좌표
    .info_period                 '시작일 2026.11.16 00:00 마감일 2026.11.30 23:59'
    .jv_summary dl               '학력 대졸(4년제) 이상' 등
- robots.txt는 검색(/zf_user/search/)과 상세(/zf_user/jobs/relay/view)를 막지 않는다.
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
CARD_SELECTOR = "div.item_recruit"
PER_PAGE = 40

# 검색 결과 카드 → {id, title, company, date, cond, sector}
CARD_JS = r"""
return [...document.querySelectorAll('div.item_recruit')].map(e => ({
  id: e.getAttribute('value') || '',
  title: (e.querySelector('.job_tit a') || {}).title || '',
  company: ((e.querySelector('.corp_name a') || {}).textContent || '').trim(),
  date: ((e.querySelector('.job_date .date') || {}).textContent || '').trim(),
  cond: [...e.querySelectorAll('.job_condition > span')].map(s => s.textContent.replace(/\s+/g, ' ').trim()),
  sector: ((e.querySelector('.job_sector') || {}).textContent || '').replace(/\s+/g, ' ').trim(),
}));
"""

# 상세 페이지에서 이 공고(rec_idx) 구역만 골라 {found, address, lat, lng, period, summary}
DETAIL_JS = r"""
const rec = arguments[0];
const all = [...document.querySelectorAll('section.jview')];
// 이 공고 번호가 붙은 구역. 못 찾으면 구역이 하나뿐일 때만 그것을 쓴다 (다른 공고 정보를 읽지 않도록)
const sec = all.find(s => s.className.split(/\s+/).some(c => c.endsWith('-' + rec))) || (all.length === 1 ? all[0] : null);
if (!sec) return {found: false};
const loc = sec.querySelector('.jv_location');
return {
  found: true,
  address: loc ? (loc.getAttribute('data-address') || '') : '',
  lat: loc ? (loc.getAttribute('data-latitude') || '') : '',
  lng: loc ? (loc.getAttribute('data-longitude') || '') : '',
  period: ((sec.querySelector('.info_period') || {}).innerText || '').replace(/\s+/g, ' ').trim(),
  summary: [...sec.querySelectorAll('.jv_summary dl')].map(d => d.innerText.replace(/\s+/g, ' ').trim()),
};
"""

_SECTOR_TAIL = re.compile(r"\s*외?\s*(수정일|등록일)\s*\d{2}/\d{2}/\d{2}\s*$")
_END = re.compile(r"마감일\s*(20\d{2})\.(\d{1,2})\.(\d{1,2})(?:\s+(\d{1,2}):(\d{2}))?")


def parse_card(raw: dict, keyword: str, field_name: str, today: date) -> Optional[Job]:
    """CARD_JS 결과 한 건 → Job. 공고 번호가 없으면 None."""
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
    """DETAIL_JS 결과 → {address, geo, deadline, time, education} 중 읽은 값만."""
    out: dict = {}
    if not info:
        return out
    addr = re.sub(r"^\(\d{5}\)\s*", "", (info.get("address") or "").strip())   # '(13493) ' 우편번호 제거
    if addr:
        out["address"] = addr
    try:
        lat, lng = float(info.get("lat") or ""), float(info.get("lng") or "")
        if 33 < lat < 39 and 124 < lng < 132:  # 국내 좌표만 믿는다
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


def apply_detail(job: Job, parsed: dict) -> None:
    """상세 정보로 빈 칸을 채운다. 사람인이 준 좌표가 있으면 카카오 주소 검색 없이 그대로 쓴다."""
    job.address = parsed.get("address") or job.address
    if parsed.get("geo"):
        job.geo = parsed["geo"]
    if job.deadline_kind != "rolling" and parsed.get("deadline"):
        job.deadline = parsed["deadline"]
        job.deadline_time = parsed.get("time", job.deadline_time)
    job.education = parsed.get("education") or job.education


# ---------------- Selenium으로 페이지 읽기 ----------------

def search(driver, keyword: str, field_name: str, today: date, pages: int = 1,
           interval: float = 1.5, timeout: float = 15, log=print, start: int = 1) -> tuple[list[Job], str]:
    """검색어 하나를 start 페이지부터 pages개 수집. (공고 목록, 상태) 상태: ok | last | timeout | error"""
    from scraper.common import run_search
    return run_search(driver, site="사람인", url_for=lambda p: SEARCH_URL.format(kw=quote(keyword), page=p),
                      ready_selector=CARD_SELECTOR, card_js=CARD_JS,
                      parse=lambda r: parse_card(r, keyword, field_name, today), per_page=PER_PAGE,
                      keyword=keyword, pages=pages, interval=interval, timeout=timeout, log=log, start=start)


def fill_detail(driver, job: Job, interval: float = 1.0, timeout: float = 15) -> bool:
    """상세 페이지로 주소·좌표·마감일시·학력을 채운다. 성공 여부를 돌려준다."""
    from scraper.common import run_detail
    return run_detail(driver, job, ready_selector="section.jview .info_period",
                      read=lambda d: parse_detail(d.execute_script(DETAIL_JS, job.job_id) or {}),
                      apply=apply_detail, interval=interval, timeout=timeout)
