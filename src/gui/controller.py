"""화면 뒤의 동작 규칙: 설정, 수집 결과 반영, 저장, 통근, 평점, 내보내기.

화면(gui/app.py, gui/tabs.py)은 Controller의 메서드만 부르고, tkinter 없이도 테스트할 수 있다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Optional
from urllib.parse import quote

import config
from commute import STATUS_TEXT, Locator, fill_straight, fill_transit
from export import export_xlsx
from filters import sort_jobs
from kakao_api import KakaoClient
from models import Geo, Job
from pipeline import SCRAPERS, CollectSettings
from storage import Storage


@dataclass
class UiSettings:
    keywords: list[str] = field(default_factory=lambda: list(config.DEFAULT_KEYWORDS))
    sources: list[str] = field(default_factory=lambda: list(SCRAPERS))
    regions: list[str] = field(default_factory=list)
    career: str = "전체"
    target_count: int = config.TARGET_COUNT
    auto_rating: bool = True         # 수집할 때 블라인드 평점도 함께 수집
    auto_commute: bool = True        # 수집할 때 근무지 위치·직선거리 계산 (끄면 카카오 API를 부르지 않음)
    blind_aliases: dict = field(default_factory=dict)
    home_address: str = ""
    max_commute_min: int = 60

    def to_collect(self) -> CollectSettings:
        return CollectSettings(keywords=list(self.keywords), sources=list(self.sources),
                               regions=list(self.regions), career=self.career,
                               target_count=self.target_count, with_blind=self.auto_rating,
                               blind_aliases=dict(self.blind_aliases))

    def validate(self) -> list[str]:
        errors = self.to_collect().validate()
        if self.max_commute_min < 0:
            errors.append("최대 통근 시간은 0 이상이어야 합니다.")
        return errors


def parse_aliases(text: str) -> dict:
    """'잡코리아 회사명 = 블라인드 기업명' 줄들을 dict로."""
    out = {}
    for line in text.splitlines():
        if "=" in line:
            a, b = (s.strip() for s in line.split("=", 1))
            if a and b:
                out[a] = b
    return out


def aliases_text(aliases: dict) -> str:
    """parse_aliases의 반대: dict → 설정 칸에 보일 여러 줄."""
    return "\n".join(f"{k} = {v}" for k, v in aliases.items())


class Controller:
    def __init__(self, storage: Optional[Storage] = None, client: Optional[KakaoClient] = None):
        self.storage = storage or Storage()
        self.client = client or KakaoClient()
        self.locator = Locator(self.client)
        self.latest: list[Job] = []           # 이번 실행의 수집 결과 (파일로 저장하지 않음)
        self.saved: list[Job] = self.storage.load_saved()
        self.settings = self.load_settings()
        self.home: Optional[Geo] = None        # 출발지 좌표 (출발지·키가 바뀌면 None으로 두고 다시 구함)
        self.ratings: dict = {}                # 이번 실행에서 조회한 회사별 평점 (회사명 → Company)
        # 이번 실행에서 대중교통까지 조회한 공고 (공고 키 → (좌표, 통근)). 파일로 저장하지 않으며,
        # 다시 수집하거나 저장 목록을 새로 읽어도 같은 공고를 다시 조회하지 않게 붙여 준다.
        self.transit_done: dict = {}

    # ---------- 설정 ----------
    def load_settings(self) -> UiSettings:
        """저장된 설정을 불러온다. 값의 형식이 기본값과 다르면(깨진 값) 기본값을 쓴다."""
        s = UiSettings()
        for name in s.__dataclass_fields__:
            value = self.storage.get_setting(name)
            default = getattr(s, name)
            if value is None or type(value) is not type(default):
                continue
            if isinstance(value, list) and not all(isinstance(v, str) for v in value):
                continue
            setattr(s, name, value)
        return s

    def save_settings(self, s: UiSettings) -> list[str]:
        errors = s.validate()
        if errors:
            return errors
        for name in s.__dataclass_fields__:
            self.storage.set_setting(name, getattr(s, name))
        if s.home_address != self.settings.home_address:
            self.home = None
            self.clear_commute()   # 예전 출발지 기준 거리·시간은 지운다 (다음 계산 때 새 출발지로)
        self.settings = s
        return []

    # ---------- 수집 결과 ----------
    def accept_results(self, jobs: list[Job]) -> None:
        """수집 결과를 받는다. 이미 저장한 공고는 사용자 기록을 되살리고 DB의 수집 항목을 갱신한다."""
        self.latest = jobs
        fetched = {j.company: j.rating for j in jobs if j.company and j.rating}   # 수집 중에 모은 평점
        for name, rating in fetched.items():
            self.apply_rating(name, rating)
        for job in jobs:
            if job.rating is None and job.company in self.ratings:
                job.rating = self.ratings[job.company]
            self._attach_transit(job)
            self.storage.refresh_collected(job)
        self.saved = self.storage.load_saved()
        for saved in self.saved:
            self._attach_transit(saved)

    def _attach_transit(self, job: Job) -> None:
        """이번 실행에서 대중교통을 조회한 공고면 그 결과를 붙인다."""
        if job.key in self.transit_done:
            geo, commute = self.transit_done[job.key]
            job.geo, job.commute = job.geo or geo, commute

    # ---------- 사용자 기록 ----------
    def set_record(self, job: Job, interested: bool, applied: bool, memo: str) -> bool:
        """관심·지원·메모 변경을 바로 저장한다. 모두 비면 저장 취소. 저장됐는지를 돌려준다."""
        job.interested, job.applied, job.memo = interested, applied, memo.strip()
        saved = self.storage.save_user_record(job)
        self._sync(job)
        return saved

    def toggle_saved(self, job: Job) -> bool:
        """목록의 ☐/☑ 클릭: 저장 안 된 공고는 '관심'으로 저장하고, 저장된 공고는 저장을 취소한다."""
        if job.saved:
            self.unsave(job)
            return False
        return self.set_record(job, True, job.applied, job.memo)

    def unsave(self, job: Job) -> None:
        self.storage.unsave(job.key)
        job.interested, job.applied, job.memo, job.saved = False, False, "", False
        self._sync(job)

    def _sync(self, job: Job) -> None:
        """두 목록의 같은 공고가 같은 기록을 보이게 하고, 저장 목록에 이번 실행의 통근·평점을 붙인다."""
        for other in self.latest:
            if other.key == job.key and other is not job:
                other.interested, other.applied, other.memo, other.saved = (
                    job.interested, job.applied, job.memo, job.saved)
        self.saved = self.storage.load_saved()
        live = {j.key: j for j in self.latest}
        for saved in self.saved:
            if saved.key in live:
                current = live[saved.key]
                saved.commute = current.commute or saved.commute
                saved.geo = current.geo
                saved.rating = current.rating or saved.rating
            else:
                self._attach_transit(saved)

    # ---------- 보기 ----------
    def view(self, which: str, sort_key: str = "deadline", only_within_commute: bool = False,
             now: Optional[datetime] = None) -> list[Job]:
        """which: latest | saved. only_within_commute면 대중교통 시간이 최대 통근 시간을 넘는 공고를 뺀다."""
        jobs = self.latest if which == "latest" else self.saved
        if only_within_commute and self.settings.max_commute_min:
            limit = self.settings.max_commute_min
            # 소요시간을 모르는 공고는 빼지 않는다
            jobs = [j for j in jobs if not (j.commute and j.commute.transit_min is not None
                                            and j.commute.transit_min > limit)]
        return sort_jobs(list(jobs), sort_key, now=now or datetime.now())

    # ---------- 통근 ----------
    def ensure_home(self) -> tuple[Optional[Geo], str]:
        """출발지 좌표와 오류 문구. 좌표는 한 번 구하면 다시 묻지 않는다."""
        if not self.settings.home_address.strip():
            return None, "설정 탭에서 출발지를 입력하세요."
        if not config.KAKAO_REST_API_KEY:
            return None, "카카오 API 키가 없습니다. 설정 탭에서 키를 입력하고 '설정 저장'을 누르세요."
        if self.home is None:
            try:
                self.home = self.locator.locate_home(self.settings.home_address)
            except Exception as e:
                return None, f"출발지 변환 실패: {e}"
            if self.home is None:
                return None, f"출발지 '{self.settings.home_address}'를 찾지 못했습니다."
        return self.home, ""

    def fill_straight(self, jobs: list[Job]) -> str:
        """근무지 위치와 직선거리를 채운다. 문제가 있으면 오류 문구를 돌려준다."""
        self.locator.reset()   # 계산할 때마다 새로 시도 (지난번 실패로 막아 둔 것을 풂)
        home, err = self.ensure_home()
        if not home:
            return err
        fill_straight(jobs, home, self.locator)
        if self.locator.blocked:
            return f"근무지 위치 찾기를 중간에 멈췄습니다 ({STATUS_TEXT.get(self.locator.blocked, self.locator.blocked)}). 키·인터넷 연결을 확인하세요."
        return ""

    def clear_commute(self) -> None:
        """출발지가 바뀌면 두 목록의 통근 결과를 지운다. (근무지 좌표는 그대로 두어 다시 찾지 않는다)"""
        for job in self.latest + self.saved:
            job.commute = None
        self.transit_done.clear()

    @staticmethod
    def needs_transit(job: Job) -> bool:
        """아직 대중교통을 조회하지 않은 공고인지. 이미 시간을 구했거나, 다시 물어도 결과가 같은
        '경로 없음'·'주소 확인 불가'는 건너뛴다. (조회 실패·한도 초과·키 없음은 다시 시도)"""
        c = job.commute
        if c is None:
            return True
        return c.transit_min is None and c.status not in ("no_route", "no_address")

    def transit_targets(self, jobs: list[Job], limit: Optional[int] = None) -> tuple[list[Job], int]:
        """(조회할 공고, 이미 조회해서 건너뛴 수). limit이 있으면 아직 조회하지 않은 공고 중 앞에서부터 그만큼."""
        todo = [j for j in jobs if self.needs_transit(j)]
        skipped = len(jobs) - len(todo)
        return (todo[:limit] if limit else todo), skipped

    def fill_transit(self, jobs: list[Job]) -> str:
        """대중교통 소요시간을 조회하고 결과 문구를 돌려준다."""
        self.locator.reset()
        home, err = self.ensure_home()
        if not home:
            return err
        fill_straight(jobs, home, self.locator)   # 좌표가 있는 공고는 API 없이 거리만 다시 계산
        fill_transit(jobs, home, self.client)
        for job in jobs:
            if job.commute and not self.needs_transit(job):
                self.transit_done[job.key] = (job.geo, job.commute)
        used = self.client.counter.used_today()
        return f"대중교통 {len(jobs)}건 조회 · 오늘 사용 {used}/{self.client.counter.limit}건"

    # ---------- 평점 ----------
    def rating_targets(self, jobs: list[Job], force: bool = False) -> list[str]:
        """조회할 회사명(중복 없이). force=False면 이번 실행에서 이미 조회한 회사는 건너뛴다."""
        names = []
        for j in jobs:
            if not j.company or j.company in names:
                continue
            if not force and j.company in self.ratings:
                continue
            names.append(j.company)
        return names

    def apply_rating(self, name: str, result) -> None:
        """한 회사의 조회 결과를 두 목록에 반영하고, 저장 공고의 기업이면 DB에도 남긴다.
        실패한 조회는 이전에 성공한 평점을 지우지 않는다."""
        prev = self.ratings.get(name) or self.storage.company_rating(name)
        if result.rating_status != "ok" and prev and prev.rating is not None:
            prev.rating_status = result.rating_status
            result = prev
        self.ratings[name] = result
        self.storage.update_company_rating(name, result)
        for j in self.latest + self.saved:
            if j.company == name:
                j.rating = result

    # ---------- 링크 ----------
    def route_url(self, job: Job) -> Optional[str]:
        """카카오맵 길찾기 링크. 출발지·근무지 좌표를 모르면 None."""
        if not (self.home and job.geo):
            return None
        return (f"https://map.kakao.com/link/from/{quote('출발지')},{self.home.lat},{self.home.lng}"
                f"/to/{quote(job.company or '근무지')},{job.geo.lat},{job.geo.lng}")

    @staticmethod
    def blind_url(job: Job, aliases: dict) -> str:
        """조회한 블라인드 페이지, 없으면 별칭(또는 회사명)으로 만든 주소."""
        from scraper.blind import company_url
        if job.rating and job.rating.blind_url:
            return job.rating.blind_url
        return company_url(aliases.get(job.company, job.company))

    # ---------- 내보내기 ----------
    def export(self, path: Path | str, today: Optional[date] = None) -> Path:
        now = datetime.combine(today, datetime.min.time()) if today else datetime.now()
        return export_xlsx(self.view("saved", now=now), path, now=now)
