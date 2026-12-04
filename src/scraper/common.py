"""두 사이트 공통의 검색·상세 반복. 한 페이지·한 공고에서 오류가 나도 전체 수집은 멈추지 않는다.

- 로딩 시간 초과: 그 검색어의 남은 페이지를 건너뛰고 다음 검색어로
- 그 밖의 Selenium 오류: logs/error_*.log에 기록하고 건너뜀
- Chrome 창이 닫히는 등 세션이 끊긴 오류: 다시 던져서 pipeline이 새 창으로 이어가게 함
"""
from __future__ import annotations

import time
from typing import Callable

from errlog import is_dead_session, log_exception, short
from models import Job

# 페이지의 JSON-LD(<script type="application/ld+json">) 내용을 모두 꺼내는 스크립트
LD_JS = "return [...document.querySelectorAll('script[type=\"application/ld+json\"]')].map(s => s.textContent);"


def run_search(driver, *, site: str, url_for: Callable[[int], str], ready_selector: str, card_js: str,
               parse: Callable[[dict], Job | None], per_page: int, keyword: str, pages: int,
               interval: float, timeout: float, log=print, start: int = 1) -> tuple[list[Job], str]:
    """start 페이지부터 pages개 페이지를 가져온다. 상태: ok | last(마지막 페이지에 도달) | timeout | error"""
    from selenium.common.exceptions import TimeoutException, WebDriverException
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait

    from scraper.driver import safe_get

    jobs: list[Job] = []
    status = "ok"
    for page in range(start, start + pages):
        try:
            safe_get(driver, url_for(page))
            WebDriverWait(driver, timeout).until(
                lambda d: d.find_elements(By.CSS_SELECTOR, ready_selector) or "검색결과가 없습니다" in d.page_source)
            raw = driver.execute_script(card_js) or []
        except TimeoutException:
            status = "timeout"
            log(f"[{site}·{keyword}] {page}페이지 로딩 시간 초과 → 다음 검색어로")
            break
        except WebDriverException as e:
            if is_dead_session(e):
                raise
            log_exception(f"{site} 검색 '{keyword}' {page}페이지", e)
            status = "error"
            log(f"[{site}·{keyword}] {page}페이지 오류({short(e)}) → 다음 검색어로")
            break
        jobs.extend(j for j in (parse(r) for r in raw) if j)
        if len(raw) < per_page:
            status = "last"
            break
        time.sleep(interval)
    return jobs, status


def run_detail(driver, job: Job, *, ready_selector: str, read: Callable, apply: Callable[[Job, dict], None],
               interval: float, timeout: float) -> bool:
    """상세 페이지를 열어 read(driver)로 읽고 apply(job, info)로 반영한다. 읽은 값이 있으면 True."""
    from selenium.common.exceptions import TimeoutException, WebDriverException
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait

    from scraper.driver import safe_get

    try:
        safe_get(driver, job.url)
        WebDriverWait(driver, timeout).until(lambda d: d.find_elements(By.CSS_SELECTOR, ready_selector))
        info = read(driver)
    except TimeoutException:
        return False
    except WebDriverException as e:
        if is_dead_session(e):
            raise
        log_exception(f"상세 {job.url}", e)
        return False
    apply(job, info)
    time.sleep(interval)
    return bool(info)

