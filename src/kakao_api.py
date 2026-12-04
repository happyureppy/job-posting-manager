"""카카오 REST API 호출: 주소·장소 → 좌표, 대중교통 소요시간.

- 대중교통 요청은 start_x/start_y/end_x/end_y(x=경도, y=위도), 응답 routes[].properties.totalTime은 초 단위
- 경로 결과는 카카오 이용 정책(임시 캐싱 금지)에 따라 저장하지 않는다
- 다른 경로 API로 바꿀 때는 RouteProvider와 같은 메서드를 가진 클래스를 만들면 된다
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Optional, Protocol

import requests

import config

BASE = "https://dapi.kakao.com"
ADDRESS_PATH = "/v2/local/search/address.json"
KEYWORD_PATH = "/v2/local/search/keyword.json"
TRANSIT_PATH = "/v2/routing/publictraffic"
NO_ROUTE_STATUSES = ("STARTNODES_NULL", "ENDNODES_NULL", "NO_RESULTS", "EQUAL_POINTS")


class ApiError(Exception):
    """status: no_key | auth | quota | failed"""

    def __init__(self, status: str, detail: str = ""):
        super().__init__(f"{status}: {detail}")
        self.status = status


class RouteProvider(Protocol):
    def transit_minutes(self, origin: tuple[float, float], dest: tuple[float, float]) -> tuple[Optional[int], str]:
        """(분, 상태). 상태: ok | no_route | failed | quota | no_key"""


class UsageCounter:
    """대중교통 호출 수를 날짜별로 세어 무료 한도 전에 멈춘다. (오늘 기록만 파일에 남긴다)"""

    def __init__(self, path: Path = config.API_USAGE_PATH, limit: int = config.TRANSIT_DAILY_LIMIT):
        self.path, self.limit = Path(path), limit

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def used_today(self) -> int:
        return self._load().get(date.today().isoformat(), 0)

    def can_call(self) -> bool:
        return self.used_today() < self.limit

    def add(self) -> None:
        today = date.today().isoformat()
        data = {today: self._load().get(today, 0) + 1}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data), encoding="utf-8")


class KakaoClient:
    """api_key를 주지 않으면 config의 현재 키를 쓴다 (설정 탭에서 키를 바꾸면 바로 반영)."""

    def __init__(self, api_key: Optional[str] = None, session: Optional[requests.Session] = None,
                 counter: Optional[UsageCounter] = None, timeout: float = config.API_TIMEOUT_SEC):
        self._api_key = api_key
        self.session = session or requests.Session()
        self.counter = counter or UsageCounter()
        self.timeout = timeout

    @property
    def api_key(self) -> str:
        return self._api_key if self._api_key is not None else config.KAKAO_REST_API_KEY

    # ---- HTTP ----
    def _get(self, path: str, params: dict) -> dict:
        if not self.api_key:
            raise ApiError("no_key", "카카오 API 키가 없습니다 (설정 탭 또는 api_key.txt에 입력)")
        try:
            r = self.session.get(BASE + path, params=params, timeout=self.timeout,
                                 headers={"Authorization": f"KakaoAK {self.api_key}"})
        except requests.RequestException as e:
            raise ApiError("failed", str(e)) from e
        if r.status_code in (401, 403):
            raise ApiError("auth", f"HTTP {r.status_code} {r.text[:200]}")
        if r.status_code == 429:
            raise ApiError("quota", "HTTP 429")
        if r.status_code != 200:
            raise ApiError("failed", f"HTTP {r.status_code} {r.text[:200]}")
        try:
            return r.json()
        except ValueError as e:
            raise ApiError("failed", "응답이 JSON이 아님") from e

    @staticmethod
    def _first_lat_lng(data) -> Optional[tuple[float, float]]:
        """검색 결과 첫 번째의 (위도, 경도). 결과가 없으면 None, 형식이 이상하면 ApiError('failed')."""
        try:
            docs = data.get("documents") or []
            return (float(docs[0]["y"]), float(docs[0]["x"])) if docs else None
        except (AttributeError, KeyError, IndexError, TypeError, ValueError) as e:
            raise ApiError("failed", f"좌표 응답 형식이 다름: {e!r}") from e

    # ---- 좌표 찾기 ----
    def geocode_address(self, address: str) -> Optional[tuple[float, float]]:
        """주소 → (위도, 경도). 결과 없으면 None."""
        if not address.strip():
            return None
        return self._first_lat_lng(self._get(ADDRESS_PATH, {"query": address, "size": 1}))

    def search_place(self, query: str) -> Optional[tuple[float, float]]:
        """장소명(회사명 등) → (위도, 경도)."""
        if not query.strip():
            return None
        return self._first_lat_lng(self._get(KEYWORD_PATH, {"query": query, "size": 1}))

    # ---- 대중교통 경로 ----
    def transit_minutes(self, origin: tuple[float, float], dest: tuple[float, float]) -> tuple[Optional[int], str]:
        """(가장 짧은 경로의 분, 상태). 하루 한도에 닿으면 호출하지 않고 'quota'."""
        if not self.api_key:
            return None, "no_key"
        if not self.counter.can_call():
            return None, "quota"
        params = {"start_x": f"{origin[1]}", "start_y": f"{origin[0]}",
                  "end_x": f"{dest[1]}", "end_y": f"{dest[0]}"}
        try:
            self.counter.add()
            data = self._get(TRANSIT_PATH, params)
        except ApiError as e:
            return None, e.status if e.status in ("quota", "no_key") else "failed"
        return parse_transit(data)


def parse_transit(data) -> tuple[Optional[int], str]:
    """대중교통 응답 → (가장 짧은 경로의 분, 상태). 실패를 0분으로 바꾸지 않는다."""
    if not isinstance(data, dict):
        return None, "failed"
    status = str(data.get("status", "OK")).upper()
    if status in NO_ROUTE_STATUSES:
        return None, "no_route"
    if status != "OK":
        return None, "failed"
    routes = data.get("routes")
    routes = [r for r in routes if isinstance(r, dict)] if isinstance(routes, list) else []
    seconds = [t for route in routes
               if isinstance(t := (route.get("properties") or {}).get("totalTime"), (int, float)) and t > 0]
    if not seconds:
        return None, "no_route"
    return round(min(seconds) / 60), "ok"
