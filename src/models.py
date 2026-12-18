"""프로그램 전체가 주고받는 자료형: 공고(Job)와 위치·통근·평점."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Optional

SITE_NAMES = {"jobkorea": "잡코리아", "saramin": "사람인", "incruit": "인크루트", "catch": "캐치"}


@dataclass
class Geo:
    """근무지 좌표. level은 찾은 방법: address(주소) | place(회사명 검색) | district(시·구 단위, 대략)."""
    lat: float
    lng: float
    level: str


@dataclass
class Commute:
    """통근 정보. 모르는 값은 0이 아니라 None으로 둔다.
    status: ok | approx | pending | no_address | no_route | failed | quota | no_key | auth
    """
    straight_km: Optional[float] = None
    drive_min: Optional[int] = None
    status: str = "pending"


@dataclass
class Company:
    """잡플래닛 기업 평점. rating_status: ok | no_match | no_review | failed | pending"""
    name: str
    rating_url: Optional[str] = None
    rating: Optional[float] = None
    review_count: Optional[int] = None
    rating_status: str = "pending"
    rating_at: Optional[str] = None


@dataclass
class Job:
    """공고 한 건. 수집 값, 실행 중 채우는 값(좌표·통근·평점), 사용자 기록(저장·지원 완료·메모)."""
    source: str
    job_id: str
    url: str
    title: str
    company: str
    location: str = ""
    career: str = ""
    education: str = ""
    category: str = ""
    deadline: Optional[date] = None
    deadline_raw: str = ""
    deadline_time: str = ""
    address: str = ""
    field_name: str = ""
    keywords: list[str] = field(default_factory=list)
    also_on: dict = field(default_factory=dict)
    collected_at: str = ""
    geo: Optional[Geo] = None
    commute: Optional[Commute] = None
    rating: Optional[Company] = None
    interested: bool = False
    applied: bool = False
    memo: str = ""
    saved: bool = False

    @property
    def key(self) -> tuple[str, str]:
        return (self.source, self.job_id)

    @property
    def source_label(self) -> str:
        """'잡코리아', '잡코리아+사람인'처럼 같은 공고가 올라온 사이트들."""
        return "+".join(SITE_NAMES.get(s, s) for s in [self.source, *self.also_on])

    @property
    def has_user_record(self) -> bool:
        """저장 표시·지원 완료·메모 중 하나라도 있으면 저장 대상."""
        return self.interested or self.applied or bool(self.memo.strip())

    @property
    def deadline_kind(self) -> str:
        """date | rolling(상시·채용시 마감) | unknown"""
        if self.deadline:
            return "date"
        raw = self.deadline_raw.replace(" ", "")
        return "rolling" if ("상시" in raw or "채용시" in raw) else "unknown"

    def deadline_label(self, with_year: bool = False) -> str:
        """'12/09 14:00', '상시', '확인 필요'."""
        if self.deadline:
            d = self.deadline.isoformat() if with_year else self.deadline.strftime("%m/%d")
            return f"{d} {self.deadline_time}".strip()
        return "상시" if self.deadline_kind == "rolling" else "확인 필요"

    def deadline_at(self) -> Optional[datetime]:
        """마감 일시. 시각을 모르거나 '24:00'처럼 하루를 넘기면 그날 23:59로 본다."""
        if not self.deadline:
            return None
        try:
            hh, mm = (int(x) for x in (self.deadline_time or "23:59").split(":"))
            return datetime.combine(self.deadline, time(hh, mm))
        except ValueError:
            return datetime.combine(self.deadline, time(23, 59))

    def is_expired(self, now: datetime) -> bool:
        at = self.deadline_at()
        return at is not None and now > at


    def d_day_label(self, now: datetime) -> str:
        """'D-3', 'D-day', 마감이 지났으면 'D+3'. 마감일이 없으면 빈 값."""
        if not self.deadline:
            return ""
        if self.is_expired(now):
            return f"D+{(now.date() - self.deadline).days}"
        days = (self.deadline - now.date()).days
        return "D-day" if days == 0 else f"D-{days}"


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()
