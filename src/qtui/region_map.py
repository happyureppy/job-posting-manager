"""대한민국 시·도 지도에서 수집 지역을 고르는 위젯.

- 지도에서 시·도를 누르면 선택/해제, 마우스를 올리면 강조와 전체 이름 툴팁
- 옆의 시·도 버튼과 선택 상태가 함께 움직인다 (작은 시·도는 버튼으로 고르기 쉽다)
- 아무것도 고르지 않으면 전국

지도: 통계청 SGIS 센서스용 행정구역경계(2018), 공공누리 제1유형 (tools/build_korea_map.py로 단순화)
"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from qtui import theme

MAP_FILE = Path(__file__).with_name("korea_map.json")
ORDER = ["서울", "경기", "인천", "강원", "대전", "세종", "충북", "충남", "광주", "전북", "전남",
         "대구", "울산", "부산", "경북", "경남", "제주"]
METRO = {"서울", "인천", "대전", "세종", "광주", "대구", "울산", "부산"}
# 글자만 옮겨 그리는 곳 (클릭 판정은 지역 모양 그대로). 지도 좌표
TEXT_POS = {"인천": (258, 204), "서울": (334, 176)}
# 예전 설정(직접 입력)에 쓰였을 수 있는 긴 이름 → 짧은 이름
ALIASES = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주",
           "대전광역시": "대전", "울산광역시": "울산", "세종특별자치시": "세종", "세종시": "세종", "경기도": "경기",
           "강원도": "강원", "강원특별자치도": "강원", "충청북도": "충북", "충청남도": "충남", "전라북도": "전북",
           "전북특별자치도": "전북", "전라남도": "전남", "경상북도": "경북", "경상남도": "경남",
           "제주도": "제주", "제주특별자치도": "제주"}


def normalize(regions: list[str]) -> list[str]:
    """설정에 저장된 지역 → 지도의 시·도 이름 (모르는 이름은 뺀다), 지도 순서대로."""
    names = {ALIASES.get(r.strip(), r.strip()) for r in regions}
    return [n for n in ORDER if n in names]


class KoreaMap(QWidget):
    changed = Signal(list)

    def __init__(self):
        super().__init__()
        data = json.loads(MAP_FILE.read_text(encoding="utf-8"))
        self.size_ = QRectF(0, 0, data["width"], data["height"])
        self.source = data.get("source", "")
        self.paths: dict[str, QPainterPath] = {}
        self.full: dict[str, str] = {}
        self.label: dict[str, QPointF] = {}   # 글자 위치
        self.hit: dict[str, QPointF] = {}     # 지역 안쪽이 확실한 점
        for r in data["regions"]:
            path = QPainterPath()
            path.setFillRule(Qt.FillRule.OddEvenFill)
            for poly in r["polygons"]:
                for ring in poly:
                    path.addPolygon(QPolygonF([QPointF(x, y) for x, y in ring]))
                    path.closeSubpath()
            self.paths[r["name"]] = path
            self.full[r["name"]] = r["full"]
            x, y = TEXT_POS.get(r["name"], r["label"])
            self.label[r["name"]] = QPointF(x, y)
            self.hit[r["name"]] = QPointF(*r["label"])
        self.selected: set[str] = set()
        self.hover = ""
        self.setMouseTracking(True)
        self.setMinimumSize(300, 330)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self):  # noqa: N802
        from PySide6.QtCore import QSize
        return QSize(380, 380)

    # ---- 좌표 변환 (지도 좌표 ↔ 위젯 좌표) ----
    def transform(self) -> QTransform:
        m = 10
        w, h = self.width() - 2 * m, self.height() - 2 * m
        s = min(w / self.size_.width(), h / self.size_.height())
        dx = m + (w - self.size_.width() * s) / 2
        dy = m + (h - self.size_.height() * s) / 2
        return QTransform(s, 0, 0, s, dx, dy)

    def region_at(self, pos: QPointF) -> str:
        inv, ok = self.transform().inverted()
        p = inv.map(QPointF(pos))
        for name, path in self.paths.items():
            if path.contains(p):
                return name
        return ""

    def widget_point(self, name: str) -> QPointF:
        """테스트·안내용: 그 시·도 안쪽의 한 점 (위젯 좌표)."""
        return self.transform().map(self.hit[name])

    # ---- 선택 ----
    def set_selected(self, names: list[str]) -> None:
        self.selected = set(names)
        self.update()

    def toggle(self, name: str) -> None:
        if name in self.selected:
            self.selected.discard(name)
        else:
            self.selected.add(name)
        self.update()
        self.changed.emit(self.selected_list())

    def selected_list(self) -> list[str]:
        return [n for n in ORDER if n in self.selected]

    # ---- 마우스 ----
    def mouseMoveEvent(self, event):  # noqa: N802
        name = self.region_at(event.position())
        if name != self.hover:
            self.hover = name
            self.setToolTip(self.full.get(name, ""))
            self.update()

    def leaveEvent(self, event):  # noqa: N802
        self.hover = ""
        self.update()

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            name = self.region_at(event.position())
            if name:
                self.toggle(name)

    # ---- 그리기 ----
    def paintEvent(self, event):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = self.transform()
        border = QPen(QColor("#FFFFFF"), 1.2)
        border.setCosmetic(True)
        for name, path in self.paths.items():
            if name in self.selected:
                fill = QColor(theme.BLUE_DARK if name == self.hover else theme.BLUE)
            elif name == self.hover:
                fill = QColor("#C9DAF0")
            else:
                fill = QColor("#E4EAF2")
            p.setPen(border)
            p.setBrush(fill)
            p.drawPath(t.map(path))
        for name, pt in self.label.items():
            f = QFont(self.font())
            f.setPointSizeF(7.6 if name in METRO else 8.6)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor("#FFFFFF") if name in self.selected else QColor(theme.TEXT))
            c = t.map(pt)
            p.drawText(QRectF(c.x() - 30, c.y() - 9, 60, 18), Qt.AlignmentFlag.AlignCenter, name)
        p.end()


class RegionPicker(QWidget):
    """지도 + 시·도 버튼 + 선택 요약."""
    changed = Signal(list)

    def __init__(self, regions: list[str]):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(18)
        self.map = KoreaMap()
        h.addWidget(self.map, 3)
        side = QVBoxLayout()
        side.setSpacing(8)
        self.summary = QLabel()
        self.summary.setObjectName("regionSummary")
        self.summary.setWordWrap(True)
        side.addWidget(self.summary)
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        self.buttons: dict[str, QPushButton] = {}
        for i, name in enumerate(ORDER):
            b = QPushButton(name)
            b.setObjectName("regionChip")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(self.map.full.get(name, name))
            b.clicked.connect(lambda _=False, n=name: self.map.toggle(n))
            grid.addWidget(b, i // 4, i % 4)
            self.buttons[name] = b
        side.addLayout(grid)
        clear = QPushButton("전국 (선택 모두 해제)")
        clear.setCursor(Qt.CursorShape.PointingHandCursor)
        clear.clicked.connect(lambda: self.set_regions([], emit=True))
        side.addWidget(clear, 0, Qt.AlignmentFlag.AlignLeft)
        hint = QLabel("지도나 버튼을 눌러 시·도를 고르세요. 여러 곳을 고를 수 있고, 고르지 않으면 전국에서 찾습니다.\n"
                      f"지도: {self.map.source}")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        side.addWidget(hint)
        side.addStretch(1)
        h.addLayout(side, 2)
        self.map.changed.connect(self._sync)
        self.set_regions(normalize(regions))

    def set_regions(self, names: list[str], emit: bool = False) -> None:
        self.map.set_selected(names)
        self._sync(self.map.selected_list(), emit=emit)

    def regions(self) -> list[str]:
        return self.map.selected_list()

    def _sync(self, names: list[str], emit: bool = True) -> None:
        for n, b in self.buttons.items():
            b.setChecked(n in names)
        self.summary.setText("선택: " + (", ".join(names) if names else "전국"))
        if emit:
            self.changed.emit(names)
