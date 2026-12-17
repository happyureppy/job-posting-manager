"""프로그램 실행: job_manager 폴더에서  python src/main.py  (또는 실행가이드.ipynb의 4단계)

exe(PyInstaller)로 만들었을 때도 이 파일이 시작점이다.
  --tk                 예전 tkinter 화면으로 실행 (PySide6가 없을 때도 자동으로 tkinter 화면)
  --version            버전을 출력하고 끝낸다
  --selftest [파일]    화면을 띄우지 않고 모듈·라이브러리·데이터 폴더를 점검한다 (빌드 확인용).
                       결과를 파일에 쓰고, 문제가 없으면 종료 코드 0
"""
import os
import sys


def selftest() -> list[str]:
    """필요한 것들이 exe 안에 다 들어 있는지 확인한다. 문제 목록을 돌려준다 (비면 정상)."""
    problems = []
    import importlib
    import config
    names = ["config", "models", "filters", "storage", "export", "commute", "kakao_api", "errlog",
             "pipeline", "scraper.driver", "scraper.common", "scraper.jobkorea", "scraper.saramin",
             "scraper.blind", "gui.controller",
             "PySide6.QtWidgets", "qtui.theme", "qtui.dialogs", "qtui.table", "qtui.pages", "qtui.window",
             "selenium.webdriver", "openpyxl", "requests", "dateutil.relativedelta", "sqlite3"]
    # selenium은 webdriver.Chrome 등을 쓸 때 불러오므로(지연 import) 실제로 쓰는 모듈을 직접 확인한다
    names += ["selenium.webdriver.chrome.webdriver", "selenium.webdriver.chrome.options",
              "selenium.webdriver.chrome.service", "selenium.webdriver.common.by",
              "selenium.webdriver.support.ui", "selenium.common.exceptions"]
    if not config.FROZEN:   # exe에는 Qt 화면만 넣는다 (tkinter 화면은 python 실행용)
        names += ["tkinter", "gui.widgets", "gui.tabs", "gui.app"]
    for name in names:
        try:
            importlib.import_module(name)
        except Exception as e:  # noqa: BLE001 - 점검 결과로 모은다
            problems.append(f"import {name}: {e!r}")
    try:  # 수집 코드가 쓰는 이름들이 실제로 불러와지는지
        from selenium import webdriver
        _ = (webdriver.Chrome, webdriver.ChromeOptions)
    except Exception as e:  # noqa: BLE001
        problems.append(f"selenium webdriver.Chrome: {e!r}")
    if os.getenv("JOB_MANAGER_SELFTEST_CHROME"):   # 빌드 서버: Chrome을 실제로 띄워 본다 (창 없이)
        try:
            from scraper.driver import make_driver
            driver = make_driver(headless=True)
            try:
                driver.get("data:text/html,<title>selftest-ok</title>")
                if driver.title != "selftest-ok":
                    problems.append(f"Chrome 페이지 읽기 실패: {driver.title!r}")
            finally:
                driver.quit()
        except Exception as e:  # noqa: BLE001
            problems.append(f"Chrome 실행 실패: {e!r}")
    try:  # Chrome 드라이버를 자동으로 받아 주는 selenium-manager가 함께 들어 있어야 한다
        from pathlib import Path
        import selenium
        base = Path(selenium.__file__).parent / "webdriver" / "common"
        exe = "windows/selenium-manager.exe" if sys.platform == "win32" else (
            "macos/selenium-manager" if sys.platform == "darwin" else "linux/selenium-manager")
        if not (base / exe).exists():
            problems.append(f"selenium-manager 없음: {base / exe}")
    except Exception as e:  # noqa: BLE001
        problems.append(f"selenium-manager 확인 실패: {e!r}")
    try:  # 데이터 폴더에 쓸 수 있는지 (실제 DB는 건드리지 않는다)
        import config
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        probe = config.DATA_DIR / ".selftest"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except Exception as e:  # noqa: BLE001
        problems.append(f"데이터 폴더 쓰기 실패: {e!r}")
    try:  # 지역 선택 지도 데이터
        from qtui.region_map import MAP_FILE
        if not MAP_FILE.exists():
            problems.append(f"지도 데이터 없음: {MAP_FILE}")
    except Exception as e:  # noqa: BLE001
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
        if i + 1 < len(argv):          # windowed exe는 콘솔 출력이 없어서 파일로 남긴다
            with open(argv[i + 1], "w", encoding="utf-8") as f:
                f.write(report + "\n")
        else:
            print(report)
        return 1 if problems else 0
    if "--tk" not in argv:
        try:
            from qtui.window import main as run_qt
        except ImportError:      # PySide6가 설치되지 않았으면 tkinter 화면
            run_qt = None
        if run_qt:
            run_qt()
            return 0
    from gui.app import main as run_app
    run_app()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
