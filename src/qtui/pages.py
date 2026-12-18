"""화면의 세 페이지(최신 공고·저장 공고·설정)와 오른쪽 상세 칸."""
from __future__ import annotations

import sqlite3
import webbrowser
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QFrame, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QPlainTextEdit, QProgressBar,
                               QPushButton, QScrollArea, QSpinBox, QSplitter, QVBoxLayout,
                               QWidget)

import config
from commute import commute_text
from errlog import hint, log_exception, short
from controller import UiSettings
from models import SITE_NAMES, Job
from pipeline import SCRAPERS
from qtui import dialogs
from qtui.region_map import RegionField
from qtui.table import GEO_TEXT, JobTableModel, JobTableView, rating_text

if TYPE_CHECKING:
    from qtui.window import MainWindow

SORTS = {"마감 임박순": "deadline", "통근 짧은 순": "commute", "평점 높은 순": "rating"}


def _button(text: str, slot=None, name: str = "", tip: str = "") -> QPushButton:
    b = QPushButton(text)
    if name:
        b.setObjectName(name)
    if tip:
        b.setToolTip(tip)
    if slot:
        b.clicked.connect(slot)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def _label(text: str, name: str = "", wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


def _matches(job: Job, words: list[str]) -> bool:
    hay = " ".join([job.company, job.title, job.location, job.address, job.field_name, job.career]).lower()
    return all(w in hay for w in words)


def _rating_sort(jobs: list[Job]) -> list[Job]:
    def key(j: Job):
        r = j.rating.rating if j.rating and j.rating.rating is not None else None
        return (r is None, -(r or 0))
    return sorted(jobs, key=key)


class MemoEdit(QPlainTextEdit):
    """다른 곳을 누르면 저장되는 메모 칸."""
    def __init__(self, on_leave):
        super().__init__()
        self.on_leave = on_leave

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.on_leave()


class DetailPanel(QFrame):
    """고른 공고의 정보, 지원 완료·메모, 원문·잡플래닛·길찾기 버튼."""
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.setObjectName("card")
        self.win, self.job = win, None
        self._loaded_memo = ""
        self.setMinimumWidth(300)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(8)

        self.empty = _label("공고를 누르면 상세 정보가 표시됩니다.\n두 번 누르면 원문이 열립니다.",
                            "muted", wrap=True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.empty, 1)

        self.body = QWidget()
        b = QVBoxLayout(self.body)
        b.setContentsMargins(0, 0, 0, 0)
        b.setSpacing(8)
        chips = QHBoxLayout()
        self.dday = _label("", "chip")
        self.source = _label("", "chipMuted")
        chips.addWidget(self.dday)
        chips.addWidget(self.source)
        chips.addStretch(1)
        b.addLayout(chips)
        self.company = _label("", "detailCompany", wrap=True)
        self.title = _label("", "detailTitle", wrap=True)
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        b.addWidget(self.company)
        b.addWidget(self.title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(5)
        self.fields: dict[str, QLabel] = {}
        for r, (key, name) in enumerate([("deadline", "마감"), ("address", "근무지"), ("career", "경력·학력"),
                                         ("rating", "평점"), ("commute", "통근"), ("keyword", "검색어")]):
            grid.addWidget(_label(name, "fieldName"), r, 0, Qt.AlignmentFlag.AlignTop)
            v = _label("", wrap=True)
            v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(v, r, 1)
            self.fields[key] = v
        grid.setColumnStretch(1, 1)
        b.addLayout(grid)

        links = QHBoxLayout()
        links.addWidget(_button("원문 열기", self.open_url, "primary"))
        links.addWidget(_button("잡플래닛", self.open_rating))
        links.addWidget(_button("길찾기", self.open_route, tip="카카오맵에서 출발지→근무지 길찾기"))
        links.addStretch(1)
        b.addLayout(links)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("color: #E3E6EA;")
        b.addWidget(line)

        checks = QHBoxLayout()
        checks.setSpacing(20)
        self.applied = QCheckBox("지원 완료 (목록에서 초록 글씨로 표시)")
        self.applied.clicked.connect(self.save)
        checks.addWidget(self.applied)
        checks.addStretch(1)
        b.addLayout(checks)
        b.addWidget(_label("메모", "fieldName"))
        self.memo = MemoEdit(self.save)
        self.memo.setPlaceholderText("지원 일정, 준비할 것 등을 적어 두세요. 다른 곳을 누르면 저장됩니다.")
        self.memo.setMinimumHeight(90)
        b.addWidget(self.memo, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(_button("메모 저장", self.save))
        b.addLayout(row)
        lay.addWidget(self.body, 1)
        self.set_job(None)

    def set_job(self, job: Job | None) -> None:
        """공고를 보여 준다. 메모를 쓰는 중이면 메모 칸은 그대로 둔다."""
        typing = (job is not None and self.job is not None and job.key == self.job.key
                  and self.memo.toPlainText().strip() != self._loaded_memo)
        self.job = job
        self.empty.setVisible(job is None)
        self.body.setVisible(job is not None)
        if job is None:
            self.memo.setPlainText("")
            self._loaded_memo = ""
            return
        now = datetime.now()
        self.dday.setText(job.d_day_label(now) or job.deadline_label())
        self.dday.setObjectName("chipMuted" if job.is_expired(now) else "chip")
        self.dday.style().unpolish(self.dday)
        self.dday.style().polish(self.dday)
        self.source.setText(job.source_label)
        self.company.setText(job.company)
        self.title.setText(job.title)
        geo = GEO_TEXT.get(job.geo.level if job.geo else "", "미확인")
        expired = " · 마감 지남" if job.is_expired(now) else ""
        self.fields["deadline"].setText(f"{job.deadline_label(with_year=True)}{expired}")
        self.fields["address"].setText(f"{job.address or job.location or '확인 필요'}\n(위치: {geo})")
        self.fields["career"].setText(f"{job.career or '확인 필요'} · {job.education or '학력 확인 필요'}")
        self.fields["rating"].setText(rating_text(job) or "미조회")
        self.fields["commute"].setText(commute_text(job.commute) or "미조회")
        self.fields["keyword"].setText(job.field_name or "-")
        self.applied.setChecked(job.applied)
        if not typing:
            self.memo.setPlainText(job.memo)
            self._loaded_memo = job.memo.strip()

    def save(self) -> None:
        """바뀐 것이 있을 때만 지원 완료·메모를 저장한다 ('저장' 버튼으로 저장한 표시는 그대로)."""
        if not self.job:
            return
        job, memo = self.job, self.memo.toPlainText().strip()
        values = (job.interested, self.applied.isChecked(), memo)
        if (job.interested, job.applied, job.memo) == values:
            return
        saved = self.win.ctrl.set_record(job, *values)
        self._loaded_memo = job.memo
        self.win.status(f"'{job.title[:24]}' {'저장됨' if saved else '저장 취소됨'}")
        self.win.refresh()

    def open_url(self):
        if self.job:
            webbrowser.open(self.job.url)

    def open_rating(self):
        if self.job:
            webbrowser.open(self.win.ctrl.rating_page(self.job))

    def open_route(self):
        if not self.job:
            return
        url = self.win.ctrl.route_url(self.job)
        if url:
            webbrowser.open(url)
        else:
            dialogs.info(self, "길찾기", "먼저 '통근 조회'로 출발지와 근무지 위치를 확인하세요.")


class ListPage(QWidget):
    """최신 공고·저장 공고의 공통 틀: 제목줄 + 도구줄 + (목록 | 상세).
    버튼들은 맨 왼쪽 '선택' 칸에 체크한 공고를 대상으로 한다.
    """
    which = "latest"
    heading = ""
    subtitle = ""

    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.setObjectName("page")
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 14)
        lay.setSpacing(10)

        top = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(_label(self.heading, "pageTitle"))
        titles.addWidget(_label(self.subtitle, "muted"))
        top.addLayout(titles)
        top.addStretch(1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        top.addLayout(self.actions)
        lay.addLayout(top)

        tools = QHBoxLayout()
        tools.setSpacing(8)
        self.all_btn = _button("전체 선택", self.toggle_all, tip="화면에 보이는 공고를 모두 선택하거나 모두 풉니다")
        tools.addWidget(self.all_btn)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("회사·공고명·근무지 검색")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _: self.refresh(datetime.now()))
        tools.addWidget(self.search)
        self.sort = QComboBox()
        self.sort.addItems(list(SORTS))
        self.sort.currentIndexChanged.connect(lambda _: self.refresh(datetime.now()))
        tools.addWidget(self.sort)
        self.within = QCheckBox("통근 시간 초과 제외")
        self.within.toggled.connect(lambda _: self.refresh(datetime.now()))
        tools.addWidget(self.within)
        tools.addStretch(1)
        self.count = _label("", "count")
        tools.addWidget(self.count)
        self.commute_btn = _button("통근 조회", self.commute,
                                   tip="선택한 공고(없으면 아직 조회하지 않은 화면의 공고 전체)의 직선거리와 자동차 시간을 조회합니다")
        self.rating_btn = _button("평점 조회", self.ratings,
                                  tip="선택한 공고(없으면 화면의 공고 전체) 회사의 잡플래닛 평점을 다시 조회합니다")
        tools.addWidget(self.commute_btn)
        tools.addWidget(self.rating_btn)
        lay.addLayout(tools)

        self.model = JobTableModel(self.on_checked)
        self.table = JobTableView(self.model, lambda job: webbrowser.open(job.url))
        self.table.selectionModel().selectionChanged.connect(self.on_select)
        self.detail = DetailPanel(win)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.addWidget(self.table)
        self.split.addWidget(self.detail)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([900, 360])
        self.body = QVBoxLayout()
        self.body.addWidget(self.split, 1)
        lay.addLayout(self.body, 1)

    def jobs_for_view(self, now: datetime) -> list[Job]:
        sort = SORTS[self.sort.currentText()]
        jobs = self.win.ctrl.view(self.which, "deadline" if sort == "rating" else sort,
                                  self.within.isChecked(), now=now)
        if sort == "rating":
            jobs = _rating_sort(jobs)
        words = self.search.text().lower().split()
        return [j for j in jobs if _matches(j, words)] if words else jobs

    def refresh(self, now: datetime) -> None:
        limit = self.win.ctrl.settings.max_commute_min
        self.within.setEnabled(limit > 0)
        if not limit and self.within.isChecked():
            self.within.blockSignals(True)
            self.within.setChecked(False)
            self.within.blockSignals(False)
        self.within.setToolTip(f"자동차로 {limit}분을 넘는 공고를 숨깁니다. 미확인 공고는 표시합니다."
                               if limit else "설정에서 최대 통근 시간을 지정하면 사용할 수 있습니다.")
        keep = {j.key for j in self.table.selected_jobs()}
        jobs = self.jobs_for_view(now)
        self.table.selectionModel().blockSignals(True)
        self.model.set_jobs(jobs, now)
        self.table.select_keys(keep)
        self.table.selectionModel().blockSignals(False)
        total = len(self.win.ctrl.latest if self.which == "latest" else self.win.ctrl.saved)
        expired = sum(1 for j in jobs if j.is_expired(now))
        text = f"{len(jobs)}건" if len(jobs) == total else f"{len(jobs)} / {total}건"
        self.count.setText(text + (f" · 마감 지남 {expired}" if expired else ""))
        sel = self.table.selected_jobs()
        self.detail.set_job(sel[0] if sel else None)
        self.on_checked()

    def on_select(self, *_):
        self.detail.save()
        sel = self.table.selected_jobs()
        self.detail.set_job(sel[0] if sel else None)

    def on_checked(self) -> None:
        """체크가 바뀌면 버튼에 건수를, '전체 선택' 버튼에 다음 동작을 보여 준다."""
        checked = self.model.checked_jobs()
        n = len(checked)
        for button, label in self.check_buttons():
            button.setText(f"{label} ({n})" if n else label)
        everything = bool(self.model.jobs) and n == len(self.model.jobs)
        self.all_btn.setText("전체 해제" if everything else "전체 선택")

    def check_buttons(self) -> list:
        """(버튼, 기본 글자). 체크한 건수를 붙여 보여 줄 버튼들."""
        return [(self.commute_btn, "통근 조회"), (self.rating_btn, "평점 조회")]

    def toggle_all(self) -> None:
        self.model.toggle_all()

    def targets(self) -> list[Job]:
        return self.model.checked_jobs()

    def commute(self):
        """체크한 공고는 다시 조회하고, 체크가 없으면 화면의 공고 중 아직 조회하지 않은 것 전체."""
        if not self.table.visible_jobs():
            self.win.status("조회할 공고가 없습니다.")
            return
        checked = self.targets()
        if checked:
            jobs, note = checked, ""
        else:
            jobs, skipped = self.win.ctrl.drive_targets(self.table.visible_jobs())
            if not jobs:
                self.win.status("화면의 공고는 모두 조회했습니다. 다시 조회하려면 공고를 선택하세요.")
                return
            note = f" (이미 조회한 {skipped}건은 건너뜀)" if skipped else ""
        self.win.start_commute(jobs, note)

    def ratings(self):
        """체크한 공고(없으면 화면 전체) 회사의 평점을 다시 조회한다."""
        self.win.start_ratings(self.targets() or self.table.visible_jobs(), force=True)


class LatestPage(ListPage):
    """수집 시작·중지, '저장' 버튼, 진행 기록."""
    which = "latest"
    heading = "최신 공고"
    subtitle = ("저장한 조건으로 공고를 수집합니다. "
                "남길 공고는 체크한 뒤 ‘저장’을 누르세요.")

    def __init__(self, win: "MainWindow"):
        super().__init__(win)
        self.save_btn = _button("저장", self.save_checked, tip="맨 왼쪽 칸에 체크한 공고를 저장 공고에 넣습니다")
        self.actions.addWidget(self.save_btn)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedWidth(140)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        self.actions.addWidget(self.progress)
        self.stop_btn = _button("중지", win.stop_collect, "danger")
        self.stop_btn.setEnabled(False)
        self.start_btn = _button("수집 시작", win.start_collect, "primary")
        self.actions.addWidget(self.stop_btn)
        self.actions.addWidget(self.start_btn)

        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(2000)
        self.log.setPlaceholderText("진행 기록이 여기에 표시됩니다.")
        vs = QSplitter(Qt.Orientation.Vertical)
        self.body.removeWidget(self.split)
        vs.addWidget(self.split)
        vs.addWidget(self.log)
        vs.setStretchFactor(0, 5)
        vs.setStretchFactor(1, 1)
        vs.setSizes([620, 120])
        self.body.addWidget(vs, 1)

    def check_buttons(self) -> list:
        return [(self.save_btn, "저장"), *super().check_buttons()]

    def save_checked(self) -> None:
        """'저장' 버튼: 체크한 공고를 저장하고 결과를 팝업으로 알린다."""
        jobs = self.targets()
        if not jobs:
            dialogs.info(self, "저장", "저장할 공고를 고르세요.\n맨 왼쪽 '선택' 칸에 체크하면 됩니다.")
            return
        self.detail.save()
        added = self.win.ctrl.save_jobs(jobs)
        already = len({j.key for j in jobs}) - added
        if added:
            text = f"저장되었습니다.\n{added}건을 저장 공고에 넣었습니다."
            if already:
                text += f"\n(이미 저장된 {already}건은 그대로 두었습니다)"
        else:
            text = "이미 저장된 공고입니다."
        self.model.clear_checks()
        self.win.refresh()
        self.win.status(text.replace("\n", " "))
        dialogs.info(self, "저장", text)

    def set_busy(self, busy: bool) -> None:
        self.start_btn.setEnabled(not busy)
        self.stop_btn.setEnabled(busy)
        self.progress.setVisible(busy)

    def write_log(self, text: str) -> None:
        """진행 상황을 기록 칸과 logs/collect_날짜.log에 함께 남긴다."""
        line = f"{datetime.now():%H:%M:%S}  {text}"
        try:
            config.LOG_DIR.mkdir(parents=True, exist_ok=True)
            with (config.LOG_DIR / f"collect_{datetime.now():%Y%m%d}.log").open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass
        self.log.appendPlainText(line)


class SavedPage(ListPage):
    """저장 취소와 Excel 내보내기."""
    which = "saved"
    heading = "저장 공고"
    subtitle = "'저장'을 누르거나 지원 완료·메모를 남긴 공고입니다. 지원 완료한 공고는 초록 글씨로 보입니다."

    def __init__(self, win: "MainWindow"):
        super().__init__(win)
        self.stop_btn = _button("중지", win.stop_collect, "danger")
        self.stop_btn.hide()
        self.actions.addWidget(self.stop_btn)
        self.unsave_btn = _button("저장 취소", self.unsave, "danger", tip="맨 왼쪽 칸에 체크한 공고의 저장을 취소합니다")
        self.actions.addWidget(self.unsave_btn)
        self.actions.addWidget(_button("Excel 내보내기", self.export, "primary", tip="검색이나 체크 여부와 관계없이 저장한 공고 전체를 내보냅니다"))

    def check_buttons(self) -> list:
        return [(self.unsave_btn, "저장 취소"), *super().check_buttons()]

    def unsave(self):
        jobs = self.targets()
        if not jobs:
            dialogs.info(self, "저장 취소", "저장을 취소할 공고를 고르세요.\n맨 왼쪽 '선택' 칸에 체크하면 됩니다.")
            return
        if not dialogs.ask(self, "저장 취소", f"{len(jobs)}건의 저장을 취소할까요?\n지원 완료·메모 기록도 함께 지워집니다."):
            return
        self.win.ctrl.unsave_jobs(jobs)
        self.model.clear_checks()
        self.win.refresh()
        self.win.status(f"{len(jobs)}건의 저장을 취소했습니다.")

    def export(self):
        if not self.win.ctrl.saved:
            dialogs.info(self, "Excel", "저장된 공고가 없습니다.")
            return
        default = str(Path.home() / "Documents" / f"저장공고_{date.today():%Y%m%d}.xlsx")
        path = dialogs.save_path(self, "Excel로 저장", default, "Excel (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            self.win.ctrl.export(path)
        except OSError as e:
            log_exception("Excel 내보내기", e)
            dialogs.error(self, "Excel", f"Excel 파일을 저장하지 못했습니다.\n{short(e)}\n\n"
                                         f"{hint(e) or '다른 폴더나 파일 이름으로 다시 저장해 보세요.'}")
            return
        self.win.status(f"Excel 저장: {path}")


class SettingsPage(QWidget):
    """검색 조건·카카오 키·통근·평점·데이터 설정. 저장하지 않고 떠나면 묻는다."""
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.setObjectName("page")
        self.win = win
        s = win.ctrl.settings
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 14)
        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(_label("설정", "pageTitle"))
        titles.addWidget(_label("검색 조건과 통근·평점 조회 방법을 정한 뒤 ‘설정 저장’을 누르세요.", "muted"))
        head.addLayout(titles)
        head.addStretch(1)
        head.addWidget(_button("설정 저장", lambda: self.save(notify=True), "primary"))
        outer.addLayout(head)

        scroll = self.scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        inner.setObjectName("page")
        col = QVBoxLayout(inner)
        col.setContentsMargins(0, 0, 8, 0)
        col.setSpacing(4)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

        g = QGroupBox("수집")
        f = QFormLayout(g)
        f.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        f.setHorizontalSpacing(18)
        f.setVerticalSpacing(10)
        src = QHBoxLayout()
        src.setSpacing(22)
        self.src_boxes = {key: QCheckBox(SITE_NAMES[key]) for key in SCRAPERS}
        for key, box in self.src_boxes.items():
            box.setChecked(key in s.sources)
            src.addWidget(box)
        self.src_jobkorea, self.src_saramin = self.src_boxes["jobkorea"], self.src_boxes["saramin"]
        self.src_incruit, self.src_catch = self.src_boxes["incruit"], self.src_boxes["catch"]
        src.addStretch(1)
        f.addRow("수집 사이트", src)

        kw = QHBoxLayout()
        self.kw_list = QListWidget()
        self.kw_list.setObjectName("keywords")
        self.kw_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.kw_list.setFixedHeight(118)
        self.kw_list.setMaximumWidth(280)
        self.kw_list.addItems(s.keywords)
        kw.addWidget(self.kw_list)
        kwc = QVBoxLayout()
        self.kw_entry = QLineEdit()
        self.kw_entry.setPlaceholderText("검색어 입력 후 Enter")
        self.kw_entry.returnPressed.connect(self.add_kw)
        kwc.addWidget(self.kw_entry)
        kwb = QHBoxLayout()
        kwb.addWidget(_button("추가", self.add_kw))
        kwb.addWidget(_button("선택 삭제", self.del_kw))
        kwc.addLayout(kwb)
        kwc.addWidget(_label("여러 검색어는 Enter 또는 ‘추가’로 하나씩 등록하세요.", "hint", wrap=True))
        kwc.addStretch(1)
        kw.addLayout(kwc)
        kw.addStretch(1)
        f.addRow("검색어 (분야)", kw)

        self.region_field = RegionField(s.regions)
        f.addRow("지역", self.region_field)
        self.career = QComboBox()
        self.career.addItems(["전체", "신입", "경력"])
        self.career.setCurrentText(s.career)
        self.career.setFixedWidth(110)
        f.addRow("경력", self.career)
        cnt = QHBoxLayout()
        cnt.setSpacing(12)
        self.target_count = QSpinBox()
        self.target_count.setRange(config.TARGET_COUNT_MIN, config.TARGET_COUNT_MAX)
        self.target_count.setSingleStep(10)
        self.target_count.setValue(s.target_count)
        self.target_count.setSuffix(" 건")
        self.target_count.setFixedWidth(110)
        cnt.addWidget(self.target_count)
        cnt.addWidget(_label(f"목표 {config.TARGET_COUNT_MIN}~{config.TARGET_COUNT_MAX}건 · 검색 결과에 따라 더 적을 수 있습니다.", "hint"))
        cnt.addStretch(1)
        f.addRow("수집 건수", cnt)
        col.addWidget(g)

        g = QGroupBox("통근 (카카오 API)")
        f = QFormLayout(g)
        f.setHorizontalSpacing(18)
        f.setVerticalSpacing(10)
        keyrow = QHBoxLayout()
        self.api_key = QLineEdit(config.KAKAO_REST_API_KEY)
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText("REST API 키 32자리")
        self.api_key.setMinimumWidth(320)
        self.api_key.setMaximumWidth(360)
        keyrow.addWidget(self.api_key)
        self.key_toggle = _button("보기", self.toggle_key)
        keyrow.addWidget(self.key_toggle)
        keyrow.addWidget(_button("키 발급 방법", lambda: webbrowser.open("https://developers.kakao.com/console/app"),
                                 "link", tip="developers.kakao.com → 내 애플리케이션 → 앱 선택 → [앱] > [플랫폼 키] > REST API 키"))
        keyrow.addStretch(1)
        f.addRow("API 키", keyrow)
        self.key_state = _label("", "hint")
        f.addRow("", self.key_state)
        self.home = QLineEdit(s.home_address)
        self.home.setPlaceholderText("출발지 주소 또는 역 이름을 입력하세요")
        self.home.setMaximumWidth(360)
        f.addRow("출발지", self.home)
        self.api_key.textChanged.connect(self._show_key_state)
        self.home.textChanged.connect(self._show_key_state)
        self._show_key_state()
        mm = QHBoxLayout()
        mm.setSpacing(12)
        self.max_min = QSpinBox()
        self.max_min.setRange(0, 240)
        self.max_min.setSingleStep(10)
        self.max_min.setValue(s.max_commute_min)
        self.max_min.setSuffix(" 분")
        self.max_min.setSpecialValueText("제한 없음")
        self.max_min.setFixedWidth(110)
        mm.addWidget(self.max_min)
        mm.addWidget(_label("‘통근 시간 초과 제외’ 기준 · 시간이 미확인인 공고는 표시합니다.", "hint"))
        mm.addStretch(1)
        f.addRow("최대 통근 시간", mm)
        self.auto_commute = QCheckBox("수집할 때 직선거리와 자동차 통근 시간 계산 (API 키와 출발지 필요)")
        self.auto_commute.setChecked(s.auto_commute)
        f.addRow("자동 계산", self.auto_commute)
        col.addWidget(g)

        g = QGroupBox("잡플래닛 평점")
        f = QFormLayout(g)
        f.setHorizontalSpacing(18)
        self.auto_rating = QCheckBox("수집할 때 기업 평점 조회 (같은 회사는 한 번만 조회)")
        self.auto_rating.setChecked(s.auto_rating)
        f.addRow("자동 조회", self.auto_rating)
        col.addWidget(g)

        g = QGroupBox("데이터")
        f = QFormLayout(g)
        f.setHorizontalSpacing(18)
        f.setVerticalSpacing(10)
        path = _label(str(config.DATA_DIR), wrap=True)
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        f.addRow("저장 위치", path)
        dr = QHBoxLayout()
        dr.addWidget(_button("폴더 열기", self.open_data_dir))
        dr.addWidget(_button("저장 공고 백업", self.backup_db, tip="jobs.db를 원하는 곳에 복사합니다"))
        dr.addStretch(1)
        f.addRow("", dr)
        f.addRow("", _label("백업에는 저장 공고, 평점, 출발지 등 설정이 포함됩니다. API 키, 최신 공고 목록, 자동차 통근 시간은 포함되지 않습니다.",
                            "hint", wrap=True))
        col.addWidget(g)
        col.addWidget(_label("국내 공고 중 6개월 이내 마감, 상시 채용, 마감일 미확인 공고를 수집합니다.", "hint"))
        col.addStretch(1)
        self._baseline = self._snapshot()

    def _snapshot(self):
        return self.current(), self.api_key.text().strip().strip('"').strip("'")

    def is_dirty(self) -> bool:
        return bool(self.kw_entry.text().strip()) or self._snapshot() != self._baseline

    def reset(self) -> None:
        """저장하지 않은 입력을 버리고 저장된 설정으로 되돌린다."""
        s = self.win.ctrl.settings
        for key, box in self.src_boxes.items():
            box.setChecked(key in s.sources)
        self.kw_list.clear()
        self.kw_list.addItems(s.keywords)
        self.kw_entry.clear()
        self.region_field.set_regions(s.regions)
        self.career.setCurrentText(s.career)
        self.target_count.setValue(s.target_count)
        self.api_key.setText(config.KAKAO_REST_API_KEY)
        self.mask_key()
        self.home.setText(s.home_address)
        self.max_min.setValue(s.max_commute_min)
        self.auto_commute.setChecked(s.auto_commute)
        self.auto_rating.setChecked(s.auto_rating)
        self._baseline = self._snapshot()

    def _show_key_state(self):
        key = self.api_key.text().strip().strip('"').strip("'")
        if key != config.KAKAO_REST_API_KEY:
            message = "설정을 저장하면 새 키가 적용됩니다." if key else "설정을 저장하면 키가 삭제됩니다."
        elif not key:
            message = "통근 조회에는 API 키가 필요합니다. 공고 수집과 평점 조회는 키 없이도 가능합니다."
        elif not self.home.text().strip():
            message = "API 키가 등록되어 있습니다. 통근을 조회하려면 출발지를 입력하세요."
        else:
            message = "API 키가 등록되어 있습니다."
        self.key_state.setText(message)

    def mask_key(self):
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_toggle.setText("보기")

    def toggle_key(self):
        hidden = self.api_key.echoMode() == QLineEdit.EchoMode.Password
        self.api_key.setEchoMode(QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password)
        self.key_toggle.setText("숨기기" if hidden else "보기")

    def save_key(self) -> bool:
        """키 칸의 값을 api_key.txt에 저장한다. 형식이 이상하면 안내하고 False."""
        key = self.api_key.text().strip().strip('"').strip("'")
        if key == config.KAKAO_REST_API_KEY:
            return True
        if key and (len(key) < 20 or " " in key):
            dialogs.warn(self, "설정", "카카오 API 키 형식이 맞지 않습니다.\nREST API 키(32자리)를 그대로 붙여 넣으세요.")
            return False
        try:
            config.save_kakao_key(key)
        except OSError as e:
            dialogs.error(self, "설정", f"api_key.txt에 키를 저장하지 못했습니다: {e}")
            return False
        self.win.ctrl.home = None
        self._show_key_state()
        return True

    def add_kw(self):
        text = self.kw_entry.text().strip()
        existing = [self.kw_list.item(i).text() for i in range(self.kw_list.count())]
        if text and text not in existing:
            self.kw_list.addItem(text)
        self.kw_entry.clear()

    def del_kw(self):
        for item in self.kw_list.selectedItems():
            self.kw_list.takeItem(self.kw_list.row(item))

    def open_data_dir(self):
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(config.DATA_DIR)))

    def backup_db(self):
        default = str(Path.home() / "Documents" / f"jobs_backup_{datetime.now():%Y%m%d_%H%M}.db")
        path = dialogs.save_path(self, "저장 공고 백업", default, "DB (*.db)")
        if not path:
            return
        try:
            dest = sqlite3.connect(path)
            try:
                self.win.ctrl.storage.conn.backup(dest)
            finally:
                dest.close()
        except (OSError, sqlite3.Error) as e:
            log_exception("DB 백업", e)
            dialogs.error(self, "백업", f"백업하지 못했습니다.\n{short(e)}")
            return
        self.win.status(f"백업 완료: {path}")
        dialogs.info(self, "백업", f"저장 공고를 백업했습니다.\n{path}\n\n되돌리려면 프로그램을 끄고 이 파일을 "
                                   f"{config.DATA_DIR}\\jobs.db 로 복사하세요.")

    def current(self) -> UiSettings:
        sources = [k for k, box in self.src_boxes.items() if box.isChecked()]
        return UiSettings(keywords=[self.kw_list.item(i).text() for i in range(self.kw_list.count())],
                          sources=sources,
                          regions=self.region_field.regions(),
                          career=self.career.currentText(), target_count=self.target_count.value(),
                          auto_rating=self.auto_rating.isChecked(), auto_commute=self.auto_commute.isChecked(),
                          home_address=self.home.text().strip(), max_commute_min=self.max_min.value())

    def save(self, notify: bool = True) -> bool:
        """저장 버튼이나 화면 이동·종료 시 저장을 선택한 경우에만 적용한다."""
        self.add_kw()
        settings = self.current()
        errors = settings.validate()
        if errors:
            dialogs.warn(self, "설정", "\n".join(errors))
            return False
        if not self.save_key():
            return False
        try:
            self.win.ctrl.save_settings(settings)
        except sqlite3.Error as exc:
            dialogs.error(self, "설정 저장 실패", f"설정을 저장하지 못했습니다.\n{short(exc)}\n{hint(exc)}")
            return False
        self._baseline = self._snapshot()
        self.mask_key()
        self.win.status("설정을 저장했습니다.")
        if notify:
            dialogs.info(self, "설정", "저장되었습니다.")
        self.win.refresh()
        return True
