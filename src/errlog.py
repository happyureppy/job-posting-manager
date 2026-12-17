"""오류 기록: 전체 내용(traceback)은 logs/error_YYYYMMDD.log에 남기고 화면에는 한 줄만 보여준다."""
from __future__ import annotations

import traceback
from datetime import datetime
from pathlib import Path

import config

# Chrome 창이 닫혔거나 드라이버 연결이 끊겼을 때의 오류 문구 (새 창으로 다시 시작해야 함)
DEAD_SESSION = ("invalid session id", "no such window", "disconnected", "chrome not reachable",
                "session deleted", "target window already closed", "no such session")


def short(exc: BaseException) -> str:
    """'TimeoutException: timeout: Timed out receiving message from renderer: 29.5' 같은 한 줄."""
    lines = [line.strip() for line in str(exc).splitlines()]
    lines = [line for line in lines if line and not line.startswith(("Stacktrace", "(No symbol)", "Symbols"))]
    msg = lines[0] if lines else ""
    if msg.startswith("Message:"):
        msg = msg[len("Message:"):].strip()
    return f"{type(exc).__name__}: {msg}"[:200]


# 오류 문구 → 사용자가 할 일 (앞에서부터 처음 맞는 것)
_HINTS = (
    (("no module named 'selenium'", "no module named 'openpyxl'", "no module named 'requests'",
      "no module named 'dateutil'"), "python -m pip install -r src/requirements.txt 로 라이브러리를 설치하세요."),
    (("cannot find chrome", "chrome binary", "session not created", "sessionnotcreated", "unable to obtain driver",
      "nosuchdriver"), "Chrome이 설치돼 있는지, 최신 버전인지 확인하세요."),
    (("err_internet_disconnected", "err_name_not_resolved", "err_connection", "connectionerror",
      "max retries exceeded", "name or service not known", "getaddrinfo failed"), "인터넷 연결을 확인하세요."),
    (("permission denied", "permissionerror", "errno 13"),
     "파일이 Excel 등 다른 프로그램에서 열려 있으면 닫고 다시 하세요."),
    (("database is locked",), "프로그램이 두 개 실행 중이면 하나를 닫으세요."),
)


def hint(exc: BaseException) -> str:
    """오류에 맞는 해결 안내 한 줄. 모르는 오류면 빈 값."""
    text = f"{type(exc).__name__}: {exc}".lower()
    if config.FROZEN and isinstance(exc, ImportError):   # exe 안에 빠진 부분이 있는 경우
        return "프로그램 파일에 빠진 부분이 있습니다. 최신 JobManager.exe를 다시 받아 실행하세요."
    for keys, message in _HINTS:
        if any(k in text for k in keys):
            return message
    return ""


def is_dead_session(exc: BaseException) -> bool:
    """Chrome 창이 닫혔거나 연결이 끊긴 오류인지."""
    text = str(exc).lower()
    return any(s in text for s in DEAD_SESSION)


def log_exception(where: str, exc: BaseException, log_dir: Path | None = None) -> Path:
    """오류 전체 내용을 오늘 날짜 로그 파일에 덧붙이고 그 경로를 돌려준다."""
    log_dir = Path(log_dir or config.LOG_DIR)
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / f"error_{datetime.now():%Y%m%d}.log"
    with path.open("a", encoding="utf-8") as f:
        f.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} · {where}\n")
        f.write("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
    return path
