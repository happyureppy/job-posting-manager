"""탭 화면: 최신 공고 / 저장 공고 / 설정."""
from __future__ import annotations

import tkinter as tk
from datetime import date, datetime
from tkinter import filedialog, messagebox, ttk
from typing import TYPE_CHECKING

import config
from errlog import hint, log_exception, short
from gui.controller import UiSettings, aliases_text, parse_aliases
from gui.widgets import DetailPanel, JobTable
from models import Job

if TYPE_CHECKING:
    from gui.app import App

SORTS = {"마감 임박순": "deadline", "통근 짧은 순": "commute"}


class ListTab(ttk.Frame):
    """최신 공고·저장 공고 탭의 공통 틀: 도구줄 + 목록 + 상세 패널."""
    which = "latest"

    def __init__(self, master, app: "App"):
        super().__init__(master, padding=6)
        self.app = app
        self.bar = ttk.Frame(self)
        self.bar.pack(fill="x")
        opts = ttk.Frame(self)
        opts.pack(fill="x", pady=(4, 4))
        ttk.Label(opts, text="정렬").pack(side="left")
        self.sort = ttk.Combobox(opts, values=list(SORTS), state="readonly", width=12)
        self.sort.set("마감 임박순")
        self.sort.pack(side="left", padx=4)
        self.sort.bind("<<ComboboxSelected>>", lambda e: app.refresh())
        self.within = tk.BooleanVar()
        ttk.Checkbutton(opts, text="최대 통근 시간 이내만", variable=self.within, command=app.refresh).pack(side="left", padx=8)
        ttk.Button(opts, text="통근 조회 (선택 공고, 없으면 위 10건)", command=self.transit).pack(side="left", padx=4)
        ttk.Button(opts, text="평점 조회 (선택 공고, 없으면 목록 전체)", command=self.ratings).pack(side="left", padx=4)
        self.count = ttk.Label(opts, text="")
        self.count.pack(side="right")
        pane = ttk.PanedWindow(self, orient="vertical")
        pane.pack(fill="both", expand=True)
        self.table = JobTable(pane, self.on_select, self.toggle)
        self.detail = DetailPanel(pane, app)
        pane.add(self.table, weight=4)
        pane.add(self.detail, weight=1)

    def toggle(self, job: Job) -> None:
        """☐/☑ 클릭. 저장 여부는 클릭한 순간의 상태로 판단한다.
        (입력 중이던 메모를 먼저 저장하면서 공고가 '저장됨'이 되어도, ☐를 눌렀으면 저장으로 처리)"""
        was_saved = job.saved
        self.detail.save()
        if not was_saved:
            self.app.ctrl.set_record(job, True, job.applied, job.memo)
            self.app.status(f"'{job.title[:25]}' 저장했습니다")
            self.app.refresh()
            return
        if job.saved and (job.applied or job.memo):
            if not messagebox.askyesno("저장 취소", f"'{job.title[:30]}'의 지원 완료·메모 기록도 지워집니다. 저장을 취소할까요?"):
                return
        saved = self.app.ctrl.toggle_saved(job)
        self.app.status(f"'{job.title[:25]}' {'저장했습니다' if saved else '저장을 취소했습니다'}")
        self.app.refresh()

    def on_select(self, jobs):
        self.detail.save()  # 다른 공고로 넘어가기 전에 메모 저장
        self.detail.set_job(jobs[0] if jobs else None)

    def refresh(self, now: datetime) -> None:
        jobs = self.app.ctrl.view(self.which, SORTS[self.sort.get()], self.within.get(), now=now)
        self.table.show(jobs, now)
        expired = sum(1 for j in jobs if j.is_expired(now))
        self.count.config(text=f"{len(jobs)}건" + (f" (마감 지남 {expired}건)" if expired else ""))
        sel = self.table.selected()
        self.detail.set_job(sel[0] if sel else None)

    def transit(self):
        """선택한 공고, 선택이 없으면 화면 위에서부터 아직 조회하지 않은 공고 10건의 대중교통 시간을 조회한다.
        이미 조회한 공고는 건너뛰므로, 다시 누르면 그다음 10건을 조회한다."""
        selected = self.table.selected()
        candidates = selected or self.table.visible()
        if not candidates:
            return
        jobs, skipped = self.app.ctrl.transit_targets(candidates, limit=None if selected else 10)
        if not jobs:
            self.app.status("모두 이미 조회한 공고입니다. (출발지를 바꾸면 다시 조회합니다)")
            return
        note = f" (이미 조회한 {skipped}건은 건너뜀)" if skipped else ""

        def work():
            return self.app.ctrl.fill_transit(jobs) + note
        self.app.run_bg(work, f"대중교통 {len(jobs)}건 조회 중…")

    def ratings(self):
        jobs = self.table.selected() or self.table.visible()
        self.app.start_ratings(jobs, force=True)


class LatestTab(ListTab):
    which = "latest"

    def __init__(self, master, app):
        super().__init__(master, app)
        self.start_btn = ttk.Button(self.bar, text="수집 시작", command=app.start_collect)
        self.start_btn.pack(side="left")
        self.stop_btn = ttk.Button(self.bar, text="중지", command=app.stop_collect, state="disabled")
        self.stop_btn.pack(side="left", padx=4)
        self.progress = ttk.Progressbar(self.bar, mode="indeterminate", length=160)
        self.progress.pack(side="left", padx=8)
        self.log = tk.Text(self, height=4, state="disabled", wrap="none")
        self.log.pack(fill="x", pady=(4, 0))

    def write_log(self, text: str) -> None:
        """진행 상황을 화면 아래 로그 칸과 logs/collect_날짜.log에 함께 남긴다."""
        line = f"{datetime.now():%H:%M:%S} {text}"
        try:
            config.LOG_DIR.mkdir(parents=True, exist_ok=True)
            with (config.LOG_DIR / f"collect_{datetime.now():%Y%m%d}.log").open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass
        self.log.config(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.config(state="disabled")


class SavedTab(ListTab):
    which = "saved"

    def __init__(self, master, app):
        super().__init__(master, app)
        ttk.Button(self.bar, text="저장 취소", command=self.unsave).pack(side="left")
        ttk.Button(self.bar, text="Excel 내보내기", command=self.export).pack(side="left", padx=4)
        ttk.Label(self.bar, text="관심·지원 완료·메모가 있는 공고는 마감 후에도 저장 취소 전까지 남습니다.",
                  foreground="#666").pack(side="left", padx=8)

    def unsave(self):
        jobs = self.table.selected()
        if not jobs:
            return
        if not messagebox.askyesno("저장 취소", f"{len(jobs)}건의 저장을 취소할까요?\n관심·지원·메모 기록도 함께 지워집니다."):
            return
        for job in jobs:
            self.app.ctrl.unsave(job)
        self.app.refresh()

    def export(self):
        if not self.app.ctrl.saved:
            messagebox.showinfo("Excel", "저장된 공고가 없습니다.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")],
                                            initialfile=f"저장공고_{date.today():%Y%m%d}.xlsx")
        if not path:
            return
        try:
            self.app.ctrl.export(path)
        except OSError as e:   # 같은 이름의 파일이 Excel에 열려 있거나, 쓸 수 없는 폴더
            log_exception("Excel 내보내기", e)
            messagebox.showerror("Excel", f"Excel 파일을 저장하지 못했습니다.\n{short(e)}\n\n"
                                 f"{hint(e) or '다른 폴더나 파일 이름으로 다시 저장해 보세요.'}")
            return
        self.app.status(f"Excel 저장: {path}")


class SettingsTab(ttk.Frame):
    """수집 조건, 카카오 API 키, 통근·평점 설정. '설정 저장'을 누르면 jobs.db와 api_key.txt에 저장한다."""

    def __init__(self, master, app: "App"):
        super().__init__(master, padding=12)
        self.app = app
        s = app.ctrl.settings
        self.regions = tk.StringVar(value=", ".join(s.regions))
        self.career = tk.StringVar(value=s.career)
        self.target_count = tk.IntVar(value=s.target_count)
        self.auto_rating = tk.BooleanVar(value=s.auto_rating)
        self.auto_commute = tk.BooleanVar(value=s.auto_commute)
        self.home = tk.StringVar(value=s.home_address)
        self.max_min = tk.IntVar(value=s.max_commute_min)
        self.src_jobkorea = tk.BooleanVar(value="jobkorea" in s.sources)
        self.src_saramin = tk.BooleanVar(value="saramin" in s.sources)

        self.api_key = tk.StringVar(value=config.KAKAO_REST_API_KEY)
        self._row = 0
        self._build(s)

    # ---- 화면 구성 ----
    def _label(self, text: str) -> None:
        ttk.Label(self, text=text).grid(row=self._row, column=0, sticky="nw", pady=4, padx=(0, 8))

    def _add(self, text: str, widget: tk.Widget) -> None:
        """왼쪽에 이름, 오른쪽에 입력 위젯을 한 줄로 놓는다."""
        self._label(text)
        widget.grid(row=self._row, column=1, sticky="w")
        self._row += 1

    def _build(self, s: UiSettings) -> None:
        src = ttk.Frame(self)
        ttk.Checkbutton(src, text="잡코리아", variable=self.src_jobkorea).pack(side="left")
        ttk.Checkbutton(src, text="사람인", variable=self.src_saramin).pack(side="left", padx=8)
        self._add("수집 사이트", src)

        kw = ttk.Frame(self)
        self.kw_list = tk.Listbox(kw, height=5, width=28)
        self.kw_list.grid(row=0, column=0, rowspan=3)
        for k in s.keywords:
            self.kw_list.insert("end", k)
        self.kw_entry = ttk.Entry(kw, width=18)
        self.kw_entry.grid(row=0, column=1, padx=6)
        self.kw_entry.bind("<Return>", lambda e: self.add_kw())
        ttk.Button(kw, text="추가", command=self.add_kw).grid(row=1, column=1, sticky="w", padx=6)
        ttk.Button(kw, text="선택 삭제", command=self.del_kw).grid(row=2, column=1, sticky="w", padx=6)
        self._add("검색어 (= 분야)\n추가·삭제", kw)

        self._add("지역 (쉼표로 구분, 비우면 전체)", ttk.Entry(self, textvariable=self.regions, width=30))
        self._add("경력", ttk.Combobox(self, textvariable=self.career, values=["전체", "신입", "경력"],
                                       state="readonly", width=8))

        cnt = ttk.Frame(self)
        low, high = config.TARGET_COUNT_MIN, config.TARGET_COUNT_MAX
        ttk.Spinbox(cnt, from_=low, to=high, increment=10, textvariable=self.target_count, width=6).pack(side="left")
        ttk.Label(cnt, text=f"건  (조건에 맞는 공고가 이만큼 모이면 수집을 멈춥니다. {low}~{high})",
                  foreground="#666").pack(side="left", padx=6)
        self._add("수집 건수", cnt)

        keyf = ttk.Frame(self)
        self.key_entry = ttk.Entry(keyf, textvariable=self.api_key, width=40, show="●")
        self.key_entry.pack(side="left")
        ttk.Button(keyf, text="보기", width=5, command=self.toggle_key).pack(side="left", padx=4)
        self.key_state = ttk.Label(keyf, text="", foreground="#666")
        self.key_state.pack(side="left", padx=6)
        self._show_key_state()
        self._add("카카오 API 키\n(통근 계산용)", keyf)

        self._add("통근 거리", ttk.Checkbutton(
            self, variable=self.auto_commute,
            text="수집할 때 근무지까지 직선거리 계산 (끄면 카카오 API를 쓰지 않음, '통근 조회' 버튼은 계속 사용 가능)"))
        self._add("통근 출발지 (주소 또는 역 이름)", ttk.Entry(self, textvariable=self.home, width=40))
        self._add("최대 통근 시간 (분)", ttk.Spinbox(self, from_=0, to=240, increment=10,
                                                 textvariable=self.max_min, width=6))
        self._add("블라인드 평점", ttk.Checkbutton(
            self, variable=self.auto_rating, text="수집할 때 함께 수집 (같은 회사는 한 번만, 시간이 조금 더 걸림)"))

        self.aliases = tk.Text(self, height=4, width=50)
        self.aliases.insert("1.0", aliases_text(s.blind_aliases))
        self._add("블라인드 기업명 별칭\n(잡코리아 이름 = 블라인드 이름)", self.aliases)

        ttk.Button(self, text="설정 저장", command=self.save).grid(row=self._row, column=1, sticky="w", pady=10)
        ttk.Label(self, text="수집 범위: 잡코리아·사람인 공개 채용검색 · 마감 6개월 이내 국내 공고",
                  foreground="#666").grid(row=self._row + 1, column=0, columnspan=2, sticky="w")

    # ---- 카카오 API 키 (api_key.txt) ----
    def _show_key_state(self):
        if config.KAKAO_REST_API_KEY:
            self.key_state.config(text=f"저장됨 (api_key.txt, …{config.KAKAO_REST_API_KEY[-4:]})")
        else:
            self.key_state.config(text="키 없음 — 직선거리·대중교통 계산이 꺼집니다")

    def toggle_key(self):
        self.key_entry.config(show="" if self.key_entry.cget("show") else "●")

    def save_key(self) -> bool:
        """키가 바뀌었을 때만 api_key.txt에 쓰고 바로 적용한다."""
        key = self.api_key.get().strip().strip('"').strip("'")
        if key == config.KAKAO_REST_API_KEY:
            return True
        if key and (len(key) < 20 or " " in key):
            messagebox.showwarning("설정", "카카오 API 키 형식이 맞지 않습니다.\nREST API 키(32자리)를 그대로 붙여 넣으세요.")
            return False
        try:
            config.save_kakao_key(key)
        except OSError as e:
            messagebox.showerror("설정", f"api_key.txt에 키를 저장하지 못했습니다: {e}")
            return False
        self.app.ctrl.home = None  # 새 키로 출발지 좌표를 다시 구한다
        self._show_key_state()
        return True

    # ---- 검색어 목록 ----
    def add_kw(self):
        text = self.kw_entry.get().strip()
        if text and text not in self.kw_list.get(0, "end"):
            self.kw_list.insert("end", text)
        self.kw_entry.delete(0, "end")

    def del_kw(self):
        for i in reversed(self.kw_list.curselection()):
            self.kw_list.delete(i)

    # ---- 저장 ----
    def current(self) -> UiSettings:
        """화면 입력값 → UiSettings. 숫자 칸이 잘못되면 -1로 두어 검사에서 걸리게 한다."""
        try:
            count, max_min = int(self.target_count.get()), int(self.max_min.get())
        except (tk.TclError, ValueError):
            count, max_min = -1, -1
        sources = [s for s, v in (("jobkorea", self.src_jobkorea), ("saramin", self.src_saramin)) if v.get()]
        return UiSettings(keywords=list(self.kw_list.get(0, "end")),
                          sources=sources,
                          regions=[r.strip() for r in self.regions.get().split(",") if r.strip()],
                          career=self.career.get(), target_count=count, auto_rating=self.auto_rating.get(),
                          auto_commute=self.auto_commute.get(),
                          blind_aliases=parse_aliases(self.aliases.get("1.0", "end")),
                          home_address=self.home.get().strip(), max_commute_min=max_min)

    def save(self, notify: bool = True) -> bool:
        """카카오 API 키와 설정을 저장한다. '설정 저장' 버튼이면 완료 팝업을 띄우고, 수집 시작 때는 조용히 저장한다."""
        if not self.save_key():
            return False
        errors = self.app.ctrl.save_settings(self.current())
        if errors:
            messagebox.showwarning("설정", "\n".join(errors))
            return False
        self.app.status("설정을 저장했습니다.")
        if notify:
            messagebox.showinfo("설정", "저장되었습니다.")
        self.app.refresh()
        return True
