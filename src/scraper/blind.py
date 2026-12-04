"""블라인드 공개 기업 평점·리뷰 수.

- 기업 페이지(/kr/company/<기업명>)의 JSON-LD EmployerAggregateRating에서
  ratingValue(문자열), ratingCount, itemReviewed.sameAs(홈페이지)를 읽는다. 리뷰 본문은 수집하지 않는다.
- robots.txt가 검색(/kr/search/)을 막으므로 검색 없이 기업명으로 기업 페이지를 바로 연다.
- 채용 사이트 회사명과 블라인드 기업명이 다를 수 있다(예: 신세계I&C ↔ 신세계아이앤씨).
  이름이 안 맞으면 no_match로 두고, 사용자가 설정의 '블라인드 기업명 별칭'으로 이어준다.
"""
from __future__ import annotations

import json
import time
from typing import Optional
from urllib.parse import quote

from commute import clean_company
from models import Company, now_iso

COMPANY_URL = "https://www.teamblind.com/kr/company/{name}"


def company_url(name: str) -> str:
    """'㈜앤서레이' → https://www.teamblind.com/kr/company/%EC%95%A4..."""
    return COMPANY_URL.format(name=quote(clean_company(name).replace(" ", ""), safe=""))


def parse_rating(ld_texts: list[str]) -> Optional[dict]:
    """JSON-LD에서 EmployerAggregateRating을 찾아 {rating, count, name, homepage}."""
    for text in ld_texts:
        try:
            data = json.loads(text)
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict) and item.get("@type") == "EmployerAggregateRating":
                reviewed = item.get("itemReviewed") or {}
                try:
                    rating = float(item.get("ratingValue"))
                except (TypeError, ValueError):
                    rating = None
                count = str(item.get("ratingCount", "")).replace(",", "").strip()
                return {"rating": rating, "count": int(count) if count.isdigit() else None,
                        "name": reviewed.get("name", ""), "homepage": reviewed.get("sameAs", "")}
    return None


def read_rating(driver, company: str, alias: Optional[str] = None, timeout: float = 10,
                interval: float = 1.0) -> Company:
    """기업 페이지에서 평점을 읽는다. 실패해도 예외 대신 상태를 담아 돌려준다.
    (Chrome 창이 닫힌 경우만 예외를 다시 던져 수집 흐름이 새 창으로 이어가게 한다)"""
    from selenium.common.exceptions import TimeoutException, WebDriverException
    from selenium.webdriver.support.ui import WebDriverWait

    from errlog import is_dead_session, log_exception
    from scraper.common import LD_JS
    from scraper.driver import safe_get

    url = company_url(alias or company)
    result = Company(name=company, blind_url=url)
    try:
        safe_get(driver, url)
        WebDriverWait(driver, timeout).until(
            lambda d: d.execute_script("return document.readyState") in ("interactive", "complete"))
        texts = driver.execute_script(LD_JS)
        title = driver.title or ""
    except TimeoutException:
        result.rating_status = "failed"
        return result
    except WebDriverException as e:
        if is_dead_session(e):
            raise
        log_exception(f"블라인드 {company}", e)
        result.rating_status = "failed"
        return result
    finally:
        time.sleep(interval)

    info = parse_rating(texts or [])
    if info is None:
        result.rating_status = "no_review" if "기업정보" in title else "no_match"
        return result
    if info["rating"] is None or not info["count"]:
        result.rating_status = "no_review"
        return result
    result.rating, result.review_count = info["rating"], info["count"]
    result.rating_status, result.rating_at = "ok", now_iso()
    return result
