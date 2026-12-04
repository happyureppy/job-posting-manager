"""근무지 위치 찾기와 통근 거리·시간 계산.

위치는 정확한 방법부터 차례로 찾는다.
  1) 상세 페이지의 근무지 주소 → 주소 검색          (level=address)
  2) 시·구 + 회사명 → 장소 검색                     (level=place)
  3) 목록의 '서울 강남구' 같은 시·구 → 주소 검색     (level=district, 화면에 '대략')
직선거리는 하버사인 공식으로 직접 계산하고(API 호출 없음), 대중교통 시간은 요청한 공고만 API로 조회한다.
"""
from __future__ import annotations

import math
import re
from typing import Iterable, Optional

from kakao_api import ApiError, KakaoClient, RouteProvider
from models import Commute, Geo, Job, now_iso

EARTH_RADIUS_KM = 6371.0088

# 화면·Excel에 붙이는 통근 상태 문구
STATUS_TEXT = {
    "ok": "", "approx": "대략", "pending": "", "no_address": "주소 확인 불가",
    "no_route": "경로 없음", "failed": "조회 실패", "quota": "한도 초과", "no_key": "API 키 없음",
}

_ROAD_ADDRESS = re.compile(r"^(.+?(?:로|길)\s?\d+(?:-\d+)?)(?=[\s,]|$)")
_LOT_ADDRESS = re.compile(r"^(.+?(?:동|리|가)\s?\d+(?:-\d+)?)(?=[\s,]|$)")
_COMPANY_SUFFIX = re.compile(r"\(주\)|㈜|주식회사|\(유\)|\(재\)")


# ---------------- 계산·문자열 도우미 ----------------


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """두 (위도, 경도) 사이의 대권 거리(km)."""
    lat1, lng1, lat2, lng2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def district_of(location: str) -> str:
    """'서울 강남구 외 1' → '서울 강남구', '경기 성남시 분당구' 유지."""
    loc = re.sub(r"\s*외\s*\d+.*$", "", location or "").strip()
    return loc.split(",")[0].strip()


def clean_address(address: str) -> str:
    """주소 검색이 잘 되도록 호수·건물명 같은 상세 주소를 뗀다 (카카오 권장).
    '경기 성남시 중원구 갈마치로 208 (상대원동) 702호' → '경기 성남시 중원구 갈마치로 208'
    '경기 용인시 기흥구 탑실로35번길 63 (공세동) 인텍에프에이' → '경기 용인시 기흥구 탑실로35번길 63'"""
    text = re.sub(r"\([^)]*\)", " ", address or "")
    text = re.sub(r"\s+", " ", text).strip()
    for pattern in (_ROAD_ADDRESS, _LOT_ADDRESS):
        m = pattern.match(text)
        if m:
            return m.group(1).strip()
    return text


def clean_company(name: str) -> str:
    """'㈜앤서레이' → '앤서레이'."""
    return _COMPANY_SUFFIX.sub("", name or "").strip()


# ---------------- 위치 찾기 ----------------

class Locator:
    """같은 주소를 두 번 묻지 않도록 실행 중에만 결과를 기억한다.
    키 오류·한도 초과이거나 연속 3번 실패하면(인터넷 끊김 등) 그 뒤로는 API를 부르지 않는다.
    (공고마다 시간 초과를 기다리면 50건에 10분 넘게 멈춘 것처럼 보이기 때문)"""

    MAX_FAILURES = 3

    def __init__(self, client: KakaoClient):
        self.client = client
        self._memo: dict[str, Optional[tuple[float, float]]] = {}
        self.blocked: Optional[str] = None   # 더 부르지 않는 이유 (상태 값)
        self._failures = 0

    def reset(self) -> None:
        """키나 출발지를 바꾸면 다시 시도한다."""
        self.blocked, self._failures = None, 0

    def _ask(self, kind: str, query: str) -> Optional[tuple[float, float]]:
        key = f"{kind}:{query}"
        if key not in self._memo:
            fn = self.client.geocode_address if kind == "addr" else self.client.search_place
            self._memo[key] = fn(query)
        return self._memo[key]

    def locate(self, job: Job) -> tuple[Optional[Geo], str]:
        """(Geo, 상태). 상태: ok | approx | no_address | no_key | failed | quota"""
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


# ---------------- 통근 채우기 ----------------

def fill_straight(jobs: Iterable[Job], home: Geo, locator: Locator) -> None:
    """모든 공고에 위치와 직선거리를 채운다 (대중교통 API는 쓰지 않음)."""
    for job in jobs:
        if job.geo is None:
            job.geo, status = locator.locate(job)
        else:
            status = "approx" if job.geo.level == "district" else "ok"
        commute = job.commute or Commute()
        if job.geo:
            commute.straight_km = round(haversine_km((home.lat, home.lng), (job.geo.lat, job.geo.lng)), 1)
        if commute.transit_min is None:  # 대중교통 결과가 있으면 그 상태를 유지
            commute.status = status
        job.commute = commute


def fill_transit(jobs: Iterable[Job], home: Geo, provider: RouteProvider) -> None:
    """사용자가 요청한 공고만 대중교통 소요시간을 조회한다. 결과는 저장하지 않는다."""
    for job in jobs:
        commute = job.commute or Commute()
        job.commute = commute
        if not job.geo:
            if commute.status == "pending":
                commute.status = "no_address"
            continue
        minutes, status = provider.transit_minutes((home.lat, home.lng), (job.geo.lat, job.geo.lng))
        commute.transit_min = minutes
        if status == "ok":
            commute.status = "approx" if job.geo.level == "district" else "ok"
        else:
            commute.status = status
        commute.checked_at = now_iso()


def commute_text(c: Optional[Commute]) -> str:
    """화면 표시용: '12.3km · 48분', '12.3km · 대략', '조회 실패'."""
    if c is None:
        return ""
    parts = []
    if c.straight_km is not None:
        parts.append(f"{c.straight_km}km")
    if c.transit_min is not None:
        parts.append(f"{c.transit_min}분")
    note = STATUS_TEXT.get(c.status, c.status)
    if note:
        parts.append(note)
    return " · ".join(parts)
