"""공고 목록 표.

맨 왼쪽 '선택' 칸은 버튼('저장'·'통근 조회'·'평점 조회')의 대상을 고르는 체크다. 줄을 누르면 상세 칸에 보인다.
글씨 색: 지원 완료 초록(마감이 지나도) > 마감 지남 회색 > 저장 파랑.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableView

from commute import commute_text
from models import Job
from qtui import theme

RATING_TEXT = {"no_match": "기업 확인 필요", "no_review": "리뷰 없음", "failed": "조회 실패", "pending": ""}
GEO_TEXT = {"address": "상세 주소", "place": "회사명 검색", "district": "시·구 단위(대략)"}

COLUMNS = [("mark", "선택", 46), ("dday", "D-day", 58), ("deadline", "마감", 92), ("company", "회사", 132),
           ("title", "공고명", 260), ("location", "근무지", 104), ("rating", "평점", 92), ("commute", "통근", 118)]
COL = {name: i for i, (name, _, _) in enumerate(COLUMNS)}


def rating_text(job: Job) -> str:
    """'4.1 (10)', 조회에 실패하면 이전 평점에 '(갱신 실패)', 평점이 없으면 상태 문구."""
    r = job.rating
    if not r:
        return ""
    if r.rating is not None:
        note = "" if r.rating_status == "ok" else " (갱신 실패)"
        return f"{r.rating:.1f} ({r.review_count}){note}"
    return RATING_TEXT.get(r.rating_status, r.rating_status)


class JobTableModel(QAbstractTableModel):
    """표의 자료. 체크한 공고는 키로 기억해 검색으로 잠깐 숨겨도 유지된다."""
    def __init__(self, on_check: Callable[[], None] = lambda: None):
        super().__init__()
        self.jobs: list[Job] = []
        self.now = datetime.now()
        self.checked: set = set()
        self.on_check = on_check

    def set_jobs(self, jobs: list[Job], now: datetime) -> None:
        self.beginResetModel()
        self.jobs, self.now = list(jobs), now
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.jobs)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section][1]
        return None

    def flags(self, index):
        f = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() == COL["mark"]:
            f |= Qt.ItemFlag.ItemIsUserCheckable
        return f

    def text(self, job: Job, column: int) -> str:
        """Qt가 요청한 칸만 계산한다."""
        match COLUMNS[column][0]:
            case "dday":
                return job.d_day_label(self.now)
            case "deadline":
                return job.deadline_label()
            case "company":
                return job.company
            case "title":
                return job.title
            case "location":
                return job.location or "확인 필요"
            case "rating":
                return rating_text(job)
            case "commute":
                return commute_text(job.commute)
            case _:
                return ""

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        job, col = self.jobs[index.row()], index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return self.text(job, col)
        if role == Qt.ItemDataRole.CheckStateRole and col == COL["mark"]:
            return Qt.CheckState.Checked if job.key in self.checked else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.ForegroundRole:
            if job.applied:
                return QColor(theme.APPLIED)
            if job.is_expired(self.now):
                return QColor(theme.EXPIRED)
            if job.saved:
                return QColor(theme.BLUE)
        if role == Qt.ItemDataRole.FontRole and col in (COL["title"], COL["dday"]) and job.saved \
                and not job.is_expired(self.now):
            f = QFont()
            f.setBold(True)
            return f
        if role == Qt.ItemDataRole.TextAlignmentRole and col in (COL["mark"], COL["dday"]):
            return int(Qt.AlignmentFlag.AlignCenter)
        if role == Qt.ItemDataRole.ToolTipRole and col in (COL["rating"], COL["commute"], COL["location"]):
            return self.text(job, col) or None
        if role == Qt.ItemDataRole.ToolTipRole and col == COL["title"]:
            return f"{job.company}\n{job.title}\n{job.source_label} · {job.career or '경력 확인 필요'}\n(두 번 누르면 원문 열기)"
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if role == Qt.ItemDataRole.CheckStateRole and index.column() == COL["mark"]:
            key = self.jobs[index.row()].key
            if Qt.CheckState(value) == Qt.CheckState.Checked:
                self.checked.add(key)
            else:
                self.checked.discard(key)
            self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
            self.on_check()
            return True
        return False

    def checked_jobs(self) -> list[Job]:
        """화면에 보이는 공고 중 체크한 것 (화면 순서)."""
        return [j for j in self.jobs if j.key in self.checked]

    def set_all_checked(self, on: bool) -> None:
        keys = {j.key for j in self.jobs}
        self.checked = (self.checked | keys) if on else (self.checked - keys)
        self._mark_changed()

    def toggle_all(self) -> None:
        """보이는 공고가 모두 체크돼 있으면 모두 풀고, 아니면 모두 체크한다."""
        self.set_all_checked(not (self.jobs and all(j.key in self.checked for j in self.jobs)))

    def clear_checks(self) -> None:
        self.checked.clear()
        self._mark_changed()

    def _mark_changed(self) -> None:
        if self.jobs:
            self.dataChanged.emit(self.index(0, COL["mark"]), self.index(len(self.jobs) - 1, COL["mark"]),
                                  [Qt.ItemDataRole.CheckStateRole])
        self.on_check()


class JobTableView(QTableView):
    """빈 곳을 누르면 선택 해제, 두 번 누르면 원문, '선택' 칸 제목을 누르면 모두 체크/해제."""
    def __init__(self, model: JobTableModel, on_open: Callable[[Job], None]):
        super().__init__()
        self.setModel(model)
        self.on_open = on_open
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(34)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setStretchLastSection(False)
        for i, (name, _, width) in enumerate(COLUMNS):
            self.setColumnWidth(i, width)
        header.setSectionResizeMode(COL["title"], QHeaderView.ResizeMode.Stretch)
        header.setSectionsClickable(True)
        header.sectionClicked.connect(lambda col: model.toggle_all() if col == COL["mark"] else None)
        self.doubleClicked.connect(self._double)

    def mousePressEvent(self, event):
        if not self.indexAt(event.position().toPoint()).isValid():
            self.clearSelection()
            return
        super().mousePressEvent(event)

    def _double(self, index) -> None:
        if index.isValid() and index.column() != COL["mark"]:
            self.on_open(self.model().jobs[index.row()])

    def selected_jobs(self) -> list[Job]:
        rows = sorted({i.row() for i in self.selectionModel().selectedRows()})
        return [self.model().jobs[r] for r in rows]

    def visible_jobs(self) -> list[Job]:
        return list(self.model().jobs)

    def select_keys(self, keys: set) -> None:
        """새로 고침 뒤에도 같은 공고를 다시 고른다."""
        sm = self.selectionModel()
        for r, job in enumerate(self.model().jobs):
            if job.key in keys:
                sm.select(self.model().index(r, 0),
                          sm.SelectionFlag.Select | sm.SelectionFlag.Rows)
