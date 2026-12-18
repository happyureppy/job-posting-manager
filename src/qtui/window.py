"""메인 창: 왼쪽 메뉴와 세 페이지.

수집·평점·통근 조회는 작업 스레드에서 돌고 결과는 queue.Queue로 보낸다.
화면 스레드는 150ms마다 큐를 비우며 반영한다 (Qt 위젯은 화면 스레드에서만 만진다).
"""
from __future__ import annotations

import queue
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

import config
from errlog import hint, log_exception, short
from controller import Controller
from models import SITE_NAMES, Job
from pipeline import collect
from qtui import dialogs, theme
from qtui.guide import GuideDialog
from qtui.pages import LatestPage, SavedPage, SettingsPage


def _error_text(where: str, exc: BaseException, prefix: str = "") -> str:
    """오류를 기록하고 화면에 보일 문구(요약 + 해결 안내 + 로그 위치)를 만든다."""
    try:
        where_log = config.data_path_text("logs", log_exception(where, exc).name)
    except OSError:
        where_log = "(로그 파일을 쓸 수 없음)"
    tip = hint(exc)
    return f"{prefix}{short(exc)}" + (f"\n\n{tip}" if tip else "") + f"\n\n자세한 내용: {where_log}"


class MainWindow(QMainWindow):
    """창 전체와 작업 스레드 관리."""
    NAV = ["최신 공고", "저장 공고", "설정"]

    def __init__(self, ctrl: Controller | None = None):
        super().__init__()
        self.setWindowTitle(f"채용공고 관리  v{config.APP_VERSION}")
        self.resize(1360, 860)
        self.setMinimumSize(1080, 660)
        try:
            config.ensure_key_file()
        except OSError as e:
            log_exception("api_key.txt 만들기", e)
        self.ctrl = ctrl or Controller()
        self.q: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self.busy = False
        self._last_rating_refresh = 0.0

        root = QWidget()
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        side = QWidget()
        side.setFixedWidth(190)
        side.setObjectName("sidebar")
        sv = QVBoxLayout(side)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(0)
        brand = QLabel("채용공고 관리")
        brand.setObjectName("brand")
        ver = QLabel(f"v{config.APP_VERSION}")
        ver.setObjectName("version")
        sv.addWidget(brand)
        sv.addWidget(ver)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        for name in self.NAV:
            QListWidgetItem(name, self.nav)
        sv.addWidget(self.nav, 1)
        footer = QHBoxLayout()
        footer.setContentsMargins(14, 12, 14, 16)
        self.guide_btn = QPushButton("사용법")
        self.guide_btn.setObjectName("guideButton")
        self.guide_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.guide_btn.clicked.connect(lambda: self.show_guide(auto=False))
        footer.addWidget(self.guide_btn)
        sv.addLayout(footer)
        h.addWidget(side)

        self.stack = QStackedWidget()
        self.latest = LatestPage(self)
        self.saved = SavedPage(self)
        self.settings = SettingsPage(self)
        for page in (self.latest, self.saved, self.settings):
            self.stack.addWidget(page)
        h.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self.nav.currentRowChanged.connect(self._go)
        self.nav.setCurrentRow(0)

        self.refresh()
        if self.ctrl.settings.validate():
            self.status("설정에서 검색어와 수집 사이트를 확인하고 설정을 저장하세요.")
        else:
            self.status(f"저장 공고 {len(self.ctrl.saved)}건을 불러왔습니다. '수집 시작'을 누르세요.")
        if self.ctrl.storage.recovered_from:
            QTimer.singleShot(0, lambda: dialogs.warn(
                self, "저장 파일 복구", "jobs.db 파일이 손상되어 새로 만들었습니다.\n"
                f"이전 파일은 {config.data_path_text(self.ctrl.storage.recovered_from.name)}로 옮겨 두었습니다."))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(150)
        QTimer.singleShot(400, lambda: self.show_guide(auto=True))

    def _go(self, row: int) -> None:
        if row < 0 or row == self.stack.currentIndex():
            return
        if self.stack.currentWidget() is self.settings and not self.confirm_settings():
            self.nav.blockSignals(True)
            self.nav.setCurrentRow(self.stack.indexOf(self.settings))
            self.nav.blockSignals(False)
            return
        for page in (self.latest, self.saved):
            page.detail.save()
        if self.stack.currentWidget() is self.settings:
            self.settings.mask_key()
        self.stack.setCurrentIndex(row)

    def confirm_settings(self) -> bool:
        """설정에 저장하지 않은 변경이 있으면 묻는다. 계속해도 되면 True."""
        if not self.settings.is_dirty():
            return True
        answer = dialogs.ask_save(self, "설정 저장", "저장하지 않은 설정 변경이 있습니다.\n저장할까요?")
        if answer == "save":
            return self.settings.save(notify=False)
        if answer == "discard":
            self.settings.reset()
            self.status("설정 변경을 저장하지 않았습니다.")
            return True
        return False

    def go_settings(self) -> None:
        self.nav.setCurrentRow(2)

    def status(self, text: str) -> None:
        self.statusBar().showMessage(text)

    def refresh(self) -> None:
        now = datetime.now()
        self.latest.refresh(now)
        self.saved.refresh(now)
        self.nav.item(0).setText(f"최신 공고   {len(self.ctrl.latest)}" if self.ctrl.latest else "최신 공고")
        self.nav.item(1).setText(f"저장 공고   {len(self.ctrl.saved)}" if self.ctrl.saved else "저장 공고")

    def set_busy(self, busy: bool, text: str = "") -> None:
        self.busy = busy
        self.latest.set_busy(busy)
        self.saved.stop_btn.setVisible(busy)
        self.settings.setEnabled(not busy)
        for page in (self.latest, self.saved):
            page.commute_btn.setEnabled(not busy)
            page.rating_btn.setEnabled(not busy)
        if busy and text:
            self.status(text)

    def show_guide(self, auto: bool) -> None:
        storage = self.ctrl.storage
        hidden = bool(storage.get_setting("guide_hidden", False))
        if auto and hidden:
            return
        dlg = GuideDialog(self, has_key=bool(config.KAKAO_REST_API_KEY), hidden=hidden)
        dialogs.run(dlg)
        if dlg.dont_show_again() != hidden:
            storage.set_setting("guide_hidden", dlg.dont_show_again())
        if dlg.go_settings:
            self.go_settings()
            if not config.KAKAO_REST_API_KEY:
                self.settings.api_key.setFocus()

    def handle_exception(self, exc_type, exc, tb) -> None:
        """처리하지 못한 오류도 창을 닫지 않고 알린다."""
        if exc is None:
            exc = exc_type()
        exc = exc.with_traceback(tb)
        try:
            self.set_busy(False)
        except Exception:
            pass
        dialogs.error(self, "오류", _error_text("화면 동작", exc, "처리하지 못한 오류가 났습니다: "))

    def start_commute(self, jobs: list[Job], note: str = "") -> None:
        """통근 조회 결과는 화면 스레드에서 두 탭에 반영한다."""
        if self.busy:
            return
        text = f"직선거리·자동차 시간 {len(jobs)}건 조회 중…"
        self.stop_event.clear()
        self.set_busy(True, text)

        def work():
            try:
                msg = self.ctrl.fill_drive(jobs, stop=self.stop_event.is_set)
                self.q.put(("commute_done", (jobs, msg + note)))
            except Exception as e:
                self.q.put(("error", _error_text(text, e)))
        threading.Thread(target=work, daemon=True).start()

    def start_collect(self) -> None:
        """마지막으로 저장한 조건으로 수집한다. 입력 중인 설정은 읽거나 저장하지 않는다."""
        if self.busy:
            return
        s = self.ctrl.settings
        errors = s.validate()
        if errors:
            self.go_settings()
            self.status(" ".join(errors))
            dialogs.warn(self, "수집 조건 확인", "\n".join(errors) + "\n조건을 정한 뒤 '설정 저장'을 누르세요.")
            if not s.keywords:
                self.settings.kw_entry.setFocus()
            return
        settings = s.to_collect()
        self.stop_event.clear()
        self.set_busy(True, "수집 중… (Chrome 창이 열립니다)")
        log = self.latest.write_log
        log("수집 → 상세 확인 → 잡플래닛 평점 순서로 진행합니다." if settings.with_rating else
            "수집 → 상세 확인 순서로 진행합니다. (잡플래닛 평점은 설정에서 끔)")
        log(f"수집 시작: 검색어 {', '.join(settings.keywords)} / {'+'.join(SITE_NAMES[s] for s in settings.sources)}")
        has_home = bool(s.auto_commute and s.home_address and config.KAKAO_REST_API_KEY)
        if not s.auto_commute:
            log("자동 통근 계산이 꺼져 있습니다. 필요할 때 '통근 조회'를 누르세요.")
        elif not has_home:
            log("통근 계산: 출발지나 카카오 API 키가 없어 건너뜁니다")

        def work():
            try:
                result = collect(settings, log=lambda m: self.q.put(("log", m)), stop=self.stop_event.is_set)
            except Exception as e:
                self.q.put(("error", _error_text("수집", e, "수집 실패: ")))
                return
            if has_home and not self.stop_event.is_set() and result.jobs:
                self.q.put(("log", f"통근 계산 중: {len(result.jobs)}건의 직선거리와 자동차 시간…"))
                try:
                    msg = self.ctrl.fill_drive(result.jobs, stop=self.stop_event.is_set)
                except Exception as e:
                    msg = _error_text("통근 계산", e, "통근 계산 실패: ").splitlines()[0]
                self.q.put(("log", msg))
            result.stopped = result.stopped or self.stop_event.is_set()
            self.q.put(("collected", result))
        threading.Thread(target=work, daemon=True).start()

    def stop_collect(self) -> None:
        self.stop_event.set()
        self.latest.write_log("중지 요청: 진행 중인 요청 묶음까지만 처리합니다.")

    def start_ratings(self, jobs: list[Job], force: bool = False) -> None:
        """평점 조회 (수집과 별도 스레드, 창 없는 Chrome). 그동안 목록은 계속 쓸 수 있다."""
        if self.busy:
            self.status("진행 중인 작업을 마친 뒤 평점을 조회할 수 있습니다.")
            return
        names = self.ctrl.rating_targets(jobs, force=force)
        if not names:
            self.status("조회할 회사가 없습니다.")
            return
        self.stop_event.clear()
        self.set_busy(True, "평점 조회 중…")
        self.latest.write_log(f"잡플래닛 평점 조회 시작: {len(names)}개 회사")

        def work():
            ok, driver, count = 0, None, 0

            def each(name, r):
                nonlocal ok, count
                count += 1
                ok += r.rating_status == "ok"
                self.q.put(("rating", (name, r, count, len(names))))
            try:
                from scraper import jobplanet
                from scraper.driver import make_driver
                driver = make_driver(headless=config.RATING_HEADLESS)
                jobplanet.read_ratings(driver, names, log=lambda m: self.q.put(("log", m)),
                                       stop=self.stop_event.is_set, on_result=each,
                                       interval=config.RATING_INTERVAL_SEC)
            except Exception as e:
                self.q.put(("log", " ".join(_error_text("평점 조회", e, "평점 조회 중단: ").split("\n\n"))))
            finally:
                try:
                    if driver:
                        driver.quit()
                except Exception as e:
                    self.q.put(("log", _error_text("평점 조회 창 종료", e)))
                finally:
                    self.q.put(("ratings_done", (ok, count, len(names))))
        threading.Thread(target=work, daemon=True).start()

    def poll(self) -> None:
        """작업 스레드의 결과를 반영한다. 한 메시지에서 오류가 나도 나머지는 계속 처리한다."""
        while True:
            try:
                kind, payload = self.q.get_nowait()
            except queue.Empty:
                return
            try:
                self._handle(kind, payload)
            except Exception as e:
                if kind not in ("log", "rating"):
                    self.set_busy(False)
                text = _error_text(f"화면 반영({kind})", e)
                self.latest.write_log(text)
                self.status(text.splitlines()[0])

    def _handle(self, kind: str, payload) -> None:
        if kind == "log":
            self.latest.write_log(payload)
            self.status(payload)
        elif kind == "collected":
            self.set_busy(False)
            if payload.failed or (payload.stopped and not payload.jobs):
                reason = "수집 실패" if payload.failed else "수집 중지"
                msg = f"{reason} · 이전 목록을 유지합니다. 진행 기록을 확인하세요."
                self.latest.write_log(msg)
                self.status(msg)
                return
            self.ctrl.accept_results(payload.jobs)
            self.latest.model.clear_checks()
            secs = sum(payload.seconds.values())
            state = "수집 중지" if payload.stopped else "수집 완료"
            if "중단" in payload.statuses:
                state = "수집 중단"
            elif payload.search_errors:
                state += f" · 일부 검색 실패 {payload.search_errors}건"
            msg = f"{state}: {len(payload.jobs)}건 (원본 {payload.raw_count}건, {secs:.0f}초)"
            self.latest.write_log(msg)
            self.status(msg)
            self.refresh()
        elif kind == "rating":
            name, r, i, n = payload
            self.ctrl.apply_rating(name, r)
            self.status(f"평점 조회 {i}/{n}: {name} → {r.rating if r.rating is not None else r.rating_status}")
            if time.monotonic() - self._last_rating_refresh > 1.5 or i == n:
                self._last_rating_refresh = time.monotonic()
                self.refresh()
        elif kind == "ratings_done":
            ok, count, n = payload
            self.set_busy(False)
            state = "완료" if count == n else "중단"
            msg = f"평점 조회 {state}: {n}개 회사 중 {count}곳 조회, {ok}곳 평점 확인"
            self.latest.write_log(msg)
            self.status(msg)
            self.refresh()
        elif kind == "commute_done":
            self.set_busy(False)
            jobs, msg = payload
            self.ctrl.sync_drive(jobs)
            self.status(msg)
            self.refresh()
        elif kind == "error":
            self.set_busy(False)
            self.status(payload.splitlines()[0])
            self.latest.write_log(payload)
            dialogs.error(self, "오류", payload)

    def closeEvent(self, event):
        """입력 중인 메모를 저장하고 닫는다. 설정을 저장하지 않았으면 먼저 묻는다."""
        try:
            if not self.confirm_settings():
                event.ignore()
                return
        except Exception as e:
            event.ignore()
            dialogs.error(self, "설정 확인", _error_text("창 닫기(설정 확인)", e))
            return
        self.stop_event.set()
        self.timer.stop()
        for step in (self.latest.detail.save, self.saved.detail.save, self.ctrl.storage.close):
            try:
                step()
            except Exception as e:
                try:
                    log_exception("창 닫기", e)
                except OSError:
                    pass
        event.accept()


def make_app() -> QApplication:
    """밝은 스타일을 입힌 QApplication."""
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("채용공고 관리")
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("job_manager.ico"))))
    app.setStyle("Fusion")
    try:
        from PySide6.QtCore import Qt
        app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    except (AttributeError, ImportError):
        pass
    app.setPalette(theme.light_palette())
    app.setStyleSheet(theme.stylesheet())
    return app


def main() -> None:
    """창을 띄우고 이벤트 루프를 돈다."""
    app = make_app()
    win = MainWindow()

    def hook(exc_type, exc, tb):
        try:
            win.handle_exception(exc_type, exc, tb)
        except Exception:
            traceback.print_exception(exc_type, exc, tb)
    sys.excepthook = hook
    win.show()
    app.exec()
