"""수집 지역 고르기: 설정에는 요약 한 줄과 버튼만 두고, 누르면 지도 팝업이 열린다.

팝업 탭
- 전국: 17개 시·도
- 서울 (구): 25개 구
- 경기 (시·군): 31개 시·군 (수원시처럼 구가 있는 시는 시 하나로)

저장 형식 (설정의 regions 목록): "부산"(시·도 전체), "서울 강남구", "경기 성남시"(시·군·구)
- 시·도 전체를 고르면 그 안의 구·시 선택은 지운다. 구·시를 고르면 그 시·도 '전체' 선택은 풀린다.
- 아무것도 고르지 않으면 전국.

지도: 통계청 SGIS 센서스용 행정구역경계(2018), 공공누리 제1유형 (tools/build_korea_map.py로 단순화)
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QSizePolicy, QTabWidget, QVBoxLayout, QWidget)

from qtui import theme

MAP_FILE = Path(__file__).with_name("korea_map.json")
ORDER = ["서울", "경기", "인천", "강원", "대전", "세종", "충북", "충남", "광주", "전북", "전남",
         "대구", "울산", "부산", "경북", "경남", "제주"]
DETAIL = ("서울", "경기")
METRO = {"서울", "인천", "대전", "세종", "광주", "대구", "울산", "부산"}
TEXT_POS = {"인천": (258, 204), "서울": (334, 176)}   # 전국 지도에서 글자만 옮겨 그리는 곳
ALIASES = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주",
           "대전광역시": "대전", "울산광역시": "울산", "세종특별자치시": "세종", "세종시": "세종", "경기도": "경기",
           "강원도": "강원", "강원특별자치도": "강원", "충청북도": "충북", "충청남도": "충남", "전라북도": "전북",
           "전북특별자치도": "전북", "전라남도": "전남", "경상북도": "경북", "경상남도": "경남",
           "제주도": "제주", "제주특별자치도": "제주"}


@lru_cache(maxsize=1)
def map_data() -> dict:
    return json.loads(MAP_FILE.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def units() -> dict:
    """{'서울': ['강남구', ...], '경기': ['가평군', ...]} 가나다순."""
    return {p: sorted(r["name"] for r in map_data()["detail"][p]["regions"]) for p in DETAIL}


def short_unit(name: str) -> str:
    """지도 글자용: '성남시' → '성남', '중구'는 그대로."""
    return name[:-1] if len(name) > 2 and name[-1] in "시군구" else name


def normalize(regions: list[str]) -> list[str]:
    """저장된 지역 → 지도에서 쓰는 이름으로 정리하고 순서를 맞춘다. 모르는 이름은 뺀다."""
    out = set()
    for raw in regions:
        parts = raw.strip().split()
        if not parts:
            continue
        prov = ALIASES.get(parts[0], parts[0])
        if prov not in ORDER:
            continue
        if len(parts) >= 2 and prov in DETAIL and parts[1] in units()[prov]:
            out.add(f"{prov} {parts[1]}")
        elif len(parts) == 1:
            out.add(prov)
    for p in DETAIL:   # 전체와 일부가 같이 있으면 전체만
        if p in out:
            out = {s for s in out if not s.startswith(p + " ")}
    return ordered(out)


def ordered(sel) -> list[str]:
    """시·도 순서, 그 안에서 구·시 가나다순."""
    result = []
    for p in ORDER:
        if p in sel:
            result.append(p)
        if p in DETAIL:
            result += [f"{p} {u}" for u in units()[p] if f"{p} {u}" in sel]
    return result


def summary_text(regions: list[str]) -> str:
    """'서울 강남구·서초구, 경기 성남시, 부산' / 비면 '전국'."""
    if not regions:
        return "전국"
    parts, subs = [], {}
    for r in ordered(set(regions)):
        p, _, u = r.partition(" ")
        if u:
            if p not in subs:
                subs[p] = []
                parts.append(p)
            subs[p].append(u)
        else:
            parts.append(r)
    return ", ".join(f"{p} {'·'.join(subs[p])}" if p in subs else p for p in parts)


class ClickMap(QWidget):
    """지역 모양을 그리고, 누르면 clicked(이름)을 보낸다. 고른 곳은 파랑, 일부만 고른 곳은 중간 파랑."""
    clicked = Signal(str)

    def __init__(self, regions: list, width: float, height: float, context: list | None = None,
                 text_pos: dict | None = None, label_fn=lambda n: n, full_names: dict | None = None,
                 small: set | None = None):
        super().__init__()
        self.size_ = QRectF(0, 0, width, height)
        self.paths: dict = {}
        self.label: dict = {}
        self.hit: dict = {}
        self.text: dict = {}
        self.full = full_names or {}
        self.small = small or set()
        for r in regions:
            merged = None
            for poly in r["polygons"]:   # 여러 조각(예: 수원시의 4개 구)은 하나로 합친다
                piece = QPainterPath()
                for ring in poly:
                    piece.addPolygon(QPolygonF([QPointF(x, y) for x, y in ring]))
                    piece.closeSubpath()
                merged = piece if merged is None else merged.united(piece)
            merged.setFillRule(Qt.FillRule.OddEvenFill)
            self.paths[r["name"]] = merged
            x, y = (text_pos or {}).get(r["name"], r["label"])
            self.label[r["name"]] = QPointF(x, y)
            self.hit[r["name"]] = QPointF(*r["label"])
            self.text[r["name"]] = label_fn(r["name"])
        self.context = QPainterPath()
        for poly in context or []:
            for ring in poly:
                self.context.addPolygon(QPolygonF([QPointF(x, y) for x, y in ring]))
                self.context.closeSubpath()
        self.selected: set = set()
        self.partial: set = set()
        self.hover = ""
        self.setMouseTracking(True)
        self.setMinimumSize(360, 360)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self):  # noqa: N802
        return QSize(560, 560)

    def transform(self) -> QTransform:
        m = 6
        w, h = self.width() - 2 * m, self.height() - 2 * m
        s = min(w / self.size_.width(), h / self.size_.height())
        return QTransform(s, 0, 0, s, m + (w - self.size_.width() * s) / 2, m + (h - self.size_.height() * s) / 2)

    def region_at(self, pos) -> str:
        inv, _ = self.transform().inverted()
        p = inv.map(QPointF(pos))
        for name, path in self.paths.items():
            if path.contains(p):
                return name
        return ""

    def widget_point(self, name: str) -> QPointF:
        """그 지역 안쪽의 한 점 (위젯 좌표). 테스트용."""
        return self.transform().map(self.hit[name])

    def set_state(self, selected, partial=frozenset()) -> None:
        self.selected, self.partial = set(selected), set(partial)
        self.update()

    def mouseMoveEvent(self, event):  # noqa: N802
        name = self.region_at(event.position())
        if name != self.hover:
            self.hover = name
            self.setToolTip(self.full.get(name, name))
            self.update()

    def leaveEvent(self, event):  # noqa: N802
        self.hover = ""
        self.update()

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            name = self.region_at(event.position())
            if name:
                self.clicked.emit(name)

    def paintEvent(self, event):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = self.transform()
        if not self.context.isEmpty():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#D5D9DE"))
            p.drawPath(t.map(self.context))
        border = QPen(QColor("#FFFFFF"), 1.2)
        border.setCosmetic(True)
        for name, path in self.paths.items():
            if name in self.selected:
                fill = theme.BLUE_DARK if name == self.hover else theme.BLUE
            elif name in self.partial:
                fill = "#6A93CD" if name == self.hover else "#7FA3D6"
            elif name == self.hover:
                fill = "#C9DAF0"
            else:
                fill = "#E4EAF2"
            p.setPen(border)
            p.setBrush(QColor(fill))
            p.drawPath(t.map(path))
        f = QFont(self.font())
        f.setBold(True)
        for name, pt in self.label.items():
            f.setPointSizeF(7.4 if name in self.small else 8.6)
            p.setFont(f)
            on = name in self.selected or name in self.partial
            p.setPen(QColor("#FFFFFF") if on else QColor(theme.TEXT))
            c = t.map(pt)
            p.drawText(QRectF(c.x() - 34, c.y() - 9, 68, 18), Qt.AlignmentFlag.AlignCenter, self.text[name])
        p.end()


class RegionDialog(QDialog):
    """지역 선택 팝업."""

    def __init__(self, regions: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("수집 지역 선택")
        self.resize(1060, 760)
        self.sel: set = set(normalize(regions))
        data = map_data()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        top = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setObjectName("regionSummary")
        self.summary.setWordWrap(True)
        top.addWidget(self.summary, 1)
        clear = QPushButton("전국 (모두 해제)")
        clear.clicked.connect(self.clear)
        top.addWidget(clear, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(top)

        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        self.maps: dict = {}
        self.chips: dict = {}        # 선택 키 → 버튼 (전국 탭의 시·도, 상세 탭의 구·시)
        self.whole_chips: dict = {}  # 상세 탭의 '서울 전체'·'경기 전체' 버튼
        full = {r["name"]: r["full"] for r in data["regions"]}
        nat = ClickMap(data["regions"], data["width"], data["height"], text_pos=TEXT_POS, full_names=full, small=METRO)
        nat.clicked.connect(self.toggle_province)
        self.maps[""] = nat
        self.tabs.addTab(self._page(nat, [(p, p) for p in ORDER], self.toggle_province,
                                    "시·도를 누르면 그 지역 전체를 고릅니다.\n서울·경기는 위 탭에서 구·시 단위로 고를 수 있습니다."),
                         "전국 (시·도)")
        for prov, word in (("서울", "구"), ("경기", "시·군")):
            d = data["detail"][prov]
            m = ClickMap(d["regions"], d["width"], d["height"], context=d.get("context"), label_fn=short_unit,
                         full_names={r["name"]: f"{prov} {r['name']}" for r in d["regions"]},
                         small={u for u in units()[prov] if len(u) >= 4})
            m.clicked.connect(lambda name, p=prov: self.toggle_unit(p, name))
            self.maps[prov] = m
            chips = [(prov, f"{prov} 전체")] + [(f"{prov} {u}", short_unit(u)) for u in units()[prov]]
            hint = (f"{word}를 누르면 그 {word}만 고릅니다. '{prov} 전체'는 {prov} 어디든 찾습니다."
                    + ("\n회색은 서울입니다 (서울 탭에서 고르세요)." if prov == "경기" else ""))
            self.tabs.addTab(self._page(m, chips, self.toggle_key, hint), f"{prov} ({word})")

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText("선택 완료")
        self.ok.setObjectName("primary")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.refresh()

    def _page(self, m: ClickMap, chips: list, on_click, hint: str) -> QWidget:
        """지도(왼쪽) + 설명·버튼 목록(오른쪽). chips: [(선택 키, 버튼 글자)]"""
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(8, 10, 8, 8)
        h.setSpacing(16)
        h.addWidget(m, 3)
        side = QVBoxLayout()
        side.setSpacing(8)
        tip = QLabel(hint)
        tip.setObjectName("hint")
        tip.setWordWrap(True)
        side.addWidget(tip)
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 6, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        for i, (key, text) in enumerate(chips):
            b = QPushButton(text)
            b.setObjectName("regionChip")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(key)
            b.clicked.connect(lambda _=False, k=key: on_click(k))
            grid.addWidget(b, i // 4, i % 4)
            if key in DETAIL and text.endswith("전체"):
                self.whole_chips[key] = b
            else:
                self.chips[key] = b
        grid.setRowStretch(grid.rowCount(), 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(holder)
        side.addWidget(scroll, 1)
        h.addLayout(side, 2)
        return w

    # ---- 선택 규칙 ----
    def toggle_key(self, key: str) -> None:
        prov, _, unit = key.partition(" ")
        if unit:
            self.toggle_unit(prov, unit)
        else:
            self.toggle_province(prov)

    def toggle_province(self, prov: str) -> None:
        if prov in self.sel:
            self.sel.discard(prov)
        else:   # 구·시를 일부만 골라 둔 상태에서 누르면 '전체'로
            self.sel = {s for s in self.sel if not s.startswith(prov + " ")}
            self.sel.add(prov)
        self.refresh()

    def toggle_unit(self, prov: str, unit: str) -> None:
        key = f"{prov} {unit}"
        if prov in self.sel:          # '전체'였으면 이 구·시만 고른 상태로 바꾼다
            self.sel.discard(prov)
            self.sel.add(key)
        elif key in self.sel:
            self.sel.discard(key)
        else:
            self.sel.add(key)
        self.refresh()

    def clear(self) -> None:
        self.sel.clear()
        self.refresh()

    def regions(self) -> list[str]:
        return ordered(self.sel)

    def refresh(self) -> None:
        whole = {p for p in ORDER if p in self.sel}
        partial = {p for p in DETAIL if any(s.startswith(p + " ") for s in self.sel)}
        self.maps[""].set_state(whole, partial)
        for p in DETAIL:
            chosen = set(units()[p]) if p in whole else {s.split(" ", 1)[1] for s in self.sel if s.startswith(p + " ")}
            self.maps[p].set_state(chosen)
        for key, b in self.chips.items():
            prov = key.split(" ", 1)[0]
            b.setChecked(key in self.sel or (" " in key and prov in whole))
        for p, b in self.whole_chips.items():
            b.setChecked(p in whole)
        for p in DETAIL:   # 전국 탭의 서울·경기 버튼: 일부만 골랐으면 개수 표시
            n = sum(1 for s in self.sel if s.startswith(p + " "))
            self.chips[p].setText(f"{p} ({n})" if n else p)
        self.summary.setText("선택: " + summary_text(self.regions()))


class RegionField(QWidget):
    """설정 화면의 한 줄: 선택 요약 + '지도에서 선택' 버튼."""
    changed = Signal(list)

    def __init__(self, regions: list[str], run_dialog=None):
        super().__init__()
        self._regions = normalize(regions)
        # 팝업 실행 방법 (테스트에서는 바꿔 끼운다)
        self.run_dialog = run_dialog or (lambda dlg: dlg.exec() == QDialog.DialogCode.Accepted)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(12)
        self.label = QLabel()
        self.label.setObjectName("regionSummary")
        self.label.setWordWrap(True)
        self.label.setMaximumWidth(520)
        h.addWidget(self.label)
        self.button = QPushButton("지도에서 선택…")
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.clicked.connect(self.edit)
        h.addWidget(self.button)
        h.addStretch(1)
        self._show()

    def _show(self) -> None:
        self.label.setText(summary_text(self._regions))

    def regions(self) -> list[str]:
        return list(self._regions)

    def set_regions(self, regions: list[str]) -> None:
        self._regions = normalize(regions)
        self._show()
        self.changed.emit(self.regions())

    def edit(self) -> None:
        dlg = RegionDialog(self._regions, self.window())
        if self.run_dialog(dlg):
            self.set_regions(dlg.regions())
