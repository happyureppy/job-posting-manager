"""프로그램 전체가 주고받는 자료형: 공고(Job)와 그에 딸린 위치·통근·평점 정보."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Optional

SITE_NAMES = {"jobkorea": "잡코리아", "saramin": "사람인"}


@dataclass
class Geo:
    """근무지 좌표. level은 위치를 찾은 방법: address(상세 주소) | place(회사명 검색) | district(시·구 단위, 대략)."""
    lat: float
    lng: float
    level: str


@dataclass
class Commute:
    """통근 정보. 값을 모르면 None으로 두고 0으로 채우지 않는다.
    status: ok | approx | pending | no_address | no_route | failed | quota | no_key"""
    straight_km: Optional[float] = None
    transit_min: Optional[int] = None
    status: str = "pending"
    checked_at: Optional[str] = None


@dataclass
class Company:
    """블라인드 기업 평점. rating_status: ok | no_match | no_review | failed | pending"""
    name: str
    blind_url: Optional[str] = None
    rating: Optional[float] = None
    review_count: Optional[int] = None
    rating_status: str = "pending"
    rating_at: Optional[str] = None


@dataclass
class Job:
    # 수집 항목
    source: str                      # jobkorea | saramin
    job_id: str
    url: str
    title: str
    company: str
    location: str = ""
    career: str = ""
    education: str = ""
    category: str = ""
    deadline: Optional[date] = None
    deadline_raw: str = ""           # 사이트에 적힌 마감 문구 그대로 ('상시채용' 등)
    deadline_time: str = ""          # "HH:MM", 모르면 빈 값
    address: str = ""                # 상세 페이지의 근무지 주소
    field_name: str = ""             # 이 공고를 찾은 검색어들 ('임베디드·펌웨어'), 화면·Excel의 '검색어' 칸
    keywords: list[str] = field(default_factory=list)
    also_on: dict = field(default_factory=dict)   # 다른 사이트에도 같은 공고가 있으면 {출처: URL}
    collected_at: str = ""
    # 실행 중에 채우는 값
    geo: Optional[Geo] = None
    commute: Optional[Commute] = None
    rating: Optional[Company] = None
    # 사용자 기록
    interested: bool = False
    applied: bool = False
    memo: str = ""
    saved: bool = False

    @property
    def key(self) -> tuple[str, str]:
        return (self.source, self.job_id)

    @property
    def source_label(self) -> str:
        """'잡코리아', '잡코리아+사람인' 등."""
        return "+".join(SITE_NAMES.get(s, s) for s in [self.source, *self.also_on])

    @property
    def has_user_record(self) -> bool:
        """관심·지원 완료·메모 중 하나라도 있으면 저장 대상."""
        return self.interested or self.applied or bool(self.memo.strip())

    # ---- 마감 ----
    @property
    def deadline_kind(self) -> str:
        """date | rolling(상시채용·채용시 마감) | unknown"""
        if self.deadline:
            return "date"
        raw = self.deadline_raw.replace(" ", "")
        return "rolling" if ("상시" in raw or "채용시" in raw) else "unknown"

    def deadline_label(self, with_year: bool = False) -> str:
        """'12/09 14:00', '2026-12-09 14:00', '상시', '확인 필요'."""
        if self.deadline:
            d = self.deadline.isoformat() if with_year else self.deadline.strftime("%m/%d")
            return f"{d} {self.deadline_time}".strip()
        return "상시" if self.deadline_kind == "rolling" else "확인 필요"

    def deadline_at(self) -> Optional[datetime]:
        """마감 일시. 시각을 모르거나 '24:00'처럼 하루를 넘기는 값이면 그날 23:59로 본다."""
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

    def d_day(self, today: date) -> Optional[int]:
        return (self.deadline - today).days if self.deadline else None

    def d_day_label(self, now: datetime) -> str:
        """'D-3', 'D-day', 마감이 지났으면 'D+3' (당일 마감 시각이 지나면 'D+0'). 마감일이 없으면 빈 값."""
        if not self.deadline:
            return ""
        if self.is_expired(now):
            return f"D+{(now.date() - self.deadline).days}"
        days = (self.deadline - now.date()).days
        return "D-day" if days == 0 else f"D-{days}"


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()
