"""한 번의 수집: 사이트별 검색 → 중복 제거·조건 필터 → 상세 보완 → 잡플래닛 평점.

잡코리아 검색만 페이지를 열어 읽고, 나머지는 페이지를 그리지 않고 HTML·JSON만 받는다.
통근 계산은 화면 쪽(controller)에서 한다.
"""
from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Optional

import config
from errlog import is_dead_session, log_exception, short
from filters import PostingIndex, apply_filters, merge_cross_site, passes, sort_jobs
from models import SITE_NAMES, Company, Job

Log = Callable[[str], None]
Stop = Callable[[], bool]
SCRAPERS = ("jobkorea", "saramin", "incruit", "catch")


def _module(source: str):
    """사이트 이름 → 수집 모듈 (selenium은 수집할 때만 불러온다)."""
    from scraper import catch, incruit, jobkorea, saramin
    return {"jobkorea": jobkorea, "saramin": saramin, "incruit": incruit, "catch": catch}[source]


@dataclass
class CollectSettings:
    """한 번의 수집 조건."""
    keywords: list[str] = field(default_factory=lambda: list(config.DEFAULT_KEYWORDS))
    sources: list[str] = field(default_factory=lambda: list(SCRAPERS))
    regions: list[str] = field(default_factory=list)
    career: str = "전체"
    target_count: int = config.TARGET_COUNT
    max_pages: int = config.MAX_PAGES_PER_KEYWORD
    with_rating: bool = False

    def validate(self) -> list[str]:
        errors = []
        if not any(k.strip() for k in self.keywords):
            errors.append("검색어를 하나 이상 입력하세요.")
        if not any(s in SCRAPERS for s in self.sources):
            errors.append("수집할 사이트를 하나 이상 고르세요.")
        low, high = config.TARGET_COUNT_MIN, config.TARGET_COUNT_MAX
        if not low <= int(self.target_count) <= high:
            errors.append(f"수집 건수는 {low}~{high} 사이로 입력하세요.")
        return errors

    def filter(self, jobs: list[Job], today: date) -> list[Job]:
        return apply_filters(jobs, today, regions=self.regions, career=self.career)


@dataclass
class CollectResult:
    """수집 결과와 사이트·검색어별 상태, 단계별 걸린 시간."""
    jobs: list[Job]
    raw_count: int
    statuses: dict
    seconds: dict
    stopped: bool = False

    @property
    def search_errors(self) -> int:
        return sum(status in ("error", "timeout") for key, status in self.statuses.items() if ":" in key)

    @property
    def failed(self) -> bool:
        """일부 결과가 있으면 보여 주고, 전부 실패한 경우에는 직전 목록을 유지한다."""
        return not self.jobs and ("중단" in self.statuses or (
            self.raw_count == 0 and self.search_errors > 0
            and self.search_errors == sum(":" in key for key in self.statuses)))


def keyword_label(keywords: list[str]) -> str:
    """공고를 찾은 검색어들 → '임베디드·펌웨어'."""
    return "·".join(dict.fromkeys(k for k in keywords if k))


def fair_quotas(target: int, sources: list, counts: dict, exhausted: set) -> dict:
    """목표 건수를 묶음끼리 고르게 나누고, 더 가져올 공고가 없는 묶음의 모자란 몫은 남은 묶음에 다시 나눈다."""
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
    """수집이 끝난 뒤의 몫: 모자란 묶음은 가진 만큼만 두고, 남는 몫을 공고가 남는 묶음에 준다."""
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
    """마감 임박순으로 정렬된 공고에서 묶음별 몫만큼 앞에서부터 고른다."""
    taken: dict = {}
    out = []
    for job in jobs:
        g = group(job)
        if taken.get(g, 0) < quota.get(g, 0):
            taken[g] = taken.get(g, 0) + 1
            out.append(job)
    return out[:target]


def nested_quotas(target: int, groups: list, counts: dict, exhausted: set, final: bool = False) -> dict:
    """(사이트, 검색어) 묶음의 몫을 검색어 → 사이트 두 단계로 나눈다.
    모자란 사이트의 몫은 같은 검색어의 다른 사이트가 먼저 채우고, 검색어 전체가 모자랄 때만 다른 검색어로 넘어간다.
    """
    if not groups:
        return {}
    members: dict = {}
    for group in groups:
        members.setdefault(group[1], []).append(group)
    keywords = list(members)
    kw_counts = {k: sum(counts.get(g, 0) for g in members[k]) for k in keywords}
    if final:
        kw_quota = final_quotas(target, keywords, kw_counts)
        out: dict = {}
        for k in keywords:
            out.update(final_quotas(kw_quota[k], members[k], counts))
        return out
    kw_exhausted = {k for k in keywords if all(g in exhausted for g in members[k])}
    kw_quota = fair_quotas(target, keywords, kw_counts, kw_exhausted)
    out = {}
    for k in keywords:
        out.update(fair_quotas(kw_quota[k], members[k], counts, exhausted))
    return out


class _Pool:
    """검색으로 받은 공고를 모으면서 새로 받은 공고만 조건 검사한다.
    다른 사이트에 이미 있는 같은 공고는 바로 합쳐 몫과 상세 조회를 아낀다.
    """
    def __init__(self, settings: "CollectSettings", today: date):
        self.today, self.regions, self.career = today, list(settings.regions), settings.career
        self.by_key: dict = {}
        self.by_posting = PostingIndex()
        self.accepted: list[Job] = []
        self.merged = 0

    def add(self, found: list[Job]) -> None:
        for job in found:
            kept = self.by_key.get(job.key)
            if kept is not None:
                kept.keywords += [kw for kw in job.keywords if kw not in kept.keywords]
                continue
            self.by_key[job.key] = job
            if not passes(job, self.today, self.regions, self.career):
                continue
            other = self.by_posting.add(job)
            if other is not job:
                self.by_key[job.key] = other
                self.merged += 1
                continue
            self.accepted.append(job)

    def jobs(self) -> list[Job]:
        return sort_jobs(self.accepted, "deadline")


class _Pacer:
    """같은 사이트에 다시 요청하기 전 최소 간격을 지킨다. 다른 사이트를 다녀오는 동안 채워졌으면 기다리지 않는다."""
    def __init__(self, interval: float, clock=time.monotonic, sleep=time.sleep):
        self.interval, self.clock, self.sleep = interval, clock, sleep
        self.last: dict[str, float] = {}

    def wait(self, site: str) -> None:
        if site in self.last:
            left = self.interval - (self.clock() - self.last[site])
            if left > 0:
                self.sleep(left)
        self.last[site] = self.clock()


class _Browser:
    """수집에 쓰는 Chrome 하나. 창이 닫히거나 연결이 끊기면 정해진 횟수까지 새 창으로 이어간다."""
    def __init__(self, driver, log: Log, max_renew: int = 2):
        self.own = driver is None
        self.driver = driver
        self.log, self.renew_left = log, max_renew
        if self.own:
            self.driver = self._make()

    @staticmethod
    def _make():
        from scraper.driver import make_driver
        return make_driver()

    def run(self, where: str, fn, default):
        """fn(driver)를 실행한다. 세션이 끊기면 새 창으로 다시, 그 밖의 오류는 기록하고 default를 돌려준다."""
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


def _search(settings: CollectSettings, browser: _Browser, today: date, log: Log, stop: Stop,
            raw: list[Job], statuses: dict) -> list[Job]:
    """(사이트, 검색어) 묶음을 번갈아 한 페이지씩 가져오면서 몫이 찬 묶음은 건너뛴다.
    받은 공고는 raw에 쌓고, 조건에 맞는 공고를 묶음별 몫만큼 골라 돌려준다.
    """
    target = int(settings.target_count)
    keywords = list(dict.fromkeys(k.strip() for k in settings.keywords if k.strip()))
    sources = list(dict.fromkeys(s for s in settings.sources if s in SCRAPERS))
    groups = [(s, kw) for kw in keywords for s in sources]
    first_kw = keywords[0] if keywords else ""
    keyword_set = set(keywords)

    def group_of(job: Job) -> tuple[str, str]:
        kw = next((k for k in job.keywords if k in keyword_set), first_kw)
        return job.source, kw

    def label(g) -> str:
        return f"{SITE_NAMES[g[0]]}·{g[1]}"

    pool = _Pool(settings, today)
    pacer = _Pacer(config.REQUEST_INTERVAL_SEC)
    next_page = dict.fromkeys(groups, 1)
    exhausted: set = set()
    seen: dict[tuple[str, str], set] = {}
    counts = Counter()
    quota = nested_quotas(target, groups, counts, exhausted)
    log("검색어·사이트별 몫: " + ", ".join(f"{label(g)} {quota[g]}건" for g in groups)
        + " (번갈아 요청, 모자란 몫은 같은 검색어의 다른 사이트가 먼저 채움)")

    # 몫을 채워 기다린 묶음도 재배분 후에는 마지막으로 읽은 페이지부터 이어 간다.
    while settings.max_pages > 0 and not stop():
        pending = [g for g in groups if g not in exhausted and counts[g] < quota[g]]
        if not pending:
            break
        for g in pending:
            if stop():
                break
            if counts[g] >= quota[g]:
                continue
            page = next_page[g]
            source, kw = g
            mod = _module(source)
            pacer.wait(source)
            if stop():
                break
            found, status = browser.run(
                f"{source} 검색 '{kw}' {page}페이지",
                lambda d, mod=mod, kw=kw, page=page: mod.search(
                    d, kw, "", today, timeout=config.PAGE_TIMEOUT_SEC, log=log, start=page),
                ([], "error"))
            got_before = seen.setdefault(g, set())
            new_keys = {j.key for j in found} - got_before
            # 마지막 페이지를 넘기면 같은 페이지를 다시 보여주는 사이트가 있어, 새 공고가 없으면 끝으로 본다
            if status == "ok" and found and not new_keys:
                status = "last"
            got_before |= new_keys
            statuses[f"{source}:{kw}"] = status
            raw.extend(found)
            before = len(pool.accepted)
            pool.add(found)
            counts.update(group_of(job) for job in pool.accepted[before:])
            next_page[g] += 1
            if status != "ok" or page >= settings.max_pages:
                exhausted.add(g)
                quota = nested_quotas(target, groups, counts, exhausted)
            got = sum(min(counts[x], quota[x]) for x in groups)
            per_site = ", ".join(
                f"{SITE_NAMES[s]} {sum(min(counts[x], quota[x]) for x in groups if x[0] == s)}"
                f"/{sum(quota[x] for x in groups if x[0] == s)}" for s in sources)
            log(f"[{label(g)}] {page}페이지 {len(found)}건 → 조건에 맞는 공고 {got}/{target} ({per_site})")

    # 페이지 상한이나 중지로 끝났어도 남는 묶음의 공고로 모자란 묶음의 몫을 채운다
    jobs = pick_fair(pool.jobs(), target, nested_quotas(target, groups, counts, exhausted, final=True),
                     group=group_of)
    if pool.merged:
        log(f"여러 사이트에 같이 올라온 공고 {pool.merged}건은 하나로 합쳤습니다.")
    by_kw = {kw: sum(1 for j in jobs if group_of(j)[1] == kw) for kw in keywords}
    by_site = {s: sum(1 for j in jobs if j.source == s) for s in sources}
    log("검색어별 결과: " + ", ".join(f"{kw} {n}건" for kw, n in by_kw.items())
        + " / 사이트별: " + ", ".join(f"{SITE_NAMES[s]} {n}건" for s, n in by_site.items()))
    failed = [st for key, st in statuses.items() if ":" in key and st in ("error", "timeout")]
    if not raw and failed and len(failed) == len([k for k in statuses if ":" in k]):
        log("모든 검색 페이지를 열지 못했습니다. 인터넷 연결과 Chrome을 확인하세요. "
            f"(자세한 내용: {config.data_path_text('logs', 'error_날짜.log')})")
    elif len(jobs) < target:
        log(f"조건에 맞는 공고가 {len(jobs)}건이라 목표 {target}건보다 적습니다. (검색어를 늘리거나 조건을 넓혀 보세요)")
    log(f"수집 {len(raw)}건 → 중복 제거·필터 후 {len(jobs)}건")
    return jobs


def _fill_details(settings: CollectSettings, jobs: list[Job], browser: _Browser, today: date,
                  log: Log, stop: Stop) -> list[Job]:
    """사이트마다 상세를 묶어 받아 주소·마감 시각 등을 보탠 뒤 다시 거르고 같은 공고를 합친다."""
    ok = done = 0
    total = len(jobs)
    for source in dict.fromkeys(j.source for j in jobs):
        if stop():
            break
        mine = [j for j in jobs if j.source == source]
        mod = _module(source)
        ok += browser.run(f"{source} 상세 {len(mine)}건",
                          lambda d, mod=mod, mine=mine: mod.fill_details(d, mine, stop=stop), 0)
        if stop():
            break
        done += len(mine)
        log(f"상세 확인 {done}/{total} ({SITE_NAMES[source]} {len(mine)}건)")
    jobs = settings.filter(jobs, today)
    before = len(jobs)
    jobs = merge_cross_site(jobs)
    if before != len(jobs):
        log(f"여러 사이트에 같이 올라온 공고 {before - len(jobs)}건을 합쳤습니다.")
    log(f"상세 확인 {ok}/{total}건 성공 → {len(jobs)}건")
    return jobs


def _read_ratings(settings: CollectSettings, jobs: list[Job], browser: _Browser, log: Log, stop: Stop) -> None:
    """회사마다 한 번씩 잡플래닛 평점을 읽어 공고에 붙인다."""
    from scraper import jobplanet
    names = list(dict.fromkeys(j.company for j in jobs if j.company))
    if not names:
        return
    log(f"잡플래닛 평점 조회: {len(names)}개 회사")
    ratings = browser.run(
        "잡플래닛 평점",
        lambda d: jobplanet.read_ratings(d, names, log=log, stop=stop, interval=config.RATING_INTERVAL_SEC), {})
    stopped = stop()
    for job in jobs:
        if job.company and (not stopped or job.company in ratings):
            job.rating = ratings.get(job.company) or Company(job.company, rating_status="failed")
    ok = sum(1 for r in ratings.values() if r.rating_status == "ok")
    no_match = sum(1 for r in ratings.values() if r.rating_status == "no_match")
    log(f"잡플래닛 평점: {len(names)}개 회사 중 {ok}곳 확인, {no_match}곳은 잡플래닛에서 찾지 못함('기업 확인 필요')")


def collect(settings: CollectSettings, today: Optional[date] = None, log: Log = print,
            driver=None, stop: Stop = lambda: False) -> CollectResult:
    """수집 전체. driver를 주면 그 창을 쓰고(닫지 않음), 없으면 Chrome을 새로 연다.
    stop()이 True면 가능한 곳에서 멈추고, 중간에 더 진행할 수 없어도 그때까지 모은 공고는 돌려준다.
    """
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

        if settings.with_rating and not stop():
            started = time.perf_counter()
            _read_ratings(settings, jobs, browser, log, stop)
            seconds["rating"] = round(time.perf_counter() - started, 1)
    except Exception as e:
        path = log_exception("수집 중단", e)
        log(f"수집을 중단했습니다: {short(e)} (자세한 내용: {path.name}). 그때까지 모은 공고를 보여줍니다.")
        if not jobs and raw:
            jobs = merge_cross_site(settings.filter(raw, today))[:settings.target_count]
        statuses["중단"] = short(e)
    finally:
        browser.quit()
    for job in jobs:
        job.field_name = keyword_label(job.keywords)
    return CollectResult(jobs=jobs, raw_count=len(raw), statuses=statuses, seconds=seconds, stopped=stop())
