"""Chrome WebDriver 만들기와 안전한 페이지 이동 (드라이버는 Selenium Manager가 자동으로 맞춘다)."""
from __future__ import annotations

from selenium import webdriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.chrome.options import Options

PAGE_LOAD_TIMEOUT_SEC = 25


def make_driver(headless: bool = False) -> webdriver.Chrome:
    """수집용 Chrome. 본문(DOM)이 준비되면 바로 진행해 광고·이미지를 기다리지 않는다."""
    opts = Options()
    opts.page_load_strategy = "eager"
    if headless:
        opts.add_argument("--headless=new")
    opts.add_argument("--window-size=1280,900")
    opts.add_argument("--lang=ko-KR")
    opts.add_experimental_option("excludeSwitches", ["enable-logging"])
    driver = webdriver.Chrome(options=opts)
    driver.set_page_load_timeout(PAGE_LOAD_TIMEOUT_SEC)
    if headless:
        try:
            ua = driver.execute_script("return navigator.userAgent").replace("HeadlessChrome", "Chrome")
            driver.execute_cdp_cmd("Network.setUserAgentOverride", {"userAgent": ua, "acceptLanguage": "ko-KR"})
        except Exception:
            pass
    return driver


def safe_get(driver, url: str) -> bool:
    """페이지 이동. 로딩이 늦어 시간 초과가 나면 멈추고 이미 받은 내용으로 진행한다. 제때 열렸으면 True."""
    try:
        driver.get(url)
        return True
    except TimeoutException:
        try:
            driver.execute_script("window.stop();")
        except Exception:
            pass
        return False
