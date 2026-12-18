"""근무지 위치 찾기와 직선거리·자동차 통근 시간 채우기.

위치는 정확한 방법부터: 상세 주소 → 시·구 + 회사명 장소 검색 → 시·구(대략).
직선거리는 좌표로 직접 계산하고, 자동차 시간은 길찾기 API로 조회한다.
"""
from __future__ import annotations

import math
import re
from typing import Callable, Iterable, Optional

from kakao_api import ApiError, KakaoClient, RouteProvider
from models import Commute, Geo, Job

EARTH_RADIUS_KM = 6371.0088

STATUS_TEXT = {
    "ok": "", "approx": "대략", "pending": "", "no_address": "주소 확인 불가",
    "no_route": "경로 없음", "failed": "조회 실패", "quota": "한도 초과", "no_key": "API 키 없음",
    "auth": "키 권한 확인",
}
STOP_STATUSES = ("no_key", "quota", "auth")
MAX_ROUTE_FAILURES = 3

_ROAD_ADDRESS = re.compile(r"^(.+?(?:로|길)\s?\d+(?:-\d+)?)(?=[\s,]|$)")
_LOT_ADDRESS = re.compile(r"^(.+?(?:동|리|가)\s?\d+(?:-\d+)?)(?=[\s,]|$)")
_COMPANY_SUFFIX = re.compile(r"\(주\)|㈜|주식회사|\(유\)|\(재\)")


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """두 (위도, 경도) 사이의 대권 거리(km)."""
    lat1, lng1, lat2, lng2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def district_of(location: str) -> str:
    """'서울 강남구 외 1' → '서울 강남구', '서울/부산' → '서울'."""
    loc = re.sub(r"\s*외\s*\d+.*$", "", location or "").strip()
    return re.split(r"[,/]", loc)[0].strip()


def clean_address(address: str) -> str:
    """주소 검색이 잘 되도록 괄호·호수·건물명 같은 상세 부분을 뗀다."""
    text = re.sub(r"\([^)]*\)", " ", address or "")
    text = re.sub(r"\s+", " ", text).strip()
    for pattern in (_ROAD_ADDRESS, _LOT_ADDRESS):
        m = pattern.match(text)
        if m:
            return m.group(1).strip()
    return text


def clean_company(name: str) -> str:
    """장소 검색용 회사명: 법인 표기를 뺀다."""
    return _COMPANY_SUFFIX.sub("", name or "").strip()


class Locator:
    """공고의 근무지 좌표를 찾는다. 같은 검색은 기억해 두고, 키·한도 문제나 연속 실패가 나면 더 부르지 않는다."""
    MAX_FAILURES = 3

    def __init__(self, client: KakaoClient):
        self.client = client
        self._memo: dict[str, Optional[tuple[float, float]]] = {}
        self.blocked: Optional[str] = None
        self._failures = 0

    def reset(self) -> None:
        """키나 출발지를 바꾼 뒤 다시 시도할 수 있게 멈춤 상태를 푼다."""
        self.blocked, self._failures = None, 0

    def _ask(self, kind: str, query: str) -> Optional[tuple[float, float]]:
        key = f"{kind}:{query}"
        if key not in self._memo:
            fn = self.client.geocode_address if kind == "addr" else self.client.search_place
            self._memo[key] = fn(query)
        return self._memo[key]

    def locate(self, job: Job) -> tuple[Optional[Geo], str]:
        """(좌표, 상태). 상태: ok | approx | no_address | no_key | failed | quota"""
        if self.blocked:
            return None, self.blocked
        try:
            if job.address:
                xy = self._ask("addr", clean_address(job.address))
                if xy:
                    self._failures = 0
                    return Geo(*xy, "address"), "ok"
            district = district_of(job.location)
            company = clean_company(job.company)
            if company:
                xy = self._ask("place", f"{district} {company}".strip())
                if xy:
                    self._failures = 0
                    return Geo(*xy, "place"), "ok"
            if district:
                xy = self._ask("addr", district)
                if xy:
                    self._failures = 0
                    return Geo(*xy, "district"), "approx"
            self._failures = 0
            return None, "no_address"
        except ApiError as e:
            status = e.status if e.status in ("no_key", "quota") else "failed"
            self._failures += 1
            if e.status in ("no_key", "quota", "auth") or self._failures >= self.MAX_FAILURES:
                self.blocked = status
            return None, status

    def locate_home(self, text: str) -> Optional[Geo]:
        """출발지: 주소로 먼저, 안 되면 장소명(역 이름 등)으로."""
        xy = self._ask("addr", text) or self._ask("place", text)
        return Geo(*xy, "address") if xy else None


def fill_straight(jobs: Iterable[Job], home: Geo, locator: Locator,
                  stop: Callable[[], bool] = lambda: False) -> None:
    """공고들의 근무지 좌표와 직선거리를 채운다 (길찾기 API는 쓰지 않음)."""
    for job in jobs:
        if stop():
            break
        if job.geo is None:
            job.geo, status = locator.locate(job)
        else:
            status = "approx" if job.geo.level == "district" else "ok"
        commute = job.commute or Commute()
        if job.geo:
            commute.straight_km = round(haversine_km((home.lat, home.lng), (job.geo.lat, job.geo.lng)), 1)
        # 자동차 시간 결과가 있으면 그 상태를 유지한다
        if commute.drive_min is None:
            commute.status = status
        job.commute = commute


def fill_drive(jobs: Iterable[Job], home: Geo, provider: RouteProvider,
               stop: Callable[[], bool] = lambda: False) -> Optional[str]:
    """공고들의 자동차 소요시간(지금 출발 기준)을 채운다. 결과는 저장하지 않는다.
    키 없음·권한·한도 문제가 나거나 연달아 실패하면 남은 공고는 부르지 않고 그 상태를 돌려준다.
    """
    stopped: Optional[str] = None
    failures = 0
    for job in jobs:
        if stop():
            break
        commute = job.commute or Commute()
        job.commute = commute
        if not job.geo:
            if commute.status == "pending":
                commute.status = "no_address"
            continue
        if stopped:
            commute.drive_min = None
            commute.status = stopped
            continue
        minutes, status = provider.drive_minutes((home.lat, home.lng), (job.geo.lat, job.geo.lng))
        commute.drive_min = minutes
        if status == "ok":
            commute.status = "approx" if job.geo.level == "district" else "ok"
        else:
            commute.status = status
        failures = failures + 1 if status == "failed" else 0
        if status in STOP_STATUSES or failures >= MAX_ROUTE_FAILURES:
            stopped = status
    return stopped


def commute_text(c: Optional[Commute]) -> str:
    """화면 표시용: '12.3km · 25분', '12.3km · 대략', '조회 실패'."""
    if c is None:
        return ""
    parts = []
    if c.straight_km is not None:
        parts.append(f"{c.straight_km}km")
    if c.drive_min is not None:
        parts.append(f"{c.drive_min}분")
    note = STATUS_TEXT.get(c.status, c.status)
    if note:
        parts.append(note)
    return " · ".join(parts)
