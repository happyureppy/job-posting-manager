"""Qt 화면 점검 (창을 띄우지 않고 실제 위젯을 조작하며 확인하고 스크린샷을 남긴다).
실행: python tests/ui_qt.py [스크린샷 폴더]
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
DATA = Path(tempfile.mkdtemp(prefix="jm-ui-"))
os.environ["JOB_MANAGER_DATA"] = str(DATA)
os.environ.pop("KAKAO_REST_API_KEY", None)
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "ui-screens")
OUT.mkdir(parents=True, exist_ok=True)

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from models import Commute, Company, Geo, Job
from pipeline import CollectResult
from qtui import dialogs, window
from qtui.region_map import ORDER, normalize

CALLS: list[tuple] = []
GUIDES: list = []
ANSWERS = {"ask": True, "save_path": "", "ask_save": "discard", "guide": "settings"}


def fake_run(dlg) -> bool:
    GUIDES.append(dlg)
    dlg.show()
    pump(0.3)
    if len(GUIDES) == 1:
        dlg.grab().save(str(OUT / "00_guide.png"))
    action = ANSWERS["guide"]
    if action == "settings":
        dlg.settings_btn.click()
    elif action == "hide":
        dlg.hide_box.setChecked(True)
        dlg.close_btn.click()
    elif action == "unhide":
        dlg.hide_box.setChecked(False)
        dlg.close_btn.click()
    else:
        dlg.close_btn.click()
    return True
dialogs.info = lambda p, t, x: CALLS.append(("info", t, x))
dialogs.warn = lambda p, t, x: CALLS.append(("warn", t, x))
dialogs.error = lambda p, t, x: CALLS.append(("error", t, x))
dialogs.ask = lambda p, t, x: (CALLS.append(("ask", t, x)), ANSWERS["ask"])[1]
dialogs.save_path = lambda p, t, d, f: (CALLS.append(("save_path", t, d)), ANSWERS["save_path"])[1]
dialogs.ask_save = lambda p, t, x: (CALLS.append(("ask_save", t, x)), ANSWERS["ask_save"])[1]
dialogs.run = lambda dlg: fake_run(dlg)

PASSED: list[str] = []


def check(cond, name: str) -> None:
    if not cond:
        raise AssertionError(name)
    PASSED.append(name)
    print("  ok ", name)


def pump(sec: float = 0.05) -> None:
    end = time.monotonic() + sec
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)


def shot(win, name: str) -> None:
    pump(0.2)
    win.grab().save(str(OUT / f"{name}.png"))


def sample_jobs() -> list[Job]:
    today = date.today()
    rows = [
        ("jobkorea", "펌웨어 엔지니어 (신입/경력)", "세나테크놀로지", "경기 성남시", 2, "10:00", 3.6, 120, 6.4, 38, "임베디드"),
        ("saramin", "임베디드 SW 개발자 채용", "에이치엘클레무브", "경기 성남시", 5, "", 3.9, 410, 9.8, 52, "임베디드"),
        ("jobkorea", "자율주행 제어 소프트웨어 개발", "현대오토에버", "서울 강남구", 9, "23:59", 3.7, 1800, 14.2, 61, "임베디드·자율주행"),
        ("saramin", "IoT 디바이스 펌웨어 개발 (C/C++)", "코맥스", "경기 성남시", 1, "18:00", None, None, 7.1, None, "펌웨어"),
        ("jobkorea", "BSP/리눅스 커널 개발자", "텔레칩스", "경기 성남시", 13, "", 3.4, 95, None, None, "임베디드"),
        ("saramin", "로봇 제어 SW 엔지니어", "레인보우로보틱스", "대전 유성구", 20, "", 3.2, 40, 140.0, None, "로봇"),
        ("jobkorea", "MCU 펌웨어 개발 신입 공채", "엘아이지넥스원", "경기 용인시", -2, "", 3.8, 900, 31.0, 95, "펌웨어"),
        ("saramin", "전장 SW 검증 엔지니어", "LG전자", "서울 강서구", None, "", 3.9, 9000, 11.2, 44, "임베디드"),
    ]
    jobs = []
    for i, (src, title, comp, loc, dd, tm, rating, cnt, km, mins, kw) in enumerate(rows):
        j = Job(source=src, job_id=f"{src[:2]}{1000 + i}", url=f"https://example.com/{i}", title=title, company=comp,
                location=loc, career="신입·경력" if i % 2 else "신입", education="학사 이상",
                deadline=(today + timedelta(days=dd)) if dd is not None else None, deadline_time=tm,
                deadline_raw="" if dd is not None else "상시채용", address=f"{loc} 판교로 {100 + i}", field_name=kw,
                keywords=kw.split("·"), collected_at=datetime.now().isoformat())
        if i == 1:
            j.also_on = {"jobkorea": "https://example.com/dup"}
        j.rating = Company(name=comp, rating=rating, review_count=cnt, rating_status="ok") if rating else \
            Company(name=comp, rating_status="no_match")
        if km is not None:
            j.geo = Geo(37.4 + i / 100, 127.1, "address" if i != 5 else "district")
            j.commute = Commute(straight_km=km, drive_min=mins, status="ok" if mins else ("approx" if i == 5 else "pending"))
        jobs.append(j)
    return jobs


def main() -> int:
    first = QApplication.instance() or QApplication(sys.argv)
    dark = QPalette()
    for role in (QPalette.ColorRole.Window, QPalette.ColorRole.Base, QPalette.ColorRole.Button):
        dark.setColor(role, QColor("#202020"))
    first.setPalette(dark)
    app = window.make_app()
    win = window.MainWindow()
    win.resize(1440, 900)
    win.show()
    pump(0.6)

    print("[스타일]")
    check(all(not win.windowIcon().pixmap(size, size).isNull() for size in (16, 32, 48, 256)),
          "메인 창 아이콘을 작은 크기와 큰 크기로 표시할 수 있다")
    check("check.png" in app.styleSheet() and "down.png" in app.styleSheet(), "화살표·체크 그림이 스타일에 들어감")

    check(app.palette().color(QPalette.ColorRole.Base) == QColor("#FFFFFF"), "다크 모드여도 밝은 팔레트")

    print("[처음 실행 사용법]")
    from qtui.guide import GuideDialog
    check(len(GUIDES) == 1 and isinstance(GUIDES[0], GuideDialog), "처음 실행하면 사용법 팝업")
    check(GUIDES[0].hide_box.text() == "다시 표시하지 않음" and GUIDES[0].close_btn.text() == "닫기",
          "팝업 아래에 '다시 표시하지 않음'과 '닫기'")
    check(win.stack.currentWidget() is win.settings, "'설정으로 이동'을 누르면 설정 화면")
    ANSWERS["guide"] = "hide"
    win.show_guide(auto=False)
    check(win.ctrl.storage.get_setting("guide_hidden", False) is True, "'다시 표시하지 않음' 체크 후 닫으면 기억")
    n = len(GUIDES)
    win.show_guide(auto=True)
    check(len(GUIDES) == n, "다음 실행부터는 자동으로 뜨지 않음")
    ANSWERS["guide"] = "unhide"
    check(win.guide_btn.width() >= 150 and win.guide_btn.height() >= 48, "왼쪽 하단 사용법 버튼 크기")
    win.guide_btn.click()
    check(len(GUIDES) == n + 1 and GUIDES[-1].hide_box.isChecked() is False
          and win.ctrl.storage.get_setting("guide_hidden", True) is False, "왼쪽 메뉴 '사용법'으로 다시 보고, 체크를 풀 수 있다")
    ANSWERS["guide"] = "close"
    win.nav.setCurrentRow(0)

    win.start_collect()
    check(not win.busy and win.stack.currentWidget() is win.settings and CALLS[-1][0] == "warn",
          "검색 조건이 없으면 수집하지 않고 설정으로 이동")
    win.nav.setCurrentRow(0)
    print("[수집 결과 표시]")
    win.ctrl.settings.home_address = "테스트역"
    win.ctrl.home = Geo(37.50, 127.00, "place")
    win.ctrl.accept_results(sample_jobs())
    win.refresh()
    page = win.latest
    check(page.model.rowCount() == 8, "최신 공고 8건 표시")
    check(page.model.jobs[-1].is_expired(datetime.now()) or page.model.jobs[-1].deadline is None,
          "마감 지난·상시 공고는 뒤로")
    check(win.nav.item(0).text().endswith("8"), "왼쪽 메뉴에 건수 표시")

    print("[선택·상세·메모]")
    page.table.selectRow(0)
    pump()
    job0 = page.model.jobs[0]
    check(page.detail.job is job0, "행을 고르면 상세 패널에 표시")
    check(page.detail.company.text() == job0.company, "상세에 회사명")
    page.detail.memo.setPlainText("코딩테스트 준비")
    page.detail.save()
    check(job0.saved and job0.memo == "코딩테스트 준비", "메모를 쓰면 저장 공고가 된다")
    check(len(win.ctrl.saved) == 1, "저장 공고 1건")
    check(not hasattr(page.detail, "interested"), "상세 칸에 '관심 있음' 체크는 없다")
    from qtui import theme
    color = lambda r: page.model.data(page.model.index(r, 3), Qt.ItemDataRole.ForegroundRole)
    row0 = [i for i, j in enumerate(page.model.jobs) if j.key == job0.key][0]
    check(color(row0).name().lower() == theme.BLUE.lower(), "저장한 공고는 파란 글씨")
    page.detail.applied.setChecked(True)
    page.detail.save()
    row0 = [i for i, j in enumerate(page.model.jobs) if j.key == job0.key][0]
    check(job0.applied and color(row0).name().lower() == theme.APPLIED.lower(), "지원 완료를 체크하면 초록 글씨")
    shot(win, "01_latest")

    print("[선택 칸과 저장 버튼]")
    job1 = page.model.jobs[1]
    check(page.model.headerData(0, Qt.Orientation.Horizontal) == "선택", "첫 칸 제목은 '선택'")
    page.model.setData(page.model.index(1, 0), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    pump(0.1)
    check(not job1.saved and page.save_btn.text() == "저장 (1)", "체크는 고르기만 하고 저장하지 않는다 (버튼에 건수)")
    page.save_checked()
    pump(0.1)
    check(job1.saved and CALLS[-1][0] == "info" and CALLS[-1][2].startswith("저장되었습니다"),
          "'저장'을 누르면 저장되고 '저장되었습니다' 팝업")
    check(not page.model.checked and page.save_btn.text() == "저장", "저장한 뒤 체크가 풀린다")
    page.model.setData(page.model.index(1, 0), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    page.save_checked()
    check(CALLS[-1][2] == "이미 저장된 공고입니다.", "이미 저장된 공고만 고르면 그렇게 알린다")
    page.table.clearSelection()
    page.save_checked()
    check(CALLS[-1][0] == "info" and "고르세요" in CALLS[-1][2], "아무것도 고르지 않고 누르면 안내")
    check(page.all_btn.text() == "전체 선택", "'전체 선택' 버튼이 있다")
    page.all_btn.click()
    pump(0.1)
    check(len(page.model.checked_jobs()) == page.model.rowCount() == 8 and page.all_btn.text() == "전체 해제",
          "'전체 선택'을 누르면 모두 체크되고 버튼이 '전체 해제'로 바뀐다")
    check(page.save_btn.text() == "저장 (8)" and page.commute_btn.text() == "통근 조회 (8)",
          "버튼마다 선택한 건수")
    page.all_btn.click()
    pump(0.1)
    check(not page.model.checked_jobs() and page.save_btn.text() == "저장" and page.all_btn.text() == "전체 선택",
          "다시 누르면 모두 해제")
    page.model.toggle_all()
    check(len(page.model.checked_jobs()) == 8, "'선택' 칸 제목을 눌러도 모두 체크")
    page.model.toggle_all()

    print("[통근 조회는 체크한 공고만]")
    asked = []
    real_fill = win.ctrl.fill_drive
    win.ctrl.fill_drive = lambda jobs, **kwargs: asked.append([j.key for j in jobs]) or "ok"
    page.table.selectRow(3)
    page.model.setData(page.model.index(1, 0), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    page.model.setData(page.model.index(2, 0), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    page.commute()
    for _ in range(100):
        pump(0.05)
        if not win.busy:
            break
    check(asked and asked[-1] == [page.model.jobs[1].key, page.model.jobs[2].key],
          "통근 조회는 왼쪽에 체크한 공고만 (파랗게 고른 줄 제외)")
    win.ctrl.fill_drive = real_fill
    page.model.clear_checks()
    shot(win, "01b_latest_save")

    saved_page = win.saved
    win.refresh()
    n = len(CALLS)
    ANSWERS["ask"] = False
    idx = [i for i, j in enumerate(saved_page.model.jobs) if j.key == job0.key][0]
    saved_page.model.setData(saved_page.model.index(idx, 0), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    check(saved_page.unsave_btn.text() == "저장 취소 (1)", "저장 공고에서도 체크한 건수가 버튼에 보인다")
    saved_page.unsave()
    check(CALLS[n:] and CALLS[-1][0] == "ask" and job0.saved, "저장 취소 전에 묻고, '아니요'면 유지")
    ANSWERS["ask"] = True
    saved_page.model.clear_checks()

    print("[검색·정렬·필터]")
    page.search.setText("펌웨어")
    pump()
    check(page.model.rowCount() == 3 and "3 / 8" in page.count.text(), "검색어로 걸러진다 (3 / 8건)")
    shot(win, "02_latest_search")
    page.search.clear()
    page.sort.setCurrentText("평점 높은 순")
    pump()
    ratings = [j.rating.rating for j in page.model.jobs if j.rating and j.rating.rating is not None]
    check(ratings == sorted(ratings, reverse=True), "평점 높은 순 정렬")
    page.sort.setCurrentText("통근 짧은 순")
    pump()
    mins = [j.commute.drive_min for j in page.model.jobs if j.commute and j.commute.drive_min is not None]
    check(mins == sorted(mins), "통근 짧은 순 정렬")
    win.ctrl.settings.max_commute_min = 60
    page.within.setChecked(True)
    pump()
    check(all(not (j.commute and j.commute.drive_min and j.commute.drive_min > 60) for j in page.model.jobs),
          "최대 통근 시간 이내만")
    win.ctrl.settings.max_commute_min = 0
    win.refresh()
    check(not page.within.isChecked() and not page.within.isEnabled(), "제한 없음이면 통근 필터 해제")
    win.ctrl.settings.max_commute_min = 60
    win.refresh()
    page.sort.setCurrentText("마감 임박순")
    page.table.clearSelection()
    pump()
    check(page.detail.job is None, "선택을 풀면 상세 패널이 비워진다")

    print("[저장 공고·Excel]")
    win.nav.setCurrentRow(1)
    pump()
    check(win.saved.model.rowCount() == 2, "저장 공고 2건")
    win.saved.table.selectRow(0)
    shot(win, "04_saved")
    xlsx = DATA / "out.xlsx"
    ANSWERS["save_path"] = str(xlsx)
    win.saved.export()
    check(xlsx.exists() and xlsx.stat().st_size > 0, "Excel 내보내기")
    orig = win.ctrl.export
    win.ctrl.export = lambda p: (_ for _ in ()).throw(PermissionError(13, "Permission denied", p))
    win.saved.export()
    check(CALLS[-1][0] == "error" and "Excel" in CALLS[-1][2], "Excel 파일이 열려 있으면 안내")
    win.ctrl.export = orig
    ANSWERS["save_path"] = ""

    print("[설정]")
    win.nav.setCurrentRow(2)
    st = win.settings
    st.kw_entry.setText("임베디드")
    st.add_kw()
    st.kw_entry.setText("임베디드")
    st.add_kw()
    check(st.kw_list.count() == 1, "같은 검색어는 한 번만")
    st.api_key.setText("짧은키")
    check("새 키" in st.key_state.text(), "키 편집 중에는 저장 전 상태로 안내")
    check(not st.save(notify=False) and CALLS[-1][0] == "warn", "키 형식이 틀리면 저장하지 않고 안내")
    st.api_key.setText("")
    check("키 없이도" in st.key_state.text(), "키 입력을 되돌리면 안내 복원")
    check([b.text() for b in st.src_boxes.values()] == ["잡코리아", "사람인", "인크루트", "캐치"], "수집 사이트 4곳")
    for box in st.src_boxes.values():
        box.setChecked(False)
    check(not st.save(notify=False) and CALLS[-1][0] == "warn", "사이트를 하나도 안 고르면 안내")
    for box in st.src_boxes.values():
        box.setChecked(True)
    check(st.target_count.minimum() == 20, "수집 건수는 20건부터")
    check(st.save(notify=False), "올바른 설정은 저장")
    backup = DATA / "backup.db"
    ANSWERS["save_path"] = str(backup)
    st.backup_db()
    check(backup.exists() and backup.stat().st_size > 0, "저장 공고 백업 (jobs.db 복사)")
    ANSWERS["save_path"] = ""

    print("[경력 선택 목록]")
    st.career.showPopup()
    pump(0.3)
    view = st.career.view()
    img = view.grab().toImage()
    bg = QColor(img.pixel(img.width() - 4, img.height() // 2))
    check(bg.lightness() > 200, f"경력 드롭다운 목록이 밝은 배경 (밝기 {bg.lightness()})")
    view.grab().save(str(OUT / "06_career_popup.png"))
    st.career.hidePopup()

    print("[지역 선택 팝업]")
    from qtui.region_map import DetailDialog, RegionDialog, units
    field = st.region_field
    check(field.label.text() == "전국" and field.button.text().startswith("지도"), "설정에는 요약 한 줄과 버튼만")
    dlg = RegionDialog(field.regions(), win)
    dlg.show()
    pump(0.4)
    nat = dlg.map
    check(all(nat.region_at(nat.widget_point(n)) == n for n in ORDER), "전국 지도: 17개 시·도 모두 눌러 고를 수 있다")
    check(len(units()) == 16 and "세종" not in units(), "세종을 뺀 16개 시·도에 시·군·구 지도")

    QTest.mouseClick(nat, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, nat.widget_point("세종").toPoint())
    check(dlg.regions() == ["세종"], "세종은 누르면 바로 선택")

    def seoul(d):
        check(isinstance(d, DetailDialog) and d.prov == "서울", "서울을 누르면 서울 시·군·구 팝업이 열린다")
        d.show()
        pump(0.4)
        check(all(d.map.region_at(d.map.widget_point(u)) == u for u in units()["서울"]), "서울 25개 구 모두 눌러 고를 수 있다")
        for u in ("강남구", "서초구"):
            QTest.mouseClick(d.map, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, d.map.widget_point(u).toPoint())
        check(d.chips["강남구"].isChecked() and not d.whole.isChecked(), "지도에서 강남·서초 선택, 버튼도 켜짐")
        shot(d, "08_detail_seoul")
        return True
    dlg.run_detail = seoul
    QTest.mouseClick(nat, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, nat.widget_point("서울").toPoint())
    check(dlg.regions() == ["서울 강남구", "서울 서초구", "세종"], "'선택 완료'하면 1단계 팝업에 반영")

    def gyeonggi(d):
        d.show()
        pump(0.4)
        check(d.map.context_labels and d.map.context_labels[0][0] == "서울", "경기 지도에 서울은 회색으로")
        d.chips["성남시"].click()
        QTest.mouseClick(d.map, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, d.map.widget_point("수원시").toPoint())
        QTest.mouseMove(d.map, d.map.widget_point("용인시").toPoint())
        shot(d, "09_detail_gyeonggi")
        return True
    dlg.run_detail = gyeonggi
    dlg.chips["경기"].click()
    check(dlg.regions() == ["서울 강남구", "서울 서초구", "경기 성남시", "경기 수원시", "세종"], "경기 버튼 → 성남(버튼)·수원(지도)")
    check(dlg.chips["경기"].text() == "경기 (2)" and dlg.chips["경기"].property("partial") and not dlg.chips["경기"].isChecked(),
          "1단계 버튼에 일부 선택 수 '경기 (2)'")

    def busan_cancel(d):
        d.toggle_unit("해운대구")
        return False
    dlg.run_detail = busan_cancel
    dlg.chips["부산"].click()
    check(not any(r.startswith("부산") for r in dlg.regions()) and not dlg.chips["부산"].isChecked(), "2단계에서 '취소'하면 그대로")
    pump(0.2)
    shot(dlg, "10_region_nation")

    def seoul_whole(d):
        d.whole.click()
        check(d.whole.isChecked() and all(b.isChecked() for b in d.chips.values()), "'서울 전체'를 누르면 모든 구가 켜짐")
        return True
    dlg.run_detail = seoul_whole
    dlg.chips["서울"].click()
    check(dlg.regions()[0] == "서울" and not any(r.startswith("서울 ") for r in dlg.regions()), "서울 전체로 바뀌면 구 선택은 지움")

    def seoul_one(d):
        d.toggle_unit("마포구")
        return True
    dlg.run_detail = seoul_one
    dlg.chips["서울"].click()
    check("서울 마포구" in dlg.regions() and "서울" not in dlg.regions(), "서울 전체에서 구를 누르면 그 구만")
    dlg.close()

    ok_all = True
    for prov in units():
        d = DetailDialog(prov, set(), win)
        d.show()
        pump(0.15)
        miss = [u for u in units()[prov] if d.map.region_at(d.map.widget_point(u)) != u]
        if miss:
            ok_all = False
            print("    눌러지지 않음:", prov, miss)
        if prov in ("부산", "경북", "전남"):
            d.toggle_unit(units()[prov][0])
            shot(d, f"11_detail_{prov}")
        d.close()
    check(ok_all, f"16개 시·도의 시·군·구 {sum(len(v) for v in units().values())}곳 모두 지도에서 고를 수 있다")
    check("미추홀구" in units()["인천"] and "군위군" in units()["대구"] and "군위군" not in units()["경북"],
          "현재 행정구역: 인천 미추홀구, 대구 군위군")

    def via_field(d):
        d.run_detail = lambda dd: (dd.toggle_whole(), True)[-1]
        d.open_province("서울")
        d.run_detail = lambda dd: (dd.toggle_unit("성남시"), True)[-1]
        d.open_province("경기")
        return True
    field.run_dialog = via_field
    field.edit()
    check(field.regions() == ["서울", "경기 성남시"] and field.label.text() == "서울, 경기 성남시", "팝업에서 '선택 완료'하면 요약이 바뀐다")
    field.run_dialog = lambda d: (d.clear(), False)[-1]
    field.edit()
    check(field.regions() == ["서울", "경기 성남시"], "팝업에서 '취소'하면 그대로")
    check(st.save(notify=False) and win.ctrl.settings.regions == ["서울", "경기 성남시"], "고른 지역이 설정에 저장")
    check(normalize(["서울특별시", "판교", "충청북도", "경기도 성남시", "서울 강남구", "부산 해운대구"])
          == ["서울", "경기 성남시", "충북", "부산 해운대구"], "예전 설정의 긴 이름도 정리 (서울 전체가 있으면 구는 생략)")
    shot(win, "07_settings")

    print("[설정 저장 확인]")
    win.nav.setCurrentRow(2)
    pump()
    check(not st.is_dirty(), "저장 직후에는 바뀐 것 없음")
    n = len(CALLS)
    win.nav.setCurrentRow(0)
    check(win.stack.currentWidget() is win.latest and not any(c[0] == "ask_save" for c in CALLS[n:]),
          "바뀐 것이 없으면 묻지 않고 이동")
    win.nav.setCurrentRow(2)
    saved_count = win.ctrl.settings.target_count
    st.kw_entry.setText("저장 전 검색어")
    check(st.is_dirty(), "추가 버튼을 누르지 않은 검색어도 변경으로 감지")
    st.target_count.setValue(saved_count + 10)
    check(st.is_dirty(), "값을 바꾸면 '바뀜'")
    ANSWERS["ask_save"] = "cancel"
    win.nav.setCurrentRow(0)
    pump()
    check(CALLS[-1][0] == "ask_save" and win.stack.currentWidget() is win.settings and win.nav.currentRow() == 2,
          "최신 공고로 가려 하면 저장 여부를 묻고, '취소'면 설정에 머문다")
    ANSWERS["ask_save"] = "discard"
    win.nav.setCurrentRow(0)
    pump()
    check(win.stack.currentWidget() is win.latest and st.target_count.value() == saved_count
          and win.ctrl.settings.target_count == saved_count, "'저장 안 함'이면 이동하고 입력값은 되돌림")
    win.nav.setCurrentRow(2)
    st.target_count.setValue(saved_count + 20)
    ANSWERS["ask_save"] = "save"
    win.nav.setCurrentRow(1)
    pump()
    check(win.stack.currentWidget() is win.saved and win.ctrl.settings.target_count == saved_count + 20
          and not st.is_dirty(), "'저장'이면 저장하고 이동")
    win.nav.setCurrentRow(2)
    st.kw_list.clear()
    ANSWERS["ask_save"] = "save"
    win.nav.setCurrentRow(0)
    pump()
    check(win.stack.currentWidget() is win.settings and CALLS[-1][0] == "warn", "저장하려는 값이 틀리면 안내하고 설정에 머문다")
    ANSWERS["ask_save"] = "cancel"
    win.close()
    pump(0.1)
    check(win.isVisible(), "창을 닫을 때도 묻고, '취소'면 닫지 않는다")
    ANSWERS["ask_save"] = "discard"
    win.nav.setCurrentRow(0)
    pump()
    check(win.stack.currentWidget() is win.latest and st.kw_list.count() == 1, "'저장 안 함'으로 검색어 되돌림")

    print("[수집 흐름 (작업 스레드 + 큐)]")
    win.nav.setCurrentRow(0)
    fresh = sample_jobs()[:3]
    window.collect = lambda s, log, stop: (log("가짜 수집 1페이지"),
                                           CollectResult(fresh, 9, {"jobkorea:임베디드": "ok"}, {"search": 1.0}))[1]
    win.ctrl.settings.auto_commute = False
    writes = win.ctrl.storage.conn.total_changes
    win.start_collect()
    check(not win.ctrl.settings.auto_commute and win.ctrl.storage.conn.total_changes == writes,
          "수집 시작은 설정 화면의 값을 다시 저장하지 않음")
    check(not win.saved.stop_btn.isHidden() and not win.settings.isEnabled(), "작업 중 저장 공고에서도 중지 가능")
    check(win.busy and not win.latest.start_btn.isEnabled(), "수집 중에는 '수집 시작'이 꺼진다")
    for _ in range(100):
        pump(0.05)
        if not win.busy:
            break
    check(not win.busy and win.latest.model.rowCount() == 3, "수집이 끝나면 결과 3건 표시")
    check(win.saved.stop_btn.isHidden() and win.settings.isEnabled(), "완료 후 중지 버튼 숨김 및 설정 복원")
    check("가짜 수집 1페이지" in win.latest.log.toPlainText(), "작업 스레드의 로그가 화면에 표시")

    win._handle("collected", CollectResult([], 0, {"jobkorea:개발": "timeout", "catch:개발": "error"}, {}))
    check(win.latest.model.rowCount() == 3 and "수집 실패" in win.statusBar().currentMessage(),
          "모든 검색 실패 시 이전 목록 유지")
    win._handle("collected", CollectResult([], 0, {}, {}, stopped=True))
    check(win.latest.model.rowCount() == 3 and "중지" in win.statusBar().currentMessage(),
          "첫 결과가 오기 전에 중지하면 이전 목록 유지")
    win._handle("collected", CollectResult([], 0, {"jobkorea:개발": "last"}, {}))
    check(win.latest.model.rowCount() == 0 and "완료" in win.statusBar().currentMessage(),
          "검색이 정상적으로 끝나고 공고가 없으면 빈 목록 표시")
    win._handle("collected", CollectResult(fresh, 3, {"jobkorea:개발": "ok", "catch:개발": "timeout"}, {}))
    check(win.latest.model.rowCount() == 3 and "일부 검색 실패" in win.statusBar().currentMessage(),
          "일부 사이트 오류가 나면 수집된 공고와 오류 건수 함께 표시")

    window.collect = lambda s, log, stop: (_ for _ in ()).throw(ConnectionError("net::ERR_INTERNET_DISCONNECTED"))
    win.start_collect()
    for _ in range(100):
        pump(0.05)
        if not win.busy:
            break
    check(not win.busy and CALLS[-1][0] == "error" and "인터넷" in CALLS[-1][2], "수집 실패 시 원인 안내, 화면은 계속 사용 가능")

    print("[예상 못 한 오류]")
    try:
        raise RuntimeError("버튼 처리 중 오류 흉내")
    except RuntimeError as e:
        win.handle_exception(type(e), e, e.__traceback__)
    check(CALLS[-1][0] == "error" and "logs" in CALLS[-1][2], "오류를 로그에 남기고 안내")
    shot(win, "05_latest_after_collect")

    print("[창 닫기]")
    win.latest.detail.save = lambda: (_ for _ in ()).throw(RuntimeError("저장 실패 흉내"))
    win.close()
    pump(0.1)
    check(not win.isVisible(), "저장에 실패해도 창은 닫힌다")
    app.quit()
    print(f"\n화면 점검 {len(PASSED)}개 통과 · 스크린샷: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
