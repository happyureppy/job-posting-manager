"""메인 창 (PySide6). 왼쪽 메뉴 + 페이지, 작업 스레드와 화면 연결.

작업 구조는 tkinter 화면(gui/app.py)과 같다:
수집·평점·통근 조회는 threading 작업 스레드에서 돌고, 결과는 queue.Queue로 보낸다.
화면은 QTimer로 150ms마다 큐를 확인해 반영한다 (DB 작업도 화면 스레드에서만 한다).
"""
from __future__ import annotations

import queue
import sys
import threading
import time
import traceback
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

import config
from errlog import hint, log_exception, short
from gui.controller import Controller
from models import SITE_NAMES, Job
from pipeline import collect
from qtui import dialogs, theme
from qtui.guide import GuideDialog
from qtui.pages import LatestPage, SavedPage, SettingsPage


def _error_text(where: str, exc: BaseException, prefix: str = "") -> str:
    """오류를 로그 파일에 남기고 화면에 보일 문구를 만든다: 한 줄 요약, 할 일 안내, 로그 위치."""
    try:
        where_log = config.data_path_text("logs", log_exception(where, exc).name)
    except OSError:
        where_log = "(로그 파일을 쓸 수 없음)"
    tip = hint(exc)
    return f"{prefix}{short(exc)}" + (f"\n\n{tip}" if tip else "") + f"\n\n자세한 내용: {where_log}"


class MainWindow(QMainWindow):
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
        self.rating_running = False
        self.rating_stop = threading.Event()
        self._last_rating_refresh = 0.0

        root = QWidget()
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        side = QWidget()
        side.setFixedWidth(190)
        side.setStyleSheet("background: #FFFFFF;")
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
        guide_btn = QPushButton("사용법")
        guide_btn.setObjectName("navLink")
        guide_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        guide_btn.clicked.connect(lambda: self.show_guide(auto=False))
        sv.addWidget(guide_btn)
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
        self.status(f"저장 공고 {len(self.ctrl.saved)}건을 불러왔습니다. '수집 시작'을 누르세요.")
        if self.ctrl.storage.recovered_from:
            QTimer.singleShot(0, lambda: dialogs.warn(
                self, "저장 파일 복구", "jobs.db 파일이 손상되어 새로 만들었습니다.\n"
                f"이전 파일은 {config.data_path_text(self.ctrl.storage.recovered_from.name)}로 옮겨 두었습니다."))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(150)
        QTimer.singleShot(400, lambda: self.show_guide(auto=True))

    # ---- 공통 ----
    def _go(self, row: int) -> None:
        if row < 0 or row == self.stack.currentIndex():
            return
        if self.stack.currentWidget() is self.settings and not self.confirm_settings():
            self.nav.blockSignals(True)          # 취소: 설정 화면에 머문다
            self.nav.setCurrentRow(self.stack.indexOf(self.settings))
            self.nav.blockSignals(False)
            return
        for page in (self.latest, self.saved):   # 페이지를 떠나기 전에 메모 저장
            page.detail.save()
        self.stack.setCurrentIndex(row)

    def confirm_settings(self) -> bool:
        """설정에 저장하지 않은 변경이 있으면 저장할지 묻는다. 계속 진행해도 되면 True."""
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
        if busy and text:
            self.status(text)

    def show_guide(self, auto: bool) -> None:
        """사용법 팝업. auto면 '다시 표시하지 않음'을 고른 적이 없을 때만 띄운다."""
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
        """화면 동작 중 처리하지 못한 오류: 로그에 남기고 안내 창을 띄운다 (프로그램은 계속 쓸 수 있다)."""
        if exc is None:
            exc = exc_type()
        exc = exc.with_traceback(tb)
        try:
            self.set_busy(False)
        except Exception:  # noqa: BLE001
            pass
        dialogs.error(self, "오류", _error_text("화면 동작", exc, "처리하지 못한 오류가 났습니다: "))

    def run_bg(self, fn, text: str) -> None:
        """네트워크 작업 fn을 스레드에서 실행하고, 끝나면 fn이 돌려준 문구를 상태줄에 띄운다."""
        if self.busy:
            return
        self.set_busy(True, text)

        def work():
            try:
                self.q.put(("done_bg", fn()))
            except Exception as e:  # noqa: BLE001
                self.q.put(("error", _error_text(text, e)))
        threading.Thread(target=work, daemon=True).start()

    # ---- 수집 ----
    def start_collect(self) -> None:
        if self.busy:
            return
        if not self.settings.save(notify=False):
            self.go_settings()
            return
        settings = self.ctrl.settings.to_collect()
        self.rating_stop.set()
        self.stop_event.clear()
        self.set_busy(True, "수집 중… (Chrome 창이 열립니다)")
        log = self.latest.write_log
        log("수집 → 상세 확인 → 블라인드 평점 순서로 진행합니다." if settings.with_blind else
            "수집 → 상세 확인 순서로 진행합니다. (블라인드 평점은 설정에서 끔)")
        log(f"수집 시작: 검색어 {', '.join(settings.keywords)} / {'+'.join(SITE_NAMES[s] for s in settings.sources)}")
        s = self.ctrl.settings
        has_home = bool(s.auto_commute and s.home_address and config.KAKAO_REST_API_KEY)
        if not s.auto_commute:
            log("통근 거리 계산: 끔 (필요한 공고만 '통근 조회' 버튼으로 계산할 수 있습니다)")
        elif not has_home:
            log("통근 거리 계산: 출발지나 카카오 API 키가 없어 건너뜁니다")

        def work():
            try:
                result = collect(settings, log=lambda m: self.q.put(("log", m)), stop=self.stop_event.is_set)
            except Exception as e:  # noqa: BLE001
                self.q.put(("error", _error_text("수집", e, "수집 실패: ")))
                return
            if has_home and not self.stop_event.is_set():
                self.q.put(("log", "근무지 위치와 직선거리 계산 중…"))
                try:
                    err = self.ctrl.fill_straight(result.jobs)
                except Exception as e:  # noqa: BLE001 - 거리 계산이 실패해도 수집 결과는 보여준다
                    err = _error_text("직선거리 계산", e, "직선거리 계산 실패: ").splitlines()[0]
                if err:
                    self.q.put(("log", err))
            self.q.put(("collected", result))
        threading.Thread(target=work, daemon=True).start()

    def stop_collect(self) -> None:
        self.stop_event.set()
        self.latest.write_log("중지 요청: 현재 페이지까지만 처리합니다.")

    # ---- 블라인드 평점 (수집과 별도 스레드, 그동안 목록은 계속 쓸 수 있음) ----
    def start_ratings(self, jobs: list[Job], force: bool = False) -> None:
        if self.rating_running:
            self.status("평점 조회가 이미 진행 중입니다.")
            return
        names = self.ctrl.rating_targets(jobs, force=force)
        if not names:
            self.status("조회할 회사가 없습니다.")
            return
        self.rating_running = True
        self.rating_stop.clear()
        self.latest.write_log(f"블라인드 평점 조회 시작: {len(names)}개 회사")

        def work():
            from scraper import blind
            from scraper.driver import make_driver
            ok, driver = 0, None
            try:
                driver = make_driver(headless=config.BLIND_HEADLESS)
                for i, name in enumerate(names, 1):
                    if self.rating_stop.is_set():
                        break
                    r = blind.read_rating(driver, name, interval=config.BLIND_INTERVAL_SEC)
                    ok += r.rating_status == "ok"
                    self.q.put(("rating", (name, r, i, len(names))))
            except Exception as e:  # noqa: BLE001
                self.q.put(("log", " ".join(_error_text("평점 조회", e, "평점 조회 중단: ").split("\n\n"))))
            finally:
                if driver:
                    driver.quit()
                self.q.put(("ratings_done", (ok, len(names))))
        threading.Thread(target=work, daemon=True).start()

    # ---- 작업 스레드의 결과를 화면 스레드에서 반영 ----
    def poll(self) -> None:
        """한 메시지를 처리하다 오류가 나도 나머지는 계속 처리한다 (화면이 '수집 중'에서 멈추지 않게)."""
        while True:
            try:
                kind, payload = self.q.get_nowait()
            except queue.Empty:
                return
            try:
                self._handle(kind, payload)
            except Exception as e:  # noqa: BLE001
                self.set_busy(False)
                if kind == "ratings_done":
                    self.rating_running = False
                text = _error_text(f"화면 반영({kind})", e)
                self.latest.write_log(text)
                self.status(text.splitlines()[0])

    def _handle(self, kind: str, payload) -> None:
        if kind == "log":
            self.latest.write_log(payload)
            self.status(payload)
        elif kind == "collected":
            self.set_busy(False)
            self.ctrl.accept_results(payload.jobs)
            secs = sum(payload.seconds.values())
            msg = f"수집 완료: {len(payload.jobs)}건 (원본 {payload.raw_count}건, {secs:.0f}초)"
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
            ok, n = payload
            self.rating_running = False
            msg = f"평점 조회 완료: {n}개 회사 중 {ok}곳 확인 (나머지는 '기업 확인 필요' 등으로 표시)"
            self.latest.write_log(msg)
            self.status(msg)
            self.refresh()
        elif kind == "done_bg":
            self.set_busy(False)
            self.status(payload or "완료")
            self.refresh()
        elif kind == "error":
            self.set_busy(False)
            self.status(payload.splitlines()[0])
            self.latest.write_log(payload)
            dialogs.error(self, "오류", payload)

    def closeEvent(self, event):  # noqa: N802
        """입력 중인 메모를 저장하고 닫는다. 저장에 실패해도 창은 반드시 닫힌다.
        설정에 저장하지 않은 변경이 있으면 먼저 묻는다 ('취소'면 닫지 않는다)."""
        try:
            if not self.confirm_settings():
                event.ignore()
                return
        except Exception as e:  # noqa: BLE001 - 묻다가 오류가 나도 닫기는 진행
            log_exception("창 닫기(설정 확인)", e)
        self.stop_event.set()
        self.rating_stop.set()
        self.timer.stop()
        for step in (self.latest.detail.save, self.saved.detail.save, self.ctrl.storage.close):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                try:
                    log_exception("창 닫기", e)
                except OSError:
                    pass
        event.accept()


def make_app() -> QApplication:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("채용공고 관리")
    app.setStyle("Fusion")
    try:   # Qt 6.8+: Windows 다크 모드를 따라가지 않고 밝은 화면으로
        from PySide6.QtCore import Qt
        app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    except (AttributeError, ImportError):
        pass
    app.setPalette(theme.light_palette())
    app.setStyleSheet(theme.stylesheet())
    return app


def main() -> None:
    app = make_app()
    win = MainWindow()

    def hook(exc_type, exc, tb):
        try:
            win.handle_exception(exc_type, exc, tb)
        except Exception:  # noqa: BLE001 - 안내 창도 못 띄우면 콘솔에라도 남긴다
            traceback.print_exception(exc_type, exc, tb)
    sys.excepthook = hook
    win.show()
    app.exec()

