"""카카오 REST API: 주소·장소 → 좌표(카카오맵 로컬), 자동차 소요시간(카카오모빌리티 길찾기).

길찾기는 같은 REST API 키를 쓰며 하루 무료 10,000건이다. 경로 결과는 이용 정책에 따라 저장하지 않는다.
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
NAVI_BASE = "https://apis-navi.kakaomobility.com"
DIRECTIONS_PATH = "/v1/directions"
NO_ROUTE_CODES = {1, 101, 102, 103, 104}


class ApiError(Exception):
    """API 호출 실패. status: no_key | auth | quota | failed"""
    def __init__(self, status: str, detail: str = ""):
        super().__init__(f"{status}: {detail}")
        self.status = status


class RouteProvider(Protocol):
    """자동차 시간을 주는 쪽의 모양 (테스트에서 가짜로 바꿔 끼운다)."""
    def drive_minutes(self, origin: tuple[float, float], dest: tuple[float, float]) -> tuple[Optional[int], str]:
        """(분, 상태). 상태: ok | no_route | failed | quota | no_key | auth"""
        ...


class UsageCounter:
    """길찾기 호출 수를 날짜별로 세어 무료 한도 전에 멈춘다. 오늘 기록만 파일에 남긴다."""
    def __init__(self, path: Path = config.API_USAGE_PATH, limit: int = config.ROUTE_DAILY_LIMIT):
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
    """키를 주지 않으면 config의 현재 키를 쓴다 (설정에서 바꾸면 바로 반영)."""
    def __init__(self, api_key: Optional[str] = None, session: Optional[requests.Session] = None,
                 counter: Optional[UsageCounter] = None, timeout: float = config.API_TIMEOUT_SEC):
        self._api_key = api_key
        self.session = session or requests.Session()
        self.counter = counter or UsageCounter()
        self.timeout = timeout

    @property
    def api_key(self) -> str:
        return self._api_key if self._api_key is not None else config.KAKAO_REST_API_KEY

    def _get(self, path: str, params: dict, base: str = BASE) -> dict:
        """GET 요청 → JSON. 키 없음·권한·한도·그 밖의 실패를 ApiError로 바꾼다."""
        if not self.api_key:
            raise ApiError("no_key", "카카오 API 키가 없습니다 (설정 화면 또는 api_key.txt에 입력)")
        try:
            r = self.session.get(base + path, params=params, timeout=self.timeout,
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
        """검색 결과 첫 번째의 (위도, 경도). 결과가 없으면 None."""
        try:
            docs = data.get("documents") or []
            return (float(docs[0]["y"]), float(docs[0]["x"])) if docs else None
        except (AttributeError, KeyError, IndexError, TypeError, ValueError) as e:
            raise ApiError("failed", f"좌표 응답 형식이 다름: {e!r}") from e

    def geocode_address(self, address: str) -> Optional[tuple[float, float]]:
        """주소 → (위도, 경도)."""
        if not address.strip():
            return None
        return self._first_lat_lng(self._get(ADDRESS_PATH, {"query": address, "size": 1}))

    def search_place(self, query: str) -> Optional[tuple[float, float]]:
        """장소명(회사명 등) → (위도, 경도)."""
        if not query.strip():
            return None
        return self._first_lat_lng(self._get(KEYWORD_PATH, {"query": query, "size": 1}))

    def drive_minutes(self, origin: tuple[float, float], dest: tuple[float, float]) -> tuple[Optional[int], str]:
        """지금 출발할 때의 자동차 소요 분. 하루 한도에 닿으면 부르지 않고 'quota'."""
        if not self.api_key:
            return None, "no_key"
        if not self.counter.can_call():
            return None, "quota"
        params = {"origin": f"{origin[1]},{origin[0]}", "destination": f"{dest[1]},{dest[0]}",
                  "priority": "RECOMMEND", "summary": "true"}
        try:
            # 실패해도 호출 한 번으로 센다 (무료 한도는 요청 수 기준)
            self.counter.add()
            data = self._get(DIRECTIONS_PATH, params, base=NAVI_BASE)
        except ApiError as e:
            return None, e.status if e.status in ("quota", "no_key", "auth") else "failed"
        return parse_drive(data)


def parse_drive(data) -> tuple[Optional[int], str]:
    """길찾기 응답 → (분, 상태). result_code 0이면 summary.duration(초)을 분으로."""
    if not isinstance(data, dict):
        return None, "failed"
    routes = data.get("routes")
    route = routes[0] if isinstance(routes, list) and routes and isinstance(routes[0], dict) else None
    if route is None:
        return None, "failed"
    code = route.get("result_code")
    if code in NO_ROUTE_CODES:
        return None, "no_route"
    if code != 0:
        return None, "failed"
    seconds = (route.get("summary") or {}).get("duration")
    if not isinstance(seconds, (int, float)) or seconds < 0:
        return None, "failed"
    return max(1, round(seconds / 60)), "ok"
