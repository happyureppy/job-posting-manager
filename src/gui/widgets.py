"""목록 표(JobTable)와 선택한 공고 패널(DetailPanel)."""
from __future__ import annotations

import tkinter as tk
import webbrowser
from datetime import datetime
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

from commute import commute_text
from models import Job

if TYPE_CHECKING:
    from gui.app import App

RATING_TEXT = {"no_match": "기업 확인 필요", "no_review": "리뷰 없음", "failed": "조회 실패", "pending": ""}
GEO_TEXT = {"address": "상세 주소", "place": "회사명 검색", "district": "시·구 단위(대략)"}


def rating_text(job: Job) -> str:
    """'4.1 (10)', 조회 실패 시 이전 평점에 '(갱신 실패)', 평점이 없으면 상태 문구."""
    r = job.rating
    if not r:
        return ""
    if r.rating is not None:
        note = "" if r.rating_status == "ok" else " (갱신 실패)"
        return f"{r.rating:.1f} ({r.review_count}){note}"
    return RATING_TEXT.get(r.rating_status, r.rating_status)


class JobTable(ttk.Frame):
    """공고 목록. 맨 왼쪽 ☐/☑ 칸을 누르면 저장/저장 취소, 다른 칸을 두 번 누르면 원문을 연다.
    목록 아래 빈 곳을 누르면 선택이 풀린다 (그러면 '통근 조회'·'평점 조회'가 화면의 공고를 대상으로 한다).
    저장한 공고는 파란 글씨, 마감이 지난 공고는 회색 글씨."""
    COLUMNS = [("mark", "저장", 48), ("dday", "D-day", 55), ("deadline", "마감", 100), ("source", "출처", 90),
               ("company", "회사", 150), ("title", "공고명", 330), ("location", "근무지", 120),
               ("career", "경력", 90), ("rating", "평점", 90), ("commute", "통근", 130)]

    def __init__(self, master, on_select, on_toggle):
        super().__init__(master)
        self.on_toggle = on_toggle
        self.tree = ttk.Treeview(self, columns=[c for c, _, _ in self.COLUMNS], show="headings",
                                 selectmode="extended", height=14)
        for cid, text, width in self.COLUMNS:
            self.tree.heading(cid, text=text)
            self.tree.column(cid, width=width, anchor="center" if cid in ("mark", "dday") else "w",
                             stretch=(cid == "title"))
        self.tree.tag_configure("saved", foreground="#1f4e9c")
        self.tree.tag_configure("expired", foreground="#9a9a9a")
        ys = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ys.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.rows: dict[str, Job] = {}
        self.tree.bind("<<TreeviewSelect>>", lambda e: on_select(self.selected()))
        self.tree.bind("<Double-1>", self._double)
        self.tree.bind("<Button-1>", self._click, add="+")

    def _row_at(self, event) -> str:
        """클릭한 곳의 공고 행 id. 제목 줄이나 빈 곳이면 빈 값."""
        if self.tree.identify_region(event.x, event.y) not in ("cell", "tree"):
            return ""
        iid = self.tree.identify_row(event.y)
        return iid if iid in self.rows else ""

    def _click(self, event):
        region = self.tree.identify_region(event.x, event.y)
        iid = self._row_at(event)
        if not iid:
            if region == "nothing":          # 목록 아래 빈 곳: 선택 해제
                self.clear_selection()
                return "break"
            return None                      # 제목 줄(정렬·폭 조절)은 그대로
        if self.tree.identify_column(event.x) == "#1":   # ☐/☑ 칸: 저장/저장 취소
            self.on_toggle(self.rows[iid])
            return "break"
        return None

    def _double(self, event):
        """두 번 누른 행의 원문을 연다. 빈 곳·제목 줄·☐ 칸이면 아무것도 열지 않는다."""
        iid = self._row_at(event)
        if iid and self.tree.identify_column(event.x) != "#1":
            webbrowser.open(self.rows[iid].url)
        return "break"

    def clear_selection(self) -> None:
        if self.tree.selection():
            self.tree.selection_remove(*self.tree.selection())

    def show(self, jobs: list[Job], now: datetime) -> None:
        keep = {self.rows[i].key for i in self.tree.selection() if i in self.rows}
        self.tree.delete(*self.tree.get_children())
        self.rows.clear()
        for n, job in enumerate(jobs):
            iid = f"r{n}"
            self.tree.insert("", "end", iid=iid, tags=self._tags(job, now), values=(
                "☑" if job.saved else "☐", job.d_day_label(now), job.deadline_label(), job.source_label,
                job.company, job.title, job.location or "확인 필요", job.career,
                rating_text(job), commute_text(job.commute)))
            self.rows[iid] = job
            if job.key in keep:
                self.tree.selection_add(iid)

    @staticmethod
    def _tags(job: Job, now: datetime) -> list[str]:
        """마감이 지난 공고는 회색, 저장한 공고는 파란 글씨. 둘 다면 회색만 (색이 겹치지 않게)."""
        if job.is_expired(now):
            return ["expired"]
        return ["saved"] if job.saved else []

    def selected(self) -> list[Job]:
        return [self.rows[i] for i in self.tree.selection() if i in self.rows]

    def visible(self) -> list[Job]:
        return [self.rows[i] for i in self.tree.get_children()]


class DetailPanel(ttk.LabelFrame):
    """선택한 공고의 관심·지원 완료·메모 입력과 링크 버튼."""

    def __init__(self, master, app: "App"):
        super().__init__(master, text="선택한 공고", padding=8)
        self.app, self.job = app, None
        self._loaded_memo = ""   # 마지막으로 불러온 메모 (입력 중인지 판단용)
        self.info = ttk.Label(self, text="목록에서 공고를 선택하세요.", justify="left", wraplength=900)
        self.info.grid(row=0, column=0, columnspan=6, sticky="w")
        self.interested, self.applied = tk.BooleanVar(), tk.BooleanVar()
        ttk.Checkbutton(self, text="관심 있음", variable=self.interested, command=self.save).grid(row=1, column=0, sticky="w")
        ttk.Checkbutton(self, text="지원 완료", variable=self.applied, command=self.save).grid(row=1, column=1, sticky="w")
        ttk.Button(self, text="원문 열기", command=self.open_url).grid(row=1, column=2, padx=4)
        ttk.Button(self, text="블라인드 열기", command=self.open_blind).grid(row=1, column=3, padx=4)
        ttk.Button(self, text="길찾기(카카오맵)", command=self.open_route).grid(row=1, column=4, padx=4)
        ttk.Label(self, text="메모").grid(row=2, column=0, sticky="nw", pady=(6, 0))
        self.memo = tk.Text(self, height=3, width=90, wrap="word")
        self.memo.grid(row=2, column=1, columnspan=4, sticky="we", pady=(6, 0))
        self.memo.bind("<FocusOut>", lambda e: self.save())
        ttk.Button(self, text="메모 저장", command=self.save).grid(row=2, column=5, sticky="n", padx=4, pady=(6, 0))
        self.columnconfigure(4, weight=1)

    def set_job(self, job: Job | None) -> None:
        """선택한 공고를 보여준다. 같은 공고를 다시 보여줄 때(평점·통근 조회 중 목록 새로 고침)
        아직 저장하지 않은 메모를 입력 중이면 그 내용은 지우지 않는다."""
        typing = (job is not None and self.job is not None and job.key == self.job.key
                  and self.memo.get("1.0", "end").strip() != self._loaded_memo)
        self.job = job
        if not job:
            self.memo.delete("1.0", "end")
            self._loaded_memo = ""
            self.info.config(text="목록에서 공고를 선택하세요.")
            self.interested.set(False)
            self.applied.set(False)
            return
        self.info.config(text=self._info_text(job))
        self.interested.set(job.interested)   # 체크는 누르는 즉시 저장되므로 항상 공고 값을 따른다
        self.applied.set(job.applied)
        if not typing:
            self.memo.delete("1.0", "end")
            self.memo.insert("1.0", job.memo)
            self._loaded_memo = job.memo.strip()

    @staticmethod
    def _info_text(job: Job) -> str:
        now = datetime.now()
        geo = GEO_TEXT.get(job.geo.level if job.geo else "", "미확인")
        expired = " (마감 지남)" if job.is_expired(now) else ""
        lines = [f"{job.company} · {job.title}",
                 f"근무지: {job.address or job.location or '확인 필요'}  (위치: {geo})",
                 f"경력: {job.career or '확인 필요'} · 학력: {job.education or '확인 필요'} · "
                 f"마감: {job.deadline_label(with_year=True)} {job.d_day_label(now)}{expired} · "
                 f"검색어: {job.field_name or '-'} · 출처: {job.source_label}",
                 f"통근: {commute_text(job.commute) or '미조회'} · 평점: {rating_text(job) or '미조회'}"]
        return "\n".join(lines)

    def save(self) -> None:
        """입력값이 바뀌었을 때만 저장한다 (모두 비면 저장 취소)."""
        if not self.job:
            return
        job, memo = self.job, self.memo.get("1.0", "end").strip()
        if (job.interested, job.applied, job.memo) == (self.interested.get(), self.applied.get(), memo):
            return
        saved = self.app.ctrl.set_record(job, self.interested.get(), self.applied.get(), memo)
        self._loaded_memo = job.memo
        self.app.status(f"'{job.title[:20]}' {'저장됨' if saved else '저장 취소됨'}")
        self.app.refresh()

    def open_url(self):
        if self.job:
            webbrowser.open(self.job.url)

    def open_blind(self):
        if self.job:
            webbrowser.open(self.app.ctrl.blind_url(self.job, self.app.ctrl.settings.blind_aliases))

    def open_route(self):
        if not self.job:
            return
        url = self.app.ctrl.route_url(self.job)
        if url:
            webbrowser.open(url)
        else:
            messagebox.showinfo("길찾기", "먼저 '통근 조회'로 출발지와 근무지 위치를 확인하세요.")
