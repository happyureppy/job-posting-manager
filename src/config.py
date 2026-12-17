"""경로·기본값 설정과 카카오 API 키 읽기·저장.

실행하면서 생기는 파일(api_key.txt, jobs.db, logs/)을 두는 데이터 폴더:
  - python으로 실행: job_manager/data
  - exe로 실행: %LOCALAPPDATA%\\job-manager  (exe를 옮기거나 새 버전으로 바꿔도 기록이 유지된다)
  - 환경변수 JOB_MANAGER_DATA가 있으면 그 폴더

카카오 API 키는 코드에 적지 않고 데이터 폴더의 api_key.txt에 둔다.
  - 프로그램 설정 탭에서 키를 입력하고 '설정 저장'을 누르거나
  - 메모장으로 api_key.txt를 열어 KAKAO_REST_API_KEY= 뒤에 붙여 넣는다.
읽는 순서: 환경변수 KAKAO_REST_API_KEY → api_key.txt
"""
import os
import sys
from pathlib import Path

APP_NAME = "job-manager"
APP_VERSION = "1.1.0"
FROZEN = bool(getattr(sys, "frozen", False))       # PyInstaller로 만든 exe에서 실행 중인지

SRC_DIR = Path(__file__).resolve().parent          # job_manager/src


def _data_dir() -> Path:
    override = os.getenv("JOB_MANAGER_DATA", "").strip()
    if override:
        return Path(override)
    if FROZEN:
        base = os.getenv("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    return SRC_DIR.parent / "data"


DATA_DIR = _data_dir()                             # 처음 저장할 때 만들어짐
_SHORT_DATA_PATH = not FROZEN and not os.getenv("JOB_MANAGER_DATA", "").strip()


def data_path_text(*parts: str) -> str:
    """안내 문구에 보일 데이터 폴더 경로. python 실행이면 'data\\…', exe면 전체 경로."""
    base = "data" if _SHORT_DATA_PATH else str(DATA_DIR)
    return "\\".join([base, *parts])

KEY_FILE = DATA_DIR / "api_key.txt"
KEY_NAME = "KAKAO_REST_API_KEY"
KEY_TEMPLATE = """# 카카오 REST API 키 입력 파일
# 1) https://developers.kakao.com 로그인 → 내 애플리케이션 → 앱 선택 → 카카오맵 '사용 설정' ON
# 2) [앱] > [플랫폼 키] > [REST API 키] 값을 복사
# 3) 아래 줄의 = 뒤에 붙여 넣고 저장 (따옴표·공백 없이). 프로그램 설정 탭에서 입력해도 됩니다.
KAKAO_REST_API_KEY={key}
"""


def read_key_file(path: Path) -> str:
    """api_key.txt에서 키를 읽는다. 파일이 없거나 읽을 수 없으면 빈 값.
    메모장에서 ANSI(cp949)로 저장한 파일도 읽는다."""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return ""
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return read_key_file_text(raw.decode(encoding))
        except UnicodeDecodeError:
            continue
    return read_key_file_text(raw.decode("utf-8", errors="ignore"))


def read_key_file_text(text: str) -> str:
    """빈 줄·# 줄은 건너뛰고, 'KAKAO_REST_API_KEY=값' 또는 키만 적힌 줄을 찾는다."""
    for line in text.lstrip("\ufeff").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            name, value = line.split("=", 1)
            if name.strip() == KEY_NAME:
                return value.strip().strip('"').strip("'")
        elif len(line) >= 20 and " " not in line:  # 키만 붙여 넣은 경우
            return line
    return ""


def load_kakao_key() -> str:
    """환경변수가 있으면 그 값, 없으면 api_key.txt의 값."""
    return os.getenv(KEY_NAME, "").strip() or read_key_file(KEY_FILE)


def save_kakao_key(key: str, path: Path | None = None) -> None:
    """키를 api_key.txt에 저장하고 바로 적용한다 (빈 값이면 키 삭제). path를 주면 그 파일에만 쓴다."""
    global KAKAO_REST_API_KEY
    key = key.strip().strip('"').strip("'")
    target = Path(path or KEY_FILE)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(KEY_TEMPLATE.format(key=key), encoding="utf-8")
    if path is None:
        KAKAO_REST_API_KEY = key


def ensure_key_file() -> None:
    """처음 실행할 때 빈 api_key.txt를 만들어 둔다."""
    if not KEY_FILE.exists():
        KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        KEY_FILE.write_text(KEY_TEMPLATE.format(key=""), encoding="utf-8")


KAKAO_REST_API_KEY = load_kakao_key()

DB_PATH = DATA_DIR / "jobs.db"
LOG_DIR = DATA_DIR / "logs"
API_USAGE_PATH = LOG_DIR / "api_usage.json"

# ---- 수집 (검색어·수집 건수는 설정 탭에서 바꾼다) ----
DEFAULT_KEYWORDS: list[str] = []   # 처음 실행할 때의 검색어: 비움
TARGET_COUNT = 50                  # 조건에 맞는 공고가 이만큼 모이면 수집을 멈춘다
TARGET_COUNT_MIN, TARGET_COUNT_MAX = 10, 250   # 설정 탭에서 고를 수 있는 수집 건수 범위
MAX_PAGES_PER_KEYWORD = 10         # 건수가 덜 모여도 검색어 하나당 이 페이지까지만 넘긴다
REQUEST_INTERVAL_SEC = 1.5         # 페이지 요청 사이 대기
PAGE_TIMEOUT_SEC = 15              # 페이지 요소를 기다리는 최대 시간

# ---- 카카오 API (대중교통은 하루 무료 1,000건 → 여유를 두고 900건에서 멈춤) ----
TRANSIT_DAILY_LIMIT = 900
API_TIMEOUT_SEC = 5

# ---- 블라인드 평점 ('평점 조회' 버튼으로 따로 조회할 때 Chrome 창을 숨기려면 True) ----
BLIND_HEADLESS = False
BLIND_INTERVAL_SEC = 1.0
