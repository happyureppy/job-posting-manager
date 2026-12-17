"""tkinter 메인 창: 탭 배치와 작업 스레드 관리.

- 수집·API 호출은 작업 스레드에서 돌리고, 결과는 queue로 받아 메인 스레드에서 화면에 반영한다.
  (tkinter 위젯과 sqlite 연결은 메인 스레드에서만 만진다)
- 데이터 규칙은 gui/controller.py, 탭 화면은 gui/tabs.py, 목록·상세 패널은 gui/widgets.py에 있다.
"""
from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

import config
from errlog import hint, log_exception, short
from gui.controller import Controller
from gui.tabs import LatestTab, SavedTab, SettingsTab
from models import SITE_NAMES, Job
from pipeline import collect


def _error_text(where: str, exc: BaseException, prefix: str = "") -> str:
    """오류를 로그 파일에 남기고 화면에 보일 문구를 만든다: 한 줄 요약, 할 일 안내, 로그 위치."""
    try:
        where_log = config.data_path_text("logs", log_exception(where, exc).name)
    except OSError:                       # 로그 파일조차 못 쓰는 경우에도 화면 안내는 한다
        where_log = "(로그 파일을 쓸 수 없음)"
    tip = hint(exc)
    return f"{prefix}{short(exc)}" + (f"\n\n{tip}" if tip else "") + f"\n\n자세한 내용: {where_log}"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"국내 채용공고 수집과 지원 관리  v{config.APP_VERSION}")
        self.geometry("1280x820")
        self.minsize(1000, 640)
        try:
            config.ensure_key_file()  # 처음 실행이면 빈 api_key.txt를 만들어 둔다
        except OSError as e:          # 폴더에 쓸 수 없어도 프로그램은 켠다 (키는 설정 탭에서 다시 저장 가능)
            log_exception("api_key.txt 만들기", e)
        self.ctrl = Controller()
        self.q: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self.busy = False
        self.rating_running = False
        self.rating_stop = threading.Event()
        self._last_rating_refresh = 0.0

        nb = self.notebook = ttk.Notebook(self)
        nb.pack(fill="both", expand=True)
        self.latest = LatestTab(nb, self)
        self.saved = SavedTab(nb, self)
        self.settings = SettingsTab(nb, self)
        nb.add(self.latest, text="최신 공고")
        nb.add(self.saved, text="저장 공고")
        nb.add(self.settings, text="설정")
        self.statusbar = ttk.Label(self, text="", anchor="w", padding=(8, 2))
        self.statusbar.pack(fill="x")
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.refresh()
        self.status(f"저장 공고 {len(self.ctrl.saved)}건을 불러왔습니다. '수집 시작'을 누르세요.")
        if self.ctrl.storage.recovered_from:
            messagebox.showwarning("저장 파일 복구", "jobs.db 파일이 손상되어 새로 만들었습니다.\n"
                                   f"이전 파일은 {config.data_path_text(self.ctrl.storage.recovered_from.name)}로 옮겨 두었습니다.")
        self.after(150, self.poll)
        self.after(400, self.first_run_intro)

    def first_run_intro(self) -> None:
        """처음 실행이고 카카오 키가 없으면 한 번만 안내하고, 원하면 설정 탭으로 보낸다."""
        storage = self.ctrl.storage
        if config.KAKAO_REST_API_KEY or storage.get_setting("intro_shown", False):
            return
        storage.set_setting("intro_shown", True)
        if messagebox.askyesno(
                "처음 오셨네요",
                "공고 수집과 블라인드 평점은 바로 쓸 수 있습니다.\n\n"
                "통근 시간(직선거리·대중교통)을 보려면 카카오 REST API 키가 필요합니다. "
                "developers.kakao.com에서 무료로 발급받아 설정 탭에 붙여 넣으세요.\n\n"
                "지금 설정 탭으로 이동할까요?"):
            self.notebook.select(self.settings)
            self.settings.key_entry.focus_set()

    def report_callback_exception(self, exc, val, tb) -> None:
        """버튼·클릭 등 화면 동작에서 예상하지 못한 오류가 나면, 콘솔에만 찍히고 사라지지 않게
        로그에 남기고 안내 창을 띄운다. (프로그램은 계속 쓸 수 있다)"""
        val = val.with_traceback(tb)
        try:
            self.set_busy(False)
        except Exception:
            pass
        messagebox.showerror("오류", _error_text("화면 동작", val, "처리하지 못한 오류가 났습니다: "))

    # ---- 공통 ----
    def status(self, text: str) -> None:
        self.statusbar.config(text=text)

    def refresh(self) -> None:
        now = datetime.now()
        self.latest.refresh(now)
        self.saved.refresh(now)

    def set_busy(self, busy: bool, text: str = "") -> None:
        self.busy = busy
        self.latest.start_btn.config(state="disabled" if busy else "normal")
        self.latest.stop_btn.config(state="normal" if busy else "disabled")
        if busy:
            self.latest.progress.start(12)
            self.status(text)
        else:
            self.latest.progress.stop()

    def run_bg(self, fn, text: str) -> None:
        """네트워크 작업 fn을 스레드에서 실행하고, 끝나면 fn이 돌려준 문구를 상태줄에 띄운다."""
        if self.busy:
            return
        self.set_busy(True, text)

        def work():
            try:
                self.q.put(("done_bg", fn()))
            except Exception as e:
                self.q.put(("error", _error_text(text, e)))
        threading.Thread(target=work, daemon=True).start()

    # ---- 수집 ----
    def start_collect(self) -> None:
        if self.busy:
            return
        if not self.settings.save(notify=False):
            return
        settings = self.ctrl.settings.to_collect()
        self.rating_stop.set()  # 이전 평점 조회가 돌고 있으면 멈춘다
        self.stop_event.clear()
        self.set_busy(True, "수집 중… (Chrome 창이 열립니다)")
        self.latest.write_log("수집 → 상세 확인 → 블라인드 평점 순서로 진행합니다." if settings.with_blind else
                              "수집 → 상세 확인 순서로 진행합니다. (블라인드 평점은 설정에서 끔)")
        self.latest.write_log(f"수집 시작: 검색어 {', '.join(settings.keywords)} / "
                              f"{'+'.join(SITE_NAMES[s] for s in settings.sources)}")
        s = self.ctrl.settings
        has_home = bool(s.auto_commute and s.home_address and config.KAKAO_REST_API_KEY)
        if not s.auto_commute:
            self.latest.write_log("통근 거리 계산: 끔 (필요한 공고만 '통근 조회' 버튼으로 계산할 수 있습니다)")
        elif not has_home:
            self.latest.write_log("통근 거리 계산: 출발지나 카카오 API 키가 없어 건너뜁니다")

        def work():
            try:
                result = collect(settings, log=lambda m: self.q.put(("log", m)), stop=self.stop_event.is_set)
            except Exception as e:
                self.q.put(("error", _error_text("수집", e, "수집 실패: ")))
                return
            if has_home and not self.stop_event.is_set():
                self.q.put(("log", "근무지 위치와 직선거리 계산 중…"))
                try:
                    err = self.ctrl.fill_straight(result.jobs)
                except Exception as e:    # 거리 계산이 실패해도 수집 결과는 보여준다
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
            ok = 0
            driver = None
            try:
                driver = make_driver(headless=config.BLIND_HEADLESS)
                for i, name in enumerate(names, 1):
                    if self.rating_stop.is_set():
                        break
                    r = blind.read_rating(driver, name, interval=config.BLIND_INTERVAL_SEC)
                    ok += r.rating_status == "ok"
                    self.q.put(("rating", (name, r, i, len(names))))
            except Exception as e:
                self.q.put(("log", " ".join(_error_text("평점 조회", e, "평점 조회 중단: ").split("\n\n"))))
            finally:
                if driver:
                    driver.quit()
                self.q.put(("ratings_done", (ok, len(names))))
        threading.Thread(target=work, daemon=True).start()

    # ---- 작업 스레드의 결과를 메인 스레드에서 반영 (DB 작업도 여기서) ----
    def poll(self) -> None:
        """150ms마다 작업 스레드가 보낸 메시지를 처리한다.
        한 메시지를 처리하다 오류가 나도 다음 poll은 반드시 예약한다 (안 그러면 화면이 '수집 중'에서 멈춘다)."""
        try:
            while True:
                try:
                    kind, payload = self.q.get_nowait()
                except queue.Empty:
                    break
                try:
                    self._handle(kind, payload)
                except Exception as e:
                    self.set_busy(False)
                    if kind == "ratings_done":
                        self.rating_running = False
                    text = _error_text(f"화면 반영({kind})", e)
                    self.latest.write_log(text)
                    self.status(text.splitlines()[0])
        finally:
            self.after(150, self.poll)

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
            if time.monotonic() - self._last_rating_refresh > 1.5 or i == n:  # 화면 갱신은 1.5초에 한 번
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
            self.latest.write_log(payload)
            messagebox.showerror("오류", payload)

    def on_close(self) -> None:
        """입력 중인 메모를 저장하고 닫는다. 저장에 실패해도 창은 반드시 닫힌다."""
        self.stop_event.set()
        self.rating_stop.set()
        for step in (self.latest.detail.save, self.saved.detail.save, self.ctrl.storage.close):
            try:
                step()
            except Exception as e:
                try:
                    log_exception("창 닫기", e)
                except OSError:
                    pass
        self.destroy()


def main() -> None:
    App().mainloop()
