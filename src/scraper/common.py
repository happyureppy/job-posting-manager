"""사이트 공통의 검색·상세 받기. 한 페이지·한 공고에서 오류가 나도 전체 수집은 멈추지 않는다.

run_search는 페이지를 열어 화면에서 읽고(잡코리아 검색), 나머지는 그 사이트의 robots.txt를 연 상태에서
fetch로 HTML·JSON만 받아 FETCH_JS 안의 규칙으로 필요한 값만 꺼낸다 (광고·이미지를 내려받지 않음).
Chrome 세션이 끊긴 오류는 다시 던져서 pipeline이 새 창으로 이어가게 한다.
"""
from __future__ import annotations

import time
from typing import Callable

from errlog import is_dead_session, log_exception, short
from models import Job


def _parse_cards(raw, parse, label: str, log) -> list[Job]:
    """잘못된 카드 하나 때문에 같은 페이지의 유효한 공고까지 버리지 않는다."""
    jobs = []
    for item in raw:
        try:
            job = parse(item)
        except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
            log(f"{label} 공고 한 건 건너뜀 ({short(exc)})")
            continue
        if job is not None:
            jobs.append(job)
    return jobs


def run_search(driver, *, site: str, url: str, ready_selector: str, card_js: str,
               parse: Callable[[dict], Job | None], per_page: int, keyword: str, page: int,
               timeout: float, log=print) -> tuple[list[Job], str]:
    """검색 결과 한 페이지를 열어 card_js로 읽는다. 상태: ok | last(마지막 페이지) | timeout | error"""
    from selenium.common.exceptions import TimeoutException, WebDriverException
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait

    from scraper.driver import safe_get

    try:
        safe_get(driver, url)
        WebDriverWait(driver, timeout).until(
            lambda d: d.find_elements(By.CSS_SELECTOR, ready_selector) or "검색결과가 없습니다" in d.page_source)
        raw = driver.execute_script(card_js) or []
    except TimeoutException:
        log(f"[{site}·{keyword}] {page}페이지 로딩 시간 초과 → 다음 검색어로")
        return [], "timeout"
    except WebDriverException as e:
        if is_dead_session(e):
            raise
        log_exception(f"{site} 검색 '{keyword}' {page}페이지", e)
        log(f"[{site}·{keyword}] {page}페이지 오류({short(e)}) → 다음 검색어로")
        return [], "error"
    jobs = _parse_cards(raw, parse, site, log)
    if raw and not jobs:
        return [], "error"
    return jobs, ("last" if len(raw) < per_page else "ok")


FETCH_JS = r"""
const urls = arguments[0], gap = arguments[1], kind = arguments[2], perMs = arguments[3];
const done = arguments[arguments.length - 1];
const T = e => (e ? e.textContent : '').replace(/\s+/g, ' ').trim();
const html = t => new DOMParser().parseFromString(t, 'text/html');
// 종류별로 받은 글(t)에서 필요한 값만 꺼낸다 (페이지 전체를 Python으로 넘기지 않도록)
const parsers = {
  text: t => t,
  json: t => JSON.parse(t),
  ld: t => [...t.matchAll(/<script[^>]*application\/ld\+json[^>]*>([\s\S]*?)<\/script>/gi)].map(m => m[1]),
  incruit_cards: t => [...html(t).querySelectorAll('ul.c_row[jobno]')].map(e => ({
    id: e.getAttribute('jobno') || '',
    title: T(e.querySelector('.cell_mid .cl_top a')),
    company: T(e.querySelector('.cell_first .cpname')),
    cond: [...e.querySelectorAll('.cell_mid .cl_md span')].map(T),
    sector: T(e.querySelector('.cell_mid .cl_btm')),
    date: T(e.querySelector('.cell_last .cl_btm')),
  })),
  saramin_cards: t => [...html(t).querySelectorAll('div.item_recruit')].map(e => ({
    id: e.getAttribute('value') || '',
    title: (e.querySelector('.job_tit a') || {}).title || '',
    company: T(e.querySelector('.corp_name a')),
    date: T(e.querySelector('.job_date .date')),
    cond: [...e.querySelectorAll('.job_condition > span')].map(T),
    sector: T(e.querySelector('.job_sector')),
  })),
  saramin_detail: (t, url) => {
    const rec = (/rec_idx=(\d+)/.exec(url) || [])[1] || '';
    const all = [...html(t).querySelectorAll('section.jview')];
    const sec = all.find(s => s.className.split(/\s+/).some(c => c.endsWith('-' + rec))) || (all.length === 1 ? all[0] : null);
    if (!sec) return {found: false};
    const loc = sec.querySelector('.jv_location');
    return {
      found: true,
      address: loc ? (loc.getAttribute('data-address') || '') : '',
      lat: loc ? (loc.getAttribute('data-latitude') || '') : '',
      lng: loc ? (loc.getAttribute('data-longitude') || '') : '',
      period: T(sec.querySelector('.info_period')),
      summary: [...sec.querySelectorAll('.jv_summary dl')].map(T),
    };
  },
  jp_sitemap: t => {
    const seen = new Map();
    for (const m of t.matchAll(/\/companies\/(\d+)\/(landing|reviews)\/([^<]*)</g)) {
      let row = seen.get(m[1]);
      if (!row) {
        let name = m[3];
        try { name = decodeURIComponent(name); } catch (e) {}
        row = [m[1], name, 0];
        seen.set(m[1], row);
      }
      if (m[2] === 'reviews') row[2] = 1;
    }
    return [...seen.values()];
  },
};
// 앞부분만 읽고 끊는 종류 (본문 수백 KB를 받지 않는다)
const headOnly = {og_title: t => { const m = /<meta property="og:title" content="([^"]*)"/.exec(t); return m ? m[1] : ''; }};
(async () => {
  const out = [];
  for (let i = 0; i < urls.length; i++) {
    if (i && gap) await new Promise(r => setTimeout(r, gap));
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), perMs);
    try {
      const r = await fetch(urls[i], {credentials: 'include', signal: ctrl.signal});
      const m = /charset=([\w-]+)/i.exec(r.headers.get('content-type') || '');
      let dec;
      try { dec = new TextDecoder((m ? m[1] : 'utf-8').toLowerCase()); } catch (e) { dec = new TextDecoder('utf-8'); }
      if (!r.ok) { out.push({status: r.status}); continue; }
      let text = '';
      if (headOnly[kind] && r.body) {
        const reader = r.body.getReader();
        while (true) {
          const part = await reader.read();
          if (part.done) break;
          text += dec.decode(part.value, {stream: true});
          if (text.includes('</head>') || /og:title" content="[^"]*"/.test(text)) { reader.cancel().catch(() => {}); break; }
        }
        out.push({status: r.status, value: headOnly[kind](text)});
      } else {
        text = dec.decode(await r.arrayBuffer());
        out.push({status: r.status, value: parsers[kind](text, urls[i])});
      }
    } catch (e) {
      out.push({status: 0, error: String(e).slice(0, 200)});
    } finally {
      clearTimeout(timer);
    }
  }
  done(out);
})();
"""


def _driver_error():
    """Selenium 오류 종류 (selenium 없이 도는 단위 테스트에서는 Exception)."""
    try:
        from selenium.common.exceptions import WebDriverException
        return WebDriverException
    except ImportError:
        return Exception


def ensure_origin(driver, origin: str) -> None:
    """지금 열린 페이지가 origin이 아니면 그 사이트의 robots.txt를 연다 (fetch가 같은 사이트 요청이 되도록)."""
    current = driver.current_url or ""
    if current == origin or current.startswith(origin + "/"):
        return
    try:
        from scraper.driver import safe_get
    except ImportError:
        driver.get(origin + "/robots.txt")
    else:
        safe_get(driver, origin + "/robots.txt")


def fetch_many(driver, origin: str, urls: list[str], kind: str, *, gap: float = 0.3,
               timeout: float = 15) -> list[dict]:
    """urls를 차례로 받아 kind 규칙으로 읽은 결과 목록. 항목: {status, value} 또는 {status, error}."""
    if not urls:
        return []
    ensure_origin(driver, origin)
    driver.set_script_timeout(len(urls) * (timeout + gap) + 10)
    return driver.execute_async_script(FETCH_JS, urls, int(gap * 1000), kind, int(timeout * 1000)) or []


def run_fetch_search(driver, *, site: str, origin: str, url: str, kind: str, parse: Callable,
                     items: Callable[[object], list], per_page: int, keyword: str, page: int,
                     timeout: float, log=print, is_last: Callable[[object, int], bool] | None = None
                     ) -> tuple[list[Job], str]:
    """검색 결과 한 페이지를 fetch로 받아 Job 목록으로. 상태: ok | last | timeout | error"""
    WebDriverException = _driver_error()
    try:
        results = fetch_many(driver, origin, [url], kind, gap=0, timeout=timeout)
        res = results[0] if results else {"error": "빈 응답"}
    except WebDriverException as e:
        if is_dead_session(e):
            raise
        log_exception(f"{site} 검색 '{keyword}' {page}페이지", e)
        log(f"[{site}·{keyword}] {page}페이지 오류({short(e)}) → 다음 검색어로")
        return [], "error"
    if "value" not in res:
        reason = res.get("error") or f"HTTP {res.get('status')}"
        status = "timeout" if "abort" in reason.lower() else "error"
        log(f"[{site}·{keyword}] {page}페이지를 받지 못했습니다({reason[:60]}) → 다음 검색어로")
        return [], status
    raw = items(res["value"]) or []
    jobs = _parse_cards(raw, parse, site, log)
    if raw and not jobs:
        return [], "error"
    last = len(raw) < per_page or (is_last is not None and is_last(res["value"], page))
    return jobs, ("last" if last else "ok")


def run_fetch_details(driver, jobs: list[Job], *, origin: str, url_of: Callable[[Job], str], kind: str,
                      apply: Callable[[Job, object], bool], gap: float, timeout: float,
                      batch: int = 10, stop: Callable[[], bool] = lambda: False) -> int:
    """상세를 batch건씩 묶어 받고 apply(job, 값)로 반영한다. 반영에 성공한 건수."""
    WebDriverException = _driver_error()
    ok = 0
    for i in range(0, len(jobs), batch):
        if stop():
            break
        chunk = jobs[i:i + batch]
        try:
            results = fetch_many(driver, origin, [url_of(j) for j in chunk], kind, gap=gap, timeout=timeout)
        except WebDriverException as e:
            if is_dead_session(e):
                raise
            log_exception(f"상세 {origin}", e)
            continue
        for job, res in zip(chunk, results):
            if "value" in res:
                try:
                    ok += bool(apply(job, res["value"]))
                except Exception as e:
                    log_exception(f"상세 반영 {job.url}", e)
        if i + batch < len(jobs) and not stop():
            time.sleep(gap)
    return ok
