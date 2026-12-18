"""SQLite(jobs.db) 저장 규칙.

- 저장 표시('저장' 버튼)·지원 완료·메모 중 하나라도 있는 공고만 저장하고, 모두 비면 지운다.
- 회사 평점은 회사마다 한 줄. 조회에 실패해도 이전 평점은 지우지 않는다.
- 직선거리와 위치 수준은 저장하지만 자동차 시간은 저장하지 않는다 (이용 정책).
- 파일이 깨졌으면 옆으로 옮겨 두고 새로 만든다.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Optional

import config
from models import Commute, Company, Job, now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  blind_url TEXT, rating REAL, review_count INTEGER,
  rating_status TEXT, rating_at TEXT
);
CREATE TABLE IF NOT EXISTS saved_jobs (
  source TEXT NOT NULL, job_id TEXT NOT NULL, url TEXT NOT NULL,
  title TEXT, company_id INTEGER REFERENCES companies(id),
  location TEXT, career TEXT, education TEXT, category TEXT,
  deadline TEXT, deadline_raw TEXT, deadline_time TEXT, address TEXT, field_name TEXT,
  interested INTEGER DEFAULT 0, applied INTEGER DEFAULT 0, memo TEXT DEFAULT '',
  geo_level TEXT, straight_km REAL,
  collected_at TEXT, last_seen_at TEXT,
  PRIMARY KEY (source, job_id)
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
"""

_INSERT_JOB = """
INSERT INTO saved_jobs(source, job_id, url, title, company_id, location, career, education, category,
                       deadline, deadline_raw, deadline_time, address, field_name, interested, applied,
                       memo, geo_level, straight_km, collected_at, last_seen_at)
VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
ON CONFLICT(source, job_id) DO UPDATE SET
  interested=excluded.interested, applied=excluded.applied, memo=excluded.memo"""

_REFRESH_JOB = """
UPDATE saved_jobs SET url=?, title=?, company_id=?, location=?, career=?, education=?, category=?,
       deadline=?, deadline_raw=?, deadline_time=?, address=?, geo_level=?, straight_km=?, last_seen_at=?
WHERE source=? AND job_id=?"""

_LOAD_JOBS = """
SELECT s.*, c.name AS company_name, c.blind_url, c.rating, c.review_count, c.rating_status, c.rating_at
FROM saved_jobs s LEFT JOIN companies c ON c.id = s.company_id
ORDER BY s.deadline IS NULL, s.deadline"""


def _iso(d: Optional[date]) -> Optional[str]:
    return d.isoformat() if d else None


class Storage:
    """jobs.db 하나를 열고 설정·저장 공고·회사 평점을 읽고 쓴다."""
    def __init__(self, path: Path | str = config.DB_PATH):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.recovered_from: Optional[Path] = None
        try:
            self._open(path)
        except sqlite3.DatabaseError as exc:
            # 잠금·권한·디스크 오류는 손상이 아니다. Python 3.10은 오류 코드가 없다.
            code = getattr(exc, "sqlite_errorcode", None)
            corrupt = (code & 0xff) in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB) if code is not None else str(exc) in (
                "file is not a database", "database disk image is malformed")
            if not corrupt:
                raise
            backup = path.with_name(f"{path.stem}.broken-{datetime.now():%Y%m%d-%H%M%S-%f}{path.suffix}")
            path.replace(backup)
            self.recovered_from = backup
            self._open(path)

    def _open(self, path: Path) -> None:
        """표를 만들고, 예전 형식 DB를 지금 형식으로 맞춘다."""
        self.conn = sqlite3.connect(str(path), timeout=5)
        try:
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA foreign_keys = ON")
            self.conn.executescript(SCHEMA)
            columns = {r["name"] for r in self.conn.execute("PRAGMA table_info(saved_jobs)")}
            if "deadline_time" not in columns:
                self.conn.execute("ALTER TABLE saved_jobs ADD COLUMN deadline_time TEXT")
            # 예전 블라인드 평점은 잡플래닛 평점과 섞이지 않게 비운다 (칸 이름 blind_url은 예전 그대로)
            self.conn.execute("UPDATE companies SET blind_url=NULL, rating=NULL, review_count=NULL, "
                              "rating_status=NULL, rating_at=NULL WHERE blind_url LIKE '%teamblind.com%'")
            self.conn.commit()
        except sqlite3.DatabaseError:
            self.conn.close()
            raise

    def close(self) -> None:
        self.conn.close()

    def get_setting(self, key: str, default=None):
        row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except (TypeError, ValueError):
            return default

    def set_setting(self, key: str, value) -> None:
        self.set_settings({key: value})

    def set_settings(self, values: dict, *, clear_distances: bool = False) -> None:
        """출발지가 바뀌면 이전 출발지 기준 거리도 같은 트랜잭션에서 지운다."""
        with self.conn:
            self.conn.executemany(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value WHERE value IS NOT excluded.value",
                ((k, json.dumps(v, ensure_ascii=False)) for k, v in values.items()))
            if clear_distances:
                self.conn.execute("UPDATE saved_jobs SET straight_km=NULL WHERE straight_km IS NOT NULL")

    def _company_id(self, name: str) -> Optional[int]:
        """회사 줄을 찾거나 만들어 그 번호를 돌려준다."""
        if not name:
            return None
        row = self.conn.execute("SELECT id FROM companies WHERE name=?", (name,)).fetchone()
        if row:
            return row["id"]
        return self.conn.execute("INSERT INTO companies(name) VALUES(?)", (name,)).lastrowid

    def _apply_rating(self, name: str, r: Company) -> None:
        """조회에 성공하면 평점을 바꾸고, 실패하면 이전 평점은 두고 상태만 바꾼다."""
        if r.rating_status == "pending":
            return
        if r.rating_status == "ok":
            self.conn.execute(
                "UPDATE companies SET blind_url=?, rating=?, review_count=?, rating_status=?, rating_at=? WHERE name=?",
                (r.rating_url, r.rating, r.review_count, r.rating_status, r.rating_at, name))
        else:
            self.conn.execute("UPDATE companies SET rating_status=?, blind_url=COALESCE(blind_url, ?) WHERE name=?",
                              (r.rating_status, r.rating_url, name))

    def update_company_rating(self, name: str, r: Company) -> bool:
        """저장 공고의 회사면 평점을 갱신한다 (저장하지 않은 공고의 평점은 남기지 않음)."""
        if not self.conn.execute("SELECT 1 FROM companies WHERE name=?", (name,)).fetchone():
            return False
        with self.conn:
            self._apply_rating(name, r)
        return True

    def company_rating(self, name: str) -> Optional[Company]:
        row = self.conn.execute("SELECT * FROM companies WHERE name=?", (name,)).fetchone()
        if not row or not row["rating_status"]:
            return None
        return Company(name=name, rating_url=row["blind_url"], rating=row["rating"], review_count=row["review_count"],
                       rating_status=row["rating_status"], rating_at=row["rating_at"])

    def save_user_record(self, job: Job) -> bool:
        """공고의 저장 표시·지원 완료·메모를 반영한다. 셋 다 비면 저장 취소. 저장됐는지를 돌려준다."""
        if not job.has_user_record:
            self.unsave(job.key)
            job.saved = False
            return False
        self.save_records([job])
        return True

    def save_records(self, jobs: list[Job]) -> None:
        """일괄 저장에 성공한 뒤에만 화면의 저장 상태를 바꾼다."""
        with self.conn:
            for job in jobs:
                if not job.has_user_record:
                    raise ValueError("저장할 기록이 없습니다.")
                self._insert_job(job)
        for job in jobs:
            job.saved = True

    def _insert_job(self, job: Job) -> None:
        commute = job.commute or Commute()
        self.conn.execute(_INSERT_JOB, (
            job.source, job.job_id, job.url, job.title, self._company_id(job.company), job.location, job.career,
            job.education, job.category, _iso(job.deadline), job.deadline_raw, job.deadline_time, job.address,
            job.field_name, int(job.interested), int(job.applied), job.memo,
            job.geo.level if job.geo else None, commute.straight_km, job.collected_at or now_iso(), now_iso()))
        if job.company and job.rating:
            self._apply_rating(job.company, job.rating)

    def refresh_collected(self, job: Job) -> None:
        """다시 수집한 공고가 저장 공고면 공고 정보(마감일 등)를 최신으로 바꾸고, 저장된 기록을 공고에 붙인다."""
        self.refresh_jobs([job], {job.company: job.rating} if job.rating else {})

    def refresh_jobs(self, jobs: list[Job], ratings: dict[str, Company] | None = None) -> None:
        """재수집한 공고와 같은 회사의 다른 저장 공고까지 한 번에 갱신한다."""
        records = []
        with self.conn:
            for job in jobs:
                row = self.conn.execute(
                    "SELECT interested, applied, memo, address, location, geo_level, straight_km "
                    "FROM saved_jobs WHERE source=? AND job_id=?",
                    job.key).fetchone()
                if row is None:
                    continue
                moved = (job.address != row["address"] if job.address
                         else bool(job.location and job.location != row["location"]))
                address = job.address or ("" if moved else row["address"])
                level = job.geo.level if job.geo else (None if moved else row["geo_level"])
                distance = job.commute.straight_km if job.commute else None
                if distance is None and not moved:
                    distance = row["straight_km"]
                self.conn.execute(_REFRESH_JOB, (
                    job.url, job.title, self._company_id(job.company), job.location, job.career, job.education, job.category,
                    _iso(job.deadline), job.deadline_raw, job.deadline_time, address, level, distance, now_iso(), *job.key))
                records.append((job, row))
            for name, rating in (ratings or {}).items():
                self._apply_rating(name, rating)
        for job, row in records:
            job.interested, job.applied = bool(row["interested"]), bool(row["applied"])
            job.memo, job.saved = row["memo"] or "", True

    def unsave(self, key: tuple[str, str]) -> None:
        self.unsave_many([key])

    def unsave_many(self, keys: list[tuple[str, str]]) -> None:
        with self.conn:
            self.conn.executemany("DELETE FROM saved_jobs WHERE source=? AND job_id=?", keys)
            self.conn.execute("DELETE FROM companies WHERE id NOT IN "
                              "(SELECT company_id FROM saved_jobs WHERE company_id IS NOT NULL)")

    def load_saved(self) -> list[Job]:
        """저장 공고 전체를 마감 임박순으로 읽는다."""
        return [self._row_to_job(r) for r in self.conn.execute(_LOAD_JOBS)]

    @staticmethod
    def _row_to_job(r: sqlite3.Row) -> Job:
        job = Job(source=r["source"], job_id=r["job_id"], url=r["url"], title=r["title"] or "",
                  company=r["company_name"] or "", location=r["location"] or "", career=r["career"] or "",
                  education=r["education"] or "", category=r["category"] or "",
                  deadline=date.fromisoformat(r["deadline"]) if r["deadline"] else None,
                  deadline_raw=r["deadline_raw"] or "", deadline_time=r["deadline_time"] or "",
                  address=r["address"] or "", field_name=r["field_name"] or "",
                  collected_at=r["collected_at"] or "", interested=bool(r["interested"]),
                  applied=bool(r["applied"]), memo=r["memo"] or "", saved=True)
        if r["straight_km"] is not None:
            job.commute = Commute(straight_km=r["straight_km"],
                                  status="approx" if r["geo_level"] == "district" else "ok")
        if r["rating_status"]:
            job.rating = Company(name=job.company, rating_url=r["blind_url"], rating=r["rating"],
                                 review_count=r["review_count"], rating_status=r["rating_status"],
                                 rating_at=r["rating_at"])
        return job
