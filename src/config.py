"""경로·기본값과 카카오 API 키 읽기·저장.

데이터 폴더(api_key.txt, jobs.db, logs/, 잡플래닛 회사 목록):
  python 실행 → <프로젝트>/data, exe 실행 → %LOCALAPPDATA%\\job-manager, 환경변수 JOB_MANAGER_DATA가 있으면 그 폴더.
키는 환경변수 KAKAO_REST_API_KEY → api_key.txt 순서로 읽고, 코드·DB·로그에는 남기지 않는다.
"""
import os
import sys
from pathlib import Path

APP_NAME = "job-manager"
APP_VERSION = "1.2.1"
FROZEN = bool(getattr(sys, "frozen", False))

SRC_DIR = Path(__file__).resolve().parent


def _data_dir() -> Path:
    override = os.getenv("JOB_MANAGER_DATA", "").strip()
    if override:
        return Path(override)
    if FROZEN:
        base = os.getenv("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    return SRC_DIR.parent / "data"


DATA_DIR = _data_dir()
_SHORT_DATA_PATH = not FROZEN and not os.getenv("JOB_MANAGER_DATA", "").strip()


def data_path_text(*parts: str) -> str:
    """안내 문구에 보일 데이터 폴더 경로 (python 실행이면 'data\\…', 그 밖에는 전체 경로)."""
    base = "data" if _SHORT_DATA_PATH else str(DATA_DIR)
    return "\\".join([base, *parts])

KEY_FILE = DATA_DIR / "api_key.txt"
KEY_NAME = "KAKAO_REST_API_KEY"
KEY_TEMPLATE = """# 카카오 REST API 키 입력 파일
# 1) https://developers.kakao.com 로그인 → 내 애플리케이션 → 앱 선택 → 카카오맵 '사용 설정' ON
# 2) [앱] > [플랫폼 키] > [REST API 키] 값을 복사
# 3) 아래 줄의 = 뒤에 붙여 넣고 저장 (따옴표·공백 없이). 프로그램의 설정 화면에서 입력해도 됩니다.
KAKAO_REST_API_KEY={key}
"""


def read_key_file(path: Path) -> str:
    """api_key.txt에서 키를 읽는다. 메모장에서 ANSI(cp949)로 저장한 파일도 읽는다. 없으면 빈 값."""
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
    """'KAKAO_REST_API_KEY=값' 줄이나 키만 붙여 넣은 줄을 찾는다 (# 줄·빈 줄은 건너뜀)."""
    for line in text.lstrip("\ufeff").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            name, value = line.split("=", 1)
            if name.strip() == KEY_NAME:
                return value.strip().strip('"').strip("'")
        elif len(line) >= 20 and " " not in line:
            return line
    return ""


def load_kakao_key() -> str:
    return os.getenv(KEY_NAME, "").strip() or read_key_file(KEY_FILE)


def save_kakao_key(key: str, path: Path | None = None) -> None:
    """키를 api_key.txt에 저장하고 바로 적용한다. 빈 값이면 키를 지운다."""
    global KAKAO_REST_API_KEY
    key = key.strip().strip('"').strip("'")
    target = Path(path or KEY_FILE)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(KEY_TEMPLATE.format(key=key), encoding="utf-8")
    if path is None:
        KAKAO_REST_API_KEY = key


def ensure_key_file() -> None:
    """처음 실행할 때 안내가 적힌 빈 api_key.txt를 만들어 둔다."""
    if not KEY_FILE.exists():
        KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        KEY_FILE.write_text(KEY_TEMPLATE.format(key=""), encoding="utf-8")


KAKAO_REST_API_KEY = load_kakao_key()

DB_PATH = DATA_DIR / "jobs.db"
LOG_DIR = DATA_DIR / "logs"
API_USAGE_PATH = LOG_DIR / "api_usage.json"

DEFAULT_KEYWORDS: list[str] = []
TARGET_COUNT = 50
TARGET_COUNT_MIN, TARGET_COUNT_MAX = 20, 250
MAX_PAGES_PER_KEYWORD = 10
REQUEST_INTERVAL_SEC = 1.5
PAGE_TIMEOUT_SEC = 15

ROUTE_DAILY_LIMIT = 9000
API_TIMEOUT_SEC = 5

RATING_HEADLESS = True
RATING_INTERVAL_SEC = 0.5
