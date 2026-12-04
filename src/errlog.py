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
