"""화면 뒤의 동작 규칙: 설정, 수집 결과 반영, 저장, 통근, 평점, 내보내기.
화면(qtui)은 Controller의 메서드만 부르므로 화면 없이도 테스트할 수 있다.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote

import config
from commute import STATUS_TEXT, Locator, fill_drive, fill_straight
from export import export_xlsx
from filters import sort_jobs
from kakao_api import KakaoClient
from models import Company, Geo, Job
from pipeline import SCRAPERS, CollectSettings
from storage import Storage


@dataclass
class UiSettings:
    """설정 화면의 값 (jobs.db의 settings 표에 저장)."""
    keywords: list[str] = field(default_factory=lambda: list(config.DEFAULT_KEYWORDS))
    sources: list[str] = field(default_factory=lambda: list(SCRAPERS))
    regions: list[str] = field(default_factory=list)
    career: str = "전체"
    target_count: int = config.TARGET_COUNT
    auto_rating: bool = True
    auto_commute: bool = True
    home_address: str = ""
    max_commute_min: int = 60

    def to_collect(self) -> CollectSettings:
        return CollectSettings(keywords=list(self.keywords), sources=list(self.sources),
                               regions=list(self.regions), career=self.career,
                               target_count=self.target_count, with_rating=self.auto_rating)

    def validate(self) -> list[str]:
        errors = self.to_collect().validate()
        if self.max_commute_min < 0:
            errors.append("최대 통근 시간은 0 이상이어야 합니다.")
        return errors


class Controller:
    """최신 공고(이번 실행)와 저장 공고(jobs.db)를 들고 화면의 요청을 처리한다."""
    def __init__(self, storage: Optional[Storage] = None, client: Optional[KakaoClient] = None):
        self.storage = storage or Storage()
        self.client = client or KakaoClient()
        self.locator = Locator(self.client)
        self.latest: list[Job] = []
        self.saved: list[Job] = self.storage.load_saved()
        self.settings = self.load_settings()
        self.home: Optional[Geo] = None
        self.ratings: dict[str, Company] = {}
        self.drive_done: dict = {}

    def load_settings(self) -> UiSettings:
        """저장된 설정을 읽는다. 형식이 다른 값은 기본값으로 두고, 새로 추가된 수집 사이트는 한 번 켜 준다."""
        s = UiSettings()
        for name in s.__dataclass_fields__:
            value = self.storage.get_setting(name)
            default = getattr(s, name)
            if value is None or type(value) is not type(default):
                continue
            if isinstance(value, list) and not all(isinstance(v, str) for v in value):
                continue
            setattr(s, name, value)
        s.sources = list(dict.fromkeys(source for source in s.sources if source in SCRAPERS))
        # 이전 버전 설정에는 없던 수집 사이트는 한 번 켜 준다
        known = self.storage.get_setting("known_sources")
        changes = {}
        if self.storage.get_setting("sources") is not None:
            known = known if isinstance(known, list) else ["jobkorea", "saramin"]
            added = [x for x in SCRAPERS if x not in known and x not in s.sources]
            if added:
                s.sources.extend(added)
                changes["sources"] = s.sources
        if known != list(SCRAPERS):
            changes["known_sources"] = list(SCRAPERS)
        if changes:
            self.storage.set_settings(changes)
        return s

    def save_settings(self, s: UiSettings) -> list[str]:
        """설정을 검사한 뒤 저장한다. 문제가 있으면 오류 문구 목록을 돌려준다."""
        errors = s.validate()
        if errors:
            return errors
        moved = s.home_address != self.settings.home_address
        self.storage.set_settings(asdict(s), clear_distances=moved)
        if moved:
            self.home = None
            self.clear_commute()
        self.settings = s
        return []

    def accept_results(self, jobs: list[Job]) -> None:
        """새 수집 결과를 최신 공고로 받고, 저장 공고·평점·이번 실행의 자동차 시간을 이어 붙인다."""
        fetched = {j.company: j.rating for j in jobs if j.company and j.rating}
        ratings = {name: self._resolve_rating(name, r) for name, r in fetched.items()}
        for job in jobs:
            job.rating = ratings.get(job.company) or self.ratings.get(job.company) or job.rating
            self._attach_drive(job)
        self.storage.refresh_jobs(jobs, ratings)
        self.ratings.update(ratings)
        self.latest = jobs
        self._reload_saved()

    def _attach_drive(self, job: Job) -> None:
        """이번 실행에서 자동차 시간을 조회한 공고면 그 결과를 붙인다."""
        if job.key in self.drive_done:
            address, location, geo, commute = self.drive_done[job.key]
            if ((job.address and job.address != address)
                    or (not job.address and job.location != location)
                    or (job.geo and job.geo != geo)):
                self.drive_done.pop(job.key)
                return
            job.geo, job.commute = job.geo or geo, commute

    def set_record(self, job: Job, interested: bool, applied: bool, memo: str) -> bool:
        """저장 표시·지원 완료·메모를 바로 저장한다. 모두 비면 저장 취소. 저장됐는지를 돌려준다."""
        updated = replace(job, interested=interested, applied=applied, memo=memo.strip())
        saved = self.storage.save_user_record(updated)
        self._sync_records([job], [updated])
        return saved

    def save_jobs(self, jobs: list[Job]) -> int:
        """'저장' 버튼: 고른 공고를 저장한다. 이미 저장된 공고는 그대로 둔다. 새로 저장한 건수."""
        new = [j for j in {j.key: j for j in jobs}.values() if not j.saved]
        if new:
            updated = [replace(j, interested=True, memo=j.memo.strip()) for j in new]
            self.storage.save_records(updated)
            self._sync_records(new, updated)
        return len(new)

    def unsave(self, job: Job) -> None:
        self.unsave_jobs([job])

    def unsave_jobs(self, jobs: list[Job]) -> None:
        if not jobs:
            return
        self.storage.unsave_many(list(dict.fromkeys(j.key for j in jobs)))
        for job in jobs:
            job.interested, job.applied, job.memo, job.saved = False, False, "", False
        self._sync_records(jobs, jobs)

    def _sync_records(self, originals: list[Job], updated: list[Job]) -> None:
        """DB 반영 후 원본과 최신 목록의 기록을 한 번에 맞춘다."""
        changes = {j.key: j for j in updated}
        for target in originals + self.latest:
            job = changes.get(target.key)
            if job is not None:
                target.interested, target.applied, target.memo, target.saved = (
                    job.interested, job.applied, job.memo, job.saved)
        self._reload_saved()

    def _reload_saved(self) -> None:
        """저장 목록에 이번 실행의 통근·평점을 붙인다."""
        self.saved = self.storage.load_saved()
        live = {j.key: j for j in self.latest}
        for saved in self.saved:
            if saved.key in live:
                current = live[saved.key]
                saved.commute = current.commute or saved.commute
                saved.geo = current.geo
                saved.rating = current.rating or saved.rating
            else:
                self._attach_drive(saved)

    def view(self, which: str, sort_key: str = "deadline", only_within_commute: bool = False,
             now: Optional[datetime] = None) -> list[Job]:
        """화면에 보일 목록. only_within_commute면 자동차 시간이 최대 통근 시간을 넘는 공고를 뺀다."""
        jobs = self.latest if which == "latest" else self.saved
        if only_within_commute and self.settings.max_commute_min:
            limit = self.settings.max_commute_min
            jobs = [j for j in jobs if not (j.commute and j.commute.drive_min is not None
                                            and j.commute.drive_min > limit)]
        return sort_jobs(jobs, sort_key, now=now or datetime.now())

    def ensure_home(self) -> tuple[Optional[Geo], str]:
        """출발지 좌표 (처음 한 번만 찾는다). 못 찾으면 (None, 오류 문구)."""
        if not self.settings.home_address.strip():
            return None, "설정에서 출발지를 입력하세요."
        if not config.KAKAO_REST_API_KEY:
            return None, "카카오 API 키가 없습니다. 설정에서 키를 입력하고 '설정 저장'을 누르세요."
        if self.home is None:
            try:
                self.home = self.locator.locate_home(self.settings.home_address)
            except Exception as e:
                return None, f"출발지 변환 실패: {e}"
            if self.home is None:
                return None, f"출발지 '{self.settings.home_address}'를 찾지 못했습니다."
        return self.home, ""

    def clear_commute(self) -> None:
        """출발지가 바뀌면 통근 결과를 지운다 (근무지 좌표는 그대로 둔다)."""
        for job in self.latest + self.saved:
            job.commute = None
        self.drive_done.clear()

    @staticmethod
    def needs_drive(job: Job) -> bool:
        """아직 자동차 시간을 조회하지 않은 공고인지 ('경로 없음'·'주소 확인 불가'는 다시 묻지 않음)."""
        c = job.commute
        if c is None:
            return True
        return c.drive_min is None and c.status not in ("no_route", "no_address")

    def drive_targets(self, jobs: list[Job], limit: Optional[int] = None) -> tuple[list[Job], int]:
        """(조회할 공고, 이미 조회해서 건너뛴 수)."""
        todo = [j for j in jobs if self.needs_drive(j)]
        skipped = len(jobs) - len(todo)
        return (todo[:limit] if limit else todo), skipped

    def fill_drive(self, jobs: list[Job], stop: Callable[[], bool] = lambda: False) -> str:
        """직선거리와 자동차 시간을 채우고 결과 문구를 돌려준다."""
        self.locator.reset()
        home, err = self.ensure_home()
        if not home:
            return err
        fill_straight(jobs, home, self.locator, stop)
        stopped = fill_drive(jobs, home, self.client, stop)
        for job in jobs:
            if job.commute and not self.needs_drive(job):
                self.drive_done[job.key] = (job.address, job.location, job.geo, job.commute)
            elif job.commute:
                self.drive_done.pop(job.key, None)
        ok = sum(1 for j in jobs if j.commute and j.commute.drive_min is not None)
        used = self.client.counter.used_today()
        msg = f"자동차 시간 {ok}/{len(jobs)}건 · 오늘 길찾기 사용 {used:,}/{self.client.counter.limit:,}건"
        if stop():
            msg += " · 사용자 요청으로 중지"
        if self.locator.blocked:
            msg += f" · 근무지 위치 찾기 중단({STATUS_TEXT.get(self.locator.blocked, self.locator.blocked)})"
        if stopped == "auth":
            msg += " · 키 권한 문제로 길찾기를 멈췄습니다. 카카오 디벨로퍼스에서 REST API 키와 카카오맵 사용 설정을 확인하세요"
        elif stopped:
            msg += f" · {STATUS_TEXT.get(stopped, stopped)}로 남은 공고는 멈췄습니다"
        return msg

    def sync_drive(self, jobs: list[Job]) -> None:
        """조회가 끝나면 두 탭에 있는 같은 공고의 좌표와 시간을 맞춘다."""
        results = {j.key: j for j in jobs}
        for job in self.latest + self.saved:
            result = results.get(job.key)
            if result and result.commute:
                job.geo, job.commute = result.geo, result.commute

    def rating_targets(self, jobs: list[Job], force: bool = False) -> list[str]:
        """평점을 조회할 회사명 (중복 없이). force=False면 이번 실행에서 조회한 회사는 건너뛴다."""
        return list(dict.fromkeys(j.company for j in jobs
                                  if j.company and (force or j.company not in self.ratings)))

    def _resolve_rating(self, name: str, result: Company) -> Company:
        """실패한 조회는 이전 평점을 지우지 않는다."""
        if result.rating_status == "ok":
            return result
        prev = self.ratings.get(name) or self.storage.company_rating(name)
        if prev and prev.rating is not None:
            return replace(prev, rating_status=result.rating_status)
        return result

    def apply_rating(self, name: str, result: Company) -> None:
        """한 회사의 평점을 두 목록에 반영하고, 저장 공고의 회사면 DB에도 남긴다."""
        result = self._resolve_rating(name, result)
        self.storage.update_company_rating(name, result)
        self.ratings[name] = result
        for j in self.latest + self.saved:
            if j.company == name:
                j.rating = result

    def route_url(self, job: Job) -> Optional[str]:
        """카카오맵 자동차 길찾기 링크 (통근 계산과 같은 좌표). 좌표를 모르면 None."""
        if not (self.home and job.geo):
            return None
        return (f"https://map.kakao.com/link/by/car/{quote('출발지')},{self.home.lat},{self.home.lng}"
                f"/{quote(job.company or '근무지', safe='')},{job.geo.lat},{job.geo.lng}")

    @staticmethod
    def rating_page(job: Job) -> str:
        """조회한 잡플래닛 리뷰 페이지, 없으면 잡플래닛 검색 화면 (사람이 직접 확인할 때)."""
        from scraper.jobplanet import search_page
        if job.rating and job.rating.rating_url:
            return job.rating.rating_url
        return search_page(job.company)

    def export(self, path: Path | str, today: Optional[date] = None) -> Path:
        """저장 공고를 Excel로 내보낸다."""
        now = datetime.combine(today, datetime.min.time()) if today else datetime.now()
        return export_xlsx(self.view("saved", now=now), path, now=now)
