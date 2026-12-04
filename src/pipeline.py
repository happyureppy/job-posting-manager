"""한 번의 수집 흐름: 사이트별 검색 → 중복 제거·조건 필터 → 상세 페이지 보완 → 블라인드 평점.

화면의 '수집 시작'이 collect()를 부른다. 통근 거리는 화면 쪽(gui/controller.py)에서 계산한다.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Optional

import config
from errlog import is_dead_session, log_exception, short
from filters import apply_filters, merge_cross_site
from models import SITE_NAMES, Company, Job

Log = Callable[[str], None]
Stop = Callable[[], bool]
SCRAPERS = ("jobkorea", "saramin")


def _module(source: str):
    """사이트 이름 → 스크레이퍼 모듈 (selenium은 수집할 때만 불러온다)."""
    from scraper import jobkorea, saramin
    return {"jobkorea": jobkorea, "saramin": saramin}[source]


@dataclass
class CollectSettings:
    keywords: list[str] = field(default_factory=lambda: list(config.DEFAULT_KEYWORDS))
    sources: list[str] = field(default_factory=lambda: list(SCRAPERS))
    regions: list[str] = field(default_factory=list)
    career: str = "전체"
    target_count: int = config.TARGET_COUNT   # 조건에 맞는 공고가 이만큼 모이면 멈춘다
    max_pages: int = config.MAX_PAGES_PER_KEYWORD
    with_blind: bool = False
    blind_aliases: dict = field(default_factory=dict)

    def validate(self) -> list[str]:
        errors = []
        if not [k for k in self.keywords if k.strip()]:
            errors.append("검색어를 하나 이상 입력하세요.")
        if not [s for s in self.sources if s in SCRAPERS]:
            errors.append("수집할 사이트를 하나 이상 고르세요.")
        low, high = config.TARGET_COUNT_MIN, config.TARGET_COUNT_MAX
        if not low <= int(self.target_count) <= high:
            errors.append(f"수집 건수는 {low}~{high} 사이로 입력하세요.")
        return errors

    def filter(self, jobs: list[Job], today: date) -> list[Job]:
        return apply_filters(jobs, today, regions=self.regions, career=self.career)


@dataclass
class CollectResult:
    jobs: list[Job]
    raw_count: int
    statuses: dict      # '사이트:검색어' → ok | last_page | error ...
    seconds: dict       # 단계별 걸린 시간


def keyword_label(keywords: list[str]) -> str:
    """공고를 찾은 검색어들 → '임베디드·펌웨어'."""
    return "·".join(dict.fromkeys(k for k in keywords if k))


# ---------------- 몫 나누기 ----------------
# 몫은 (사이트, 검색어) 묶음마다 나눈다. 아래 함수들은 묶음 이름이 무엇이든 똑같이 동작한다.

def fair_quotas(target: int, sources: list, counts: dict, exhausted: set) -> dict:
    """묶음별 몫. 처음엔 고르게 나누고(15건·2묶음 → 8, 7), 더 가져올 공고가 없는 묶음의
    모자란 몫은 아직 가져올 수 있는 묶음들에 다시 나눠 준다."""
    if not sources:
        return {}
    n = len(sources)
    quota = {s: target // n + (1 if i < target % n else 0) for i, s in enumerate(sources)}
    for _ in range(n):
        short_sites = [s for s in sources if s in exhausted and counts.get(s, 0) < quota[s]]
        spare = sum(quota[s] - counts.get(s, 0) for s in short_sites)
        if spare <= 0:
            break
        for s in short_sites:
            quota[s] = counts.get(s, 0)
        takers = [s for s in sources if s not in exhausted]
        if not takers:
            break
        for i, s in enumerate(takers):
            quota[s] += spare // len(takers) + (1 if i < spare % len(takers) else 0)
    return quota


def final_quotas(target: int, sources: list, counts: dict) -> dict:
    """수집이 끝난 뒤의 몫: 고르게 나누되, 모자란 묶음은 가진 만큼만 두고 남는 몫을 공고가 남는 묶음에 준다."""
    quota = fair_quotas(target, sources, counts, set())
    for _ in range(len(sources)):
        spare = sum(quota[s] - counts.get(s, 0) for s in sources if counts.get(s, 0) < quota[s])
        takers = [s for s in sources if counts.get(s, 0) > quota[s]]
        if spare <= 0 or not takers:
            break
        for s in sources:
            quota[s] = min(quota[s], counts.get(s, 0))
        for i, s in enumerate(takers):
            quota[s] += spare // len(takers) + (1 if i < spare % len(takers) else 0)
    return quota


def pick_fair(jobs: list[Job], target: int, quota: dict, group=lambda j: j.source) -> list[Job]:
    """묶음별로 앞에서부터 몫만큼 뽑는다. (jobs는 마감 임박순으로 정렬된 상태)"""
    taken: dict = {}
    out = []
    for job in jobs:
        g = group(job)
        if taken.get(g, 0) < quota.get(g, 0):
            taken[g] = taken.get(g, 0) + 1
            out.append(job)
    return out[:target]


# ---------------- Chrome ----------------

class _Browser:
    """수집에 쓰는 Chrome 하나. 창이 닫히거나 연결이 끊기면 정해진 횟수까지 새 창으로 바꿔 이어간다."""

    def __init__(self, driver, log: Log, max_renew: int = 2):
        self.own = driver is None          # 직접 연 창만 닫거나 새로 연다
        self.driver = driver
        self.log, self.renew_left = log, max_renew
        if self.own:
            self.driver = self._make()

    @staticmethod
    def _make():
        from scraper.driver import make_driver
        return make_driver()

    def run(self, where: str, fn, default):
        """fn(driver)를 실행한다. 세션이 끊기면 새 창으로 다시, 그 밖의 오류는 기록하고 default를 돌려준다.
        한 단계의 실패가 전체 수집을 멈추지 않게 하려는 것."""
        while True:
            try:
                return fn(self.driver)
            except Exception as e:
                log_exception(where, e)
                dead = is_dead_session(e)
                if dead and self.own and self.renew_left > 0:
                    self.renew_left -= 1
                    self.log("Chrome 연결이 끊겨 새 창으로 다시 시작합니다.")
                    self.quit()
                    try:
                        self.driver = self._make()
                    except Exception as e2:
                        log_exception("Chrome 다시 시작", e2)
                        raise
                    continue
                if dead:
                    raise
                self.log(f"{where}: {short(e)} → 건너뜀")
                return default

    def quit(self) -> None:
        if self.own and self.driver is not None:
            try:
                self.driver.quit()
            except Exception:
                pass


# ---------------- 단계 ----------------

def _search(settings: CollectSettings, browser: _Browser, today: date, log: Log, stop: Stop,
            raw: list[Job], statuses: dict) -> list[Job]:
    """(사이트, 검색어) 묶음마다 몫을 나누고, 묶음을 번갈아 가며 한 페이지씩 가져온다.
    (잡코리아·검색어1 → 사람인·검색어1 → 잡코리아·검색어2 → … 를 한 바퀴로 페이지마다 반복)
    목표 건수가 작아도 모든 검색어·사이트를 최소 한 페이지씩 검색해 결과에 고르게 섞는다.
    몫이 찬 묶음은 건너뛰고, 공고가 모자란 묶음의 몫은 다른 묶음이 채운다.
    가져온 공고는 raw에 쌓고, 조건에 맞는 공고를 묶음별 몫만큼 골라 돌려준다."""
    target = int(settings.target_count)
    keywords = list(dict.fromkeys(k.strip() for k in settings.keywords if k.strip()))
    sources = [s for s in settings.sources if s in SCRAPERS]
    groups = [(s, kw) for kw in keywords for s in sources]
    first_kw = keywords[0] if keywords else ""

    def group_of(job: Job) -> tuple[str, str]:
        """공고가 속한 묶음: 출처와 이 공고를 처음 찾은 검색어. (여러 검색어로 찾은 공고는 한 묶음에만 센다)"""
        kw = next((k for k in job.keywords if k in keywords), first_kw)
        return job.source, kw

    def tally(jobs: list[Job]) -> dict:
        counts = {g: 0 for g in groups}
        for job in jobs:
            g = group_of(job)
            if g in counts:
                counts[g] += 1
        return counts

    def label(g) -> str:
        return f"{SITE_NAMES[g[0]]}·{g[1]}"

    active = list(groups)                                    # 아직 다음 페이지가 있는 묶음
    exhausted: set = set()                                   # 더 가져올 공고가 없는 묶음
    seen: dict[tuple[str, str], set] = {}                    # 묶음별로 이미 받은 공고
    counts = tally([])
    quota = fair_quotas(target, groups, counts, exhausted)
    jobs: list[Job] = []
    log("검색어·사이트별 몫: " + ", ".join(f"{label(g)} {quota[g]}건" for g in groups)
        + " (번갈아 요청, 모자란 몫은 다른 묶음이 채움)")

    page = 1
    while active and page <= settings.max_pages and not stop():
        for g in list(active):
            if stop():
                break
            if counts[g] >= quota[g]:
                continue
            source, kw = g
            mod = _module(source)
            found, status = browser.run(
                f"{source} 검색 '{kw}' {page}페이지",
                lambda d, mod=mod, kw=kw, page=page: mod.search(
                    d, kw, "", today, pages=1, interval=0,
                    timeout=config.PAGE_TIMEOUT_SEC, log=log, start=page),
                ([], "error"))
            got_before = seen.setdefault(g, set())
            new_keys = {j.key for j in found} - got_before
            if status == "ok" and found and not new_keys:
                # 마지막 페이지를 넘기면 같은 페이지를 다시 보여주는 사이트가 있다 → 끝난 것으로 본다
                status = "last"
            got_before |= new_keys
            statuses[f"{source}:{kw}"] = status
            raw.extend(found)
            if status != "ok":   # 마지막 페이지에 닿았거나 실패한 묶음은 더 넘기지 않는다
                active.remove(g)
                exhausted.add(g)
            jobs = settings.filter(raw, today)
            counts = tally(jobs)
            quota = fair_quotas(target, groups, counts, exhausted)
            got = sum(min(counts[x], quota[x]) for x in groups)
            per_site = ", ".join(
                f"{SITE_NAMES[s]} {sum(min(counts[x], quota[x]) for x in groups if x[0] == s)}"
                f"/{sum(quota[x] for x in groups if x[0] == s)}" for s in sources)
            log(f"[{label(g)}] {page}페이지 {len(found)}건 → 조건에 맞는 공고 {got}/{target} ({per_site})")
            time.sleep(config.REQUEST_INTERVAL_SEC)
        if all(counts[x] >= quota[x] or x in exhausted for x in groups):
            break
        page += 1

    # 페이지 상한이나 중지로 끝났을 때도 남는 묶음의 공고로 모자란 묶음의 몫을 채운다
    jobs = pick_fair(jobs, target, final_quotas(target, groups, counts), group=group_of)
    by_kw = {kw: sum(1 for j in jobs if group_of(j)[1] == kw) for kw in keywords}
    log("검색어별 결과: " + ", ".join(f"{kw} {n}건" for kw, n in by_kw.items()))
    failed = [st for key, st in statuses.items() if ":" in key and st in ("error", "timeout")]
    if not raw and failed and len(failed) == len([k for k in statuses if ":" in k]):
        # 검색이 모두 실패: 공고가 없는 것과 구분해서 알린다
        log("모든 검색 페이지를 열지 못했습니다. 인터넷 연결과 Chrome을 확인하세요. "
            "(자세한 내용: data\\logs\\error_날짜.log)")
    elif len(jobs) < target:
        log(f"조건에 맞는 공고가 {len(jobs)}건이라 목표 {target}건보다 적습니다. (검색어를 늘리거나 조건을 넓혀 보세요)")
    log(f"수집 {len(raw)}건 → 중복 제거·필터 후 {len(jobs)}건")
    return jobs


def _fill_details(settings: CollectSettings, jobs: list[Job], browser: _Browser, today: date,
                  log: Log, stop: Stop) -> list[Job]:
    """상세 페이지에서 주소·마감 시각 등을 보탠 뒤 다시 거르고, 두 사이트에 같이 올라온 공고를 합친다."""
    ok = 0
    for i, job in enumerate(jobs, 1):
        if stop():
            break
        ok += browser.run(f"상세 {job.url}", lambda d, job=job: _module(job.source).fill_detail(d, job), False)
        if i % 10 == 0:
            log(f"상세 확인 {i}/{len(jobs)}")
    total = len(jobs)
    jobs = settings.filter(jobs, today)
    before = len(jobs)
    jobs = merge_cross_site(jobs)
    if before != len(jobs):
        log(f"두 사이트에 같이 올라온 공고 {before - len(jobs)}건을 합쳤습니다.")
    log(f"상세 확인 {ok}/{total}건 성공 → {len(jobs)}건")
    return jobs


def _read_ratings(settings: CollectSettings, jobs: list[Job], browser: _Browser, log: Log, stop: Stop) -> None:
    """회사마다 한 번씩 블라인드 평점을 읽어 공고에 붙인다."""
    from scraper import blind
    cache: dict[str, Company] = {}

    def checked() -> int:
        return sum(1 for r in cache.values() if r.rating_status == "ok")

    for job in jobs:
        if stop():
            break
        if job.company and job.company not in cache:
            cache[job.company] = browser.run(
                f"블라인드 {job.company}",
                lambda d, job=job: blind.read_rating(d, job.company, settings.blind_aliases.get(job.company),
                                                     interval=config.BLIND_INTERVAL_SEC),
                Company(job.company, rating_status="failed"))
            if len(cache) % 10 == 0:
                log(f"블라인드 평점 {len(cache)}개 회사 조회 (확인 {checked()}곳)")
        job.rating = cache.get(job.company)
    log(f"블라인드 평점: {len(cache)}개 회사 중 {checked()}곳 확인 (나머지는 '기업 확인 필요' 등)")


# ---------------- 전체 흐름 ----------------

def collect(settings: CollectSettings, today: Optional[date] = None, log: Log = print,
            driver=None, stop: Stop = lambda: False) -> CollectResult:
    """driver를 주면 그 창을 쓰고(닫지 않음), 없으면 Chrome을 새로 연다. stop()이 True면 가능한 곳에서 멈춘다."""
    errors = settings.validate()
    if errors:
        raise ValueError(" ".join(errors))
    today = today or date.today()
    browser = _Browser(driver, log)
    statuses: dict = {}
    seconds: dict = {}
    raw: list[Job] = []
    jobs: list[Job] = []
    try:
        started = time.perf_counter()
        jobs = _search(settings, browser, today, log, stop, raw, statuses)
        seconds["search"] = round(time.perf_counter() - started, 1)

        started = time.perf_counter()
        jobs = _fill_details(settings, jobs, browser, today, log, stop)
        seconds["detail"] = round(time.perf_counter() - started, 1)

        if settings.with_blind:
            started = time.perf_counter()
            _read_ratings(settings, jobs, browser, log, stop)
            seconds["blind"] = round(time.perf_counter() - started, 1)
    except Exception as e:
        # Chrome을 다시 열 수 없는 등 더 진행할 수 없을 때도 그때까지 모은 공고는 돌려준다
        path = log_exception("수집 중단", e)
        log(f"수집을 중단했습니다: {short(e)} (자세한 내용: {path.name}). 그때까지 모은 공고를 보여줍니다.")
        if not jobs and raw:
            jobs = settings.filter(raw, today)
        statuses["중단"] = short(e)
    finally:
        browser.quit()
    for job in jobs:
        job.field_name = keyword_label(job.keywords)
    return CollectResult(jobs=jobs, raw_count=len(raw), statuses=statuses, seconds=seconds)
