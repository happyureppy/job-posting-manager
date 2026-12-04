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
from errlog import log_exception, short
from gui.controller import Controller
from gui.tabs import LatestTab, SavedTab, SettingsTab
from models import SITE_NAMES, Job
from pipeline import collect


def _error_text(where: str, exc: BaseException, prefix: str = "") -> str:
    """오류를 로그 파일에 남기고 화면에 보일 문구를 만든다."""
    path = log_exception(where, exc)
    return f"{prefix}{short(exc)}\n\n자세한 내용: data\\logs\\{path.name}"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("국내 채용공고 수집과 지원 관리")
        self.geometry("1280x820")
        self.minsize(1000, 640)
        config.ensure_key_file()  # 처음 실행이면 빈 api_key.txt를 만들어 둔다
        self.ctrl = Controller()
        self.q: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self.busy = False
        self.rating_running = False
        self.rating_stop = threading.Event()
        self._last_rating_refresh = 0.0

        nb = ttk.Notebook(self)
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
        self.after(150, self.poll)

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
                if has_home and not self.stop_event.is_set():
                    self.q.put(("log", "근무지 위치와 직선거리 계산 중…"))
                    err = self.ctrl.fill_straight(result.jobs)
                    if err:
                        self.q.put(("log", err))
                self.q.put(("collected", result))
            except Exception as e:
                self.q.put(("error", _error_text("수집", e, "수집 실패: ")))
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
        aliases = dict(self.ctrl.settings.blind_aliases)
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
                    r = blind.read_rating(driver, name, aliases.get(name), interval=config.BLIND_INTERVAL_SEC)
                    ok += r.rating_status == "ok"
                    self.q.put(("rating", (name, r, i, len(names))))
            except Exception as e:
                path = log_exception("평점 조회", e)
                self.q.put(("log", f"평점 조회 중단: {short(e)} (자세한 내용: data\\logs\\{path.name})"))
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
        self.latest.detail.save()
        self.saved.detail.save()
        self.stop_event.set()
        self.rating_stop.set()
        self.ctrl.storage.close()
        self.destroy()


def main() -> None:
    App().mainloop()
