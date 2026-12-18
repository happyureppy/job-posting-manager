"""프로그램 시작점.

  python src/main.py              화면 실행
  python src/main.py --version    버전 출력
  python src/main.py --selftest   필요한 모듈·데이터 폴더·지도 파일 점검 (exe 빌드 확인용)
"""
import os
import sys


def selftest() -> list[str]:
    """실행에 필요한 것들을 점검해 문제 목록을 돌려준다. 비어 있으면 정상.
    JOB_MANAGER_SELFTEST_CHROME=1이면 창 없는 Chrome을 실제로 띄워 본다.
    """
    problems = []
    import importlib
    import config
    names = ["config", "models", "filters", "storage", "export", "commute", "kakao_api", "errlog",
             "pipeline", "scraper.driver", "scraper.common", "scraper.jobkorea", "scraper.saramin", "scraper.incruit", "scraper.catch",
             "scraper.jobplanet", "controller",
             "PySide6.QtWidgets", "qtui.theme", "qtui.dialogs", "qtui.table", "qtui.pages", "qtui.window",
             "selenium.webdriver", "openpyxl", "requests", "dateutil.relativedelta", "sqlite3"]
    names += ["selenium.webdriver.chrome.webdriver", "selenium.webdriver.chrome.options",
              "selenium.webdriver.chrome.service", "selenium.webdriver.common.by",
              "selenium.webdriver.support.ui", "selenium.common.exceptions"]
    for name in names:
        try:
            importlib.import_module(name)
        except Exception as e:
            problems.append(f"import {name}: {e!r}")
    try:
        from selenium import webdriver
        _ = (webdriver.Chrome, webdriver.ChromeOptions)
    except Exception as e:
        problems.append(f"selenium webdriver.Chrome: {e!r}")
    if os.getenv("JOB_MANAGER_SELFTEST_CHROME"):
        try:
            from scraper.driver import make_driver
            driver = make_driver(headless=True)
            try:
                driver.get("data:text/html,<title>selftest-ok</title>")
                if driver.title != "selftest-ok":
                    problems.append(f"Chrome 페이지 읽기 실패: {driver.title!r}")
            finally:
                driver.quit()
        except Exception as e:
            problems.append(f"Chrome 실행 실패: {e!r}")
    try:
        from pathlib import Path
        import selenium
        base = Path(selenium.__file__).parent / "webdriver" / "common"
        exe = "windows/selenium-manager.exe" if sys.platform == "win32" else (
            "macos/selenium-manager" if sys.platform == "darwin" else "linux/selenium-manager")
        if not (base / exe).exists():
            problems.append(f"selenium-manager 없음: {base / exe}")
    except Exception as e:
        problems.append(f"selenium-manager 확인 실패: {e!r}")
    try:
        import config
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        probe = config.DATA_DIR / ".selftest"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except Exception as e:
        problems.append(f"데이터 폴더 쓰기 실패: {e!r}")
    try:
        from qtui.region_map import MAP_FILE
        if not MAP_FILE.exists():
            problems.append(f"지도 데이터 없음: {MAP_FILE}")
        from PySide6.QtGui import QImageReader
        if not QImageReader(str(MAP_FILE.with_name("job_manager.ico"))).canRead():
            problems.append("프로그램 아이콘을 읽을 수 없습니다.")
    except Exception as e:
        problems.append(f"지도 데이터 확인 실패: {e!r}")
    return problems


def main(argv: list[str]) -> int:
    if "--version" in argv:
        import config
        print(config.APP_VERSION)
        return 0
    if "--selftest" in argv:
        import config
        problems = selftest()
        report = "\n".join([f"version {config.APP_VERSION}", f"frozen {config.FROZEN}",
                            f"data {config.DATA_DIR}", *(problems or ["OK"])])
        i = argv.index("--selftest")
        if i + 1 < len(argv):
            with open(argv[i + 1], "w", encoding="utf-8") as f:
                f.write(report + "\n")
        else:
            print(report)
        return 1 if problems else 0
    from qtui.window import main as run_app
    run_app()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
