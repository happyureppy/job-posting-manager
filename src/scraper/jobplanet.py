"""잡플래닛 기업 평점·리뷰 수.

robots.txt가 검색(/search)을 막으므로, 공개 사이트맵(리뷰 많은 순)으로 '회사 이름 → 번호' 목록을 만들어
데이터 폴더에 30일 보관하고, 찾는 회사가 다 나오면 남은 사이트맵은 받지 않는다.
평점은 리뷰 페이지 앞부분의 og:title만 받아 읽는다. 형식은 두 가지다.
  '삼성전자(주) 2026년 기업정보 | 기업리뷰 11,534건, 3.8 리뷰평점'
  '현대오토에버 기업리뷰 1,070건 · 평점 3.5 | 잡플래닛'
로그인해야 보이는 리뷰 본문은 수집하지 않는다.
"""
from __future__ import annotations

import gzip
import html
import json
import re
import time
import zlib
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote

import config
from models import Company, now_iso

ORIGIN = "https://www.jobplanet.co.kr"
SITEMAP_URL = ORIGIN + "/sitemap.xml"
REVIEWS_URL = ORIGIN + "/companies/{id}/reviews"
SEARCH_URL = ORIGIN + "/search?query={q}"
INDEX_DAYS = 30
SITEMAP_BATCH = 3

_LEGAL = re.compile(r"\(주\)|㈜|주식회사|\(유\)|유한책임회사|유한회사|\(재\)|재단법인|\(사\)|사단법인|농업회사법인|"
                    r"\(합\)|합자회사|\[[^\]]*\]|\([^)]*\)|^주\)|\(주$")
_COUNT = re.compile(r"기업리뷰\s*([\d,]+)\s*건")
_RATING = re.compile(r"(\d(?:\.\d+)?)\s*리뷰평점|평점\s*(\d(?:\.\d+)?)")
_NAME_END = re.compile(r"\s+20\d{2}년\s*기업정보|\s*기업리뷰")
INDEX_VERSION = 2
_SPELL = dict(zip("abcdefghijklmnopqrstuvwxyz",
                  ["에이", "비", "씨", "디", "이", "에프", "지", "에이치", "아이", "제이", "케이", "엘", "엠", "엔", "오",
                   "피", "큐", "알", "에스", "티", "유", "브이", "더블유", "엑스", "와이", "지"]))


def company_key(name: str) -> str:
    """회사명 비교용 열쇠: 법인 표기·괄호·기호·공백을 빼고 소문자로."""
    return re.sub(r"[^0-9a-z가-힣]", "", _LEGAL.sub("", (name or "").strip()).lower())


def spelled_key(name: str) -> str:
    """영문을 한글 읽기로 바꾼 열쇠 ('신세계I&C' → '신세계아이앤씨'). 영문이 없으면 빈 값."""
    base = _LEGAL.sub("", (name or "").strip()).lower()
    if not re.search(r"[a-z]", base):
        return ""
    base = base.replace("&", "앤")
    return company_key("".join(_SPELL.get(ch, ch) for ch in base))


def search_page(name: str) -> str:
    """사람이 직접 찾아볼 때 여는 잡플래닛 검색 주소."""
    return SEARCH_URL.format(q=quote(name or "", safe=""))


def parse_og_title(text: str) -> Optional[dict]:
    """og:title → {name, count, rating}. 형식이 다르면 None."""
    text = html.unescape(text or "").strip()
    m = _COUNT.search(text)
    if not m:
        return None
    r = _RATING.search(text, m.end())
    rating = float(r.group(1) or r.group(2)) if r else None
    return {"name": _NAME_END.split(text, 1)[0].strip(), "count": int(m.group(1).replace(",", "")), "rating": rating}


class CompanyIndex:
    """'회사 열쇠 → [번호, 리뷰 있음]' 목록. 받은 사이트맵까지만 들어 있고 나머지는 필요할 때 더 받는다."""
    def __init__(self, path: Optional[Path] = None, today: Optional[datetime] = None):
        self.path = Path(path or config.DATA_DIR / "jobplanet_index.json.gz")
        self.today = today or datetime.now()
        self.built = self.today.date().isoformat()
        self.files: list[str] = []
        self.done = 0
        self.ids: dict[str, list] = {}

    @property
    def complete(self) -> bool:
        return bool(self.files) and self.done >= len(self.files)

    @classmethod
    def load(cls, path: Optional[Path] = None, today: Optional[datetime] = None) -> "CompanyIndex":
        """저장해 둔 목록을 읽는다. 없거나 깨졌거나 30일이 지났으면 빈 목록."""
        idx = cls(path, today)
        try:
            data = json.loads(gzip.decompress(idx.path.read_bytes()).decode("utf-8"))
            built = datetime.fromisoformat(data["built"])
            if data.get("v") == INDEX_VERSION and idx.today - built <= timedelta(days=INDEX_DAYS):
                files, done, ids = data["files"], data["done"], data["ids"]
                if (isinstance(files, list) and all(isinstance(f, str) for f in files)
                        and type(done) is int and 0 <= done <= len(files) and isinstance(ids, dict)
                        and all(isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) for v in ids.values())):
                    idx.built, idx.files, idx.done, idx.ids = data["built"], files, done, ids
        except (OSError, EOFError, zlib.error, ValueError, KeyError, TypeError):
            pass
        return idx

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"v": INDEX_VERSION, "built": self.built, "files": self.files, "done": self.done, "ids": self.ids}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False).encode("utf-8"), 6))
        tmp.replace(self.path)

    def add(self, rows) -> None:
        """사이트맵의 [번호, 이름, 리뷰 있음]을 넣는다. 같은 이름이면 먼저 나온(리뷰 많은) 회사를 남긴다."""
        for row in rows or []:
            if not isinstance(row, (list, tuple)) or len(row) < 2:
                continue
            key = company_key(str(row[1]))
            has = 1 if len(row) < 3 or row[2] else 0
            # 사이트맵은 리뷰 많은 순이라 먼저 나온 회사를 남기되, 리뷰 없는 회사보다는 있는 회사를 쓴다
            if key and (key not in self.ids or (has and not self.ids[key][1])):
                self.ids[key] = [str(row[0]), has]

    def find(self, name: str) -> Optional[list]:
        """회사명으로 [번호, 리뷰 있음]. 그대로 못 찾으면 영문을 한글 읽기로 바꿔 한 번 더."""
        for key in (company_key(name), spelled_key(name)):
            if key and key in self.ids:
                return self.ids[key]
        return None


_shared: dict = {}


def shared_index() -> CompanyIndex:
    """실행 중에는 목록을 한 번만 읽어 계속 쓴다 (30일이 지나면 다시 읽는다)."""
    path = config.DATA_DIR / "jobplanet_index.json.gz"
    idx = _shared.get(path)
    if idx is None or datetime.now() - datetime.fromisoformat(idx.built) > timedelta(days=INDEX_DAYS):
        idx = _shared[path] = CompanyIndex.load(path)
    return idx


def set_sitemap_files(idx: CompanyIndex, index_xml: str) -> None:
    """사이트맵 목록에서 회사 사이트맵 파일 주소만 고른다."""
    idx.files = re.findall(r"<loc>\s*(https?://[^<]*comp-sitemap-\d+\.xml)\s*</loc>", index_xml or "")
    idx.done = 0


def find_ids(driver, names: list[str], log=print, stop: Callable[[], bool] = lambda: False,
             index: Optional[CompanyIndex] = None) -> dict[str, Optional[list]]:
    """회사명 → [번호, 리뷰 있음] (못 찾으면 None). 목록에 없는 이름이 있을 때만 사이트맵을 더 받는다."""
    from scraper.common import fetch_many
    idx = index or shared_index()
    missing = {n for n in names if company_key(n) and idx.find(n) is None}
    if missing and not idx.complete and not stop():
        if not idx.files:
            results = fetch_many(driver, ORIGIN, [SITEMAP_URL], "text", gap=0, timeout=20)
            set_sitemap_files(idx, results[0].get("value", "") if results else "")
            if not idx.files:
                log("잡플래닛 사이트맵 목록을 받지 못했습니다. 다음 조회 때 다시 시도합니다.")
                return {n: idx.find(n) for n in names}
            log(f"잡플래닛 회사 목록을 준비합니다 (처음 한 번, 사이트맵 최대 {len(idx.files)}개 · 1분 안팎)")
        while missing and not idx.complete and not stop():
            chunk = idx.files[idx.done:idx.done + SITEMAP_BATCH]
            results = fetch_many(driver, ORIGIN, chunk, "jp_sitemap", gap=0.5, timeout=40)
            got = [r for r in results if "value" in r]
            for r in got:
                idx.add(r["value"])
            if len(got) < len(chunk):
                log("잡플래닛 사이트맵 일부를 받지 못해 다음에 이어서 받습니다.")
                break
            idx.done += len(chunk)
            missing = {n for n in missing if idx.find(n) is None}
            log(f"잡플래닛 회사 목록 {idx.done}/{len(idx.files)} (회사 {len(idx.ids):,}곳, 못 찾은 회사 {len(missing)}곳)")
        idx.save()
    return {n: idx.find(n) for n in names}


def to_company(name: str, company_id: Optional[str], og: Optional[str], has_reviews: bool = True) -> Company:
    """회사 번호와 og:title로 평점 결과를 만든다."""
    if not company_id:
        return Company(name=name, rating_status="no_match")
    url = REVIEWS_URL.format(id=company_id)
    if not has_reviews:
        return Company(name=name, rating_url=url, review_count=0, rating_status="no_review")
    if og is None:
        return Company(name=name, rating_url=url, rating_status="failed")
    info = parse_og_title(og)
    if info is None:
        return Company(name=name, rating_url=url, rating_status="failed")
    if not info["count"] or info["rating"] is None:
        return Company(name=name, rating_url=url, review_count=info["count"], rating_status="no_review")
    return Company(name=name, rating_url=url, rating=info["rating"], review_count=info["count"],
                   rating_status="ok", rating_at=now_iso())


def read_ratings(driver, names: list[str], log=print, stop: Callable[[], bool] = lambda: False,
                 on_result: Optional[Callable[[str, Company], None]] = None,
                 interval: float = 0.5, batch: int = 10, index: Optional[CompanyIndex] = None) -> dict[str, Company]:
    """여러 회사의 평점을 읽는다. 리뷰 0건인 회사는 페이지를 받지 않는다. 회사마다 on_result로도 알린다."""
    from scraper.common import fetch_many
    names = list(dict.fromkeys(n for n in names if n))
    out: dict[str, Company] = {}

    def done(name: str, c: Company) -> None:
        out[name] = c
        if on_result:
            on_result(name, c)

    if not names or stop():
        return out
    index = index or shared_index()
    ids = find_ids(driver, names, log=log, stop=stop, index=index)
    if stop():
        return out
    for name in names:
        hit = ids.get(name)
        if not hit:
            done(name, to_company(name, None, None) if index.complete else Company(name, rating_status="failed"))
        elif not hit[1]:
            done(name, to_company(name, hit[0], None, has_reviews=False))
    todo = [n for n in names if ids.get(n) and ids[n][1]]
    for i in range(0, len(todo), batch):
        if stop():
            break
        chunk = todo[i:i + batch]
        results = fetch_many(driver, ORIGIN, [REVIEWS_URL.format(id=ids[n][0]) for n in chunk], "og_title",
                             gap=interval, timeout=15)
        for name, res in zip(chunk, results):
            done(name, to_company(name, ids[name][0], res.get("value") if "value" in res else None))
        if i + batch < len(todo) and not stop():
            time.sleep(interval)
    return out
