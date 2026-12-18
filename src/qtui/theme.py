"""파란색 한 가지와 흰 바탕의 화면 스타일. Windows 다크 모드에서도 밝은 화면을 유지한다."""
BLUE = "#1E5AA8"
BLUE_DARK = "#174A8C"
BLUE_SOFT = "#E8F0FA"
TEXT = "#1F2328"
MUTED = "#6B7280"
LINE = "#E3E6EA"
BG = "#F6F7F9"
EXPIRED = "#A0A4AB"
APPLIED = "#1E8E3E"
DANGER = "#C0392B"

QSS = f"""
* {{
    font-family: "Malgun Gothic", "Noto Sans CJK KR", "Apple SD Gothic Neo", sans-serif;
    font-size: 10pt;
    color: {TEXT};
}}
QMainWindow, QWidget#page {{ background: {BG}; }}

QListWidget#nav {{
    background: #FFFFFF; border: none; border-right: 1px solid {LINE};
    padding: 12px 8px; outline: 0;
}}
QListWidget#nav::item {{ padding: 10px 12px; border-radius: 8px; margin: 2px 0; color: {MUTED}; }}
QListWidget#nav::item:hover {{ background: {BG}; }}
QListWidget#nav::item:selected {{ background: {BLUE_SOFT}; color: {BLUE}; font-weight: 700; }}
QLabel#brand {{ font-size: 12pt; font-weight: 700; color: {BLUE}; padding: 16px 16px 4px 16px; background: #FFFFFF; }}
QLabel#version {{ color: {MUTED}; font-size: 8.5pt; padding: 0 16px 8px 16px; background: #FFFFFF; }}

QFrame#card {{ background: #FFFFFF; border: 1px solid {LINE}; border-radius: 10px; }}
QLabel#pageTitle {{ font-size: 15pt; font-weight: 700; }}
QLabel#muted, QLabel#hint {{ color: {MUTED}; }}
QLabel#count {{ color: {MUTED}; font-weight: 700; }}

QPushButton {{
    background: #FFFFFF; border: 1px solid {LINE}; border-radius: 7px;
    padding: 6px 14px; min-height: 18px;
}}
QPushButton:hover {{ border-color: {BLUE}; color: {BLUE}; }}
QPushButton:disabled {{ color: #B8BCC2; border-color: {LINE}; background: #FAFAFB; }}
QPushButton#primary {{ background: {BLUE}; border-color: {BLUE}; color: #FFFFFF; font-weight: 700; }}
QPushButton#primary:hover {{ background: {BLUE_DARK}; color: #FFFFFF; }}
QPushButton#primary:disabled {{ background: #9DB5D6; border-color: #9DB5D6; color: #FFFFFF; }}
QPushButton#danger:hover {{ border-color: {DANGER}; color: {DANGER}; }}
QPushButton#link {{ border: none; background: transparent; color: {BLUE}; padding: 2px 4px; text-align: left; }}
QPushButton#link:hover {{ text-decoration: underline; }}

QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QListWidget#keywords {{
    background: #FFFFFF; border: 1px solid {LINE}; border-radius: 7px; padding: 5px 8px;
    selection-background-color: {BLUE_SOFT}; selection-color: {TEXT};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {{ border-color: {BLUE}; }}
QLineEdit#search {{ padding-left: 10px; min-width: 220px; }}
QListWidget#keywords::item {{ padding: 4px 6px; border-radius: 5px; }}
QListWidget#keywords::item:selected {{ background: {BLUE_SOFT}; color: {BLUE}; }}
QCheckBox {{ spacing: 6px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid #B8BCC2; border-radius: 4px; background: #FFFFFF; }}
QCheckBox::indicator:checked {{ background: {BLUE}; border-color: {BLUE}; }}
QCheckBox::indicator:hover {{ border-color: {BLUE}; }}

QTableView {{
    background: #FFFFFF; border: 1px solid {LINE}; border-radius: 10px;
    gridline-color: transparent; selection-background-color: {BLUE_SOFT}; selection-color: {TEXT};
    alternate-background-color: #FAFBFC;
}}
QTableView::item {{ padding: 4px 6px; border-bottom: 1px solid #F0F2F4; }}
QHeaderView::section {{
    background: #FFFFFF; color: {MUTED}; font-weight: 700; border: none;
    border-bottom: 1px solid {LINE}; padding: 7px 6px;
}}

QProgressBar {{ border: none; background: {BLUE_SOFT}; border-radius: 3px; max-height: 6px; }}
QProgressBar::chunk {{ background: {BLUE}; border-radius: 3px; }}
QPlainTextEdit#log {{ font-family: "Consolas", "D2Coding", monospace; font-size: 9pt; color: #3A3F45; background: #FFFFFF; }}
QStatusBar {{ background: #FFFFFF; border-top: 1px solid {LINE}; color: {MUTED}; }}
QSplitter::handle {{ background: transparent; }}
QGroupBox {{
    background: #FFFFFF; border: 1px solid {LINE}; border-radius: 10px;
    margin-top: 14px; padding: 18px 16px 14px 16px; font-weight: 700;
}}
QGroupBox::title {{ subcontrol-origin: margin; left: 14px; padding: 0 4px; color: {BLUE}; }}
QGroupBox QLabel, QGroupBox QCheckBox {{ font-weight: 400; }}
QScrollArea {{ border: none; background: transparent; }}

QComboBox QAbstractItemView {{
    background: #FFFFFF; color: {TEXT}; border: 1px solid {LINE}; outline: 0; padding: 4px;
}}
QComboBox QAbstractItemView::item {{ min-height: 26px; padding: 0 8px; color: {TEXT}; }}
QComboBox QAbstractItemView::item:selected, QComboBox QAbstractItemView::item:hover {{
    background: {BLUE_SOFT}; color: {BLUE};
}}
QMenu {{ background: #FFFFFF; color: {TEXT}; border: 1px solid {LINE}; padding: 4px; }}
QMenu::item {{ padding: 5px 18px; }}
QMenu::item:selected {{ background: {BLUE_SOFT}; color: {BLUE}; }}
QToolTip {{ background: #FFFFFF; color: {TEXT}; border: 1px solid {LINE}; padding: 4px 6px; }}

QDialog {{ background: {BG}; }}
QTabWidget::pane {{ border: 1px solid {LINE}; border-radius: 10px; background: #FFFFFF; top: -1px; }}
QTabBar::tab {{
    background: transparent; color: {MUTED}; padding: 8px 18px; margin-right: 4px;
    border: 1px solid transparent; border-top-left-radius: 8px; border-top-right-radius: 8px;
}}
QTabBar::tab:selected {{ background: #FFFFFF; color: {BLUE}; font-weight: 700; border-color: {LINE}; border-bottom-color: #FFFFFF; }}
QTabBar::tab:hover {{ color: {BLUE}; }}

QTabWidget QScrollArea, QTabWidget QScrollArea > QWidget > QWidget {{ background: #FFFFFF; }}
QPushButton#regionChip {{ min-width: 46px; padding: 5px 4px; }}
QPushButton#regionChip:checked {{ background: {BLUE}; border-color: {BLUE}; color: #FFFFFF; font-weight: 700; }}
QPushButton#regionChip[partial="true"] {{ background: {BLUE_SOFT}; border-color: {BLUE}; color: {BLUE}; font-weight: 700; }}
QWidget#mapCard {{ background: #FFFFFF; border: 1px solid {LINE}; border-radius: 10px; }}
QScrollArea#chipScroll, QScrollArea#chipScroll > QWidget > QWidget {{ background: #FFFFFF; border: none; }}
QLabel#regionSummary {{ font-weight: 700; color: {BLUE}; font-size: 10.5pt; }}

QLabel#stepNum {{ background: {BLUE}; color: #FFFFFF; border-radius: 14px; font-weight: 700; }}
QLabel#stepHead {{ font-weight: 700; font-size: 10.5pt; }}
QWidget#guideBody {{ background: #FFFFFF; }}
QWidget#sidebar {{ background: #FFFFFF; border-right: 1px solid {LINE}; }}
QPushButton#guideButton {{
    background: {BLUE}; color: #FFFFFF; border: 2px solid {BLUE};
    min-height: 30px; border-radius: 5px; font-size: 12pt; font-weight: 700; padding: 8px 12px;
}}
QPushButton#guideButton:hover {{ background: {BLUE_DARK}; border-color: {BLUE_DARK}; }}
QPushButton#guideButton:pressed {{ background: #103865; border-color: #103865; }}
QPushButton#guideButton:focus {{ border-color: #78B8FF; }}

QLabel#detailTitle {{ font-size: 12.5pt; font-weight: 700; }}
QLabel#detailCompany {{ color: {BLUE}; font-weight: 700; }}
QLabel#chip {{ background: {BLUE_SOFT}; color: {BLUE}; border-radius: 9px; padding: 2px 9px; font-weight: 700; }}
QLabel#chipMuted {{ background: #EEF0F2; color: {MUTED}; border-radius: 9px; padding: 2px 9px; }}
QLabel#fieldName {{ color: {MUTED}; }}
"""

def _draw(out: str, kind: str, color: str, size: int = 24) -> None:
    """체크·화살표 그림을 PNG로 그린다 (이미지 플러그인 없이 exe에서도 보이게)."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), size * 0.16)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    pts = {"down": [(0.18, 0.36), (0.5, 0.68), (0.82, 0.36)],
           "up": [(0.18, 0.64), (0.5, 0.32), (0.82, 0.64)],
           "check": [(0.2, 0.52), (0.42, 0.74), (0.82, 0.3)]}[kind]
    line = QPainterPath(QPointF(pts[0][0] * size, pts[0][1] * size))
    for x, y in pts[1:]:
        line.lineTo(QPointF(x * size, y * size))
    p.drawPath(line)
    p.end()
    if not img.save(out):
        raise OSError(f"아이콘 저장 실패: {out}")


def _icon_dir():
    import tempfile
    from pathlib import Path
    d = Path(tempfile.gettempdir()) / "job-manager-ui"
    d.mkdir(parents=True, exist_ok=True)
    _draw(str(d / "down.png"), "down", MUTED)
    _draw(str(d / "up.png"), "up", MUTED)
    _draw(str(d / "check.png"), "check", "#FFFFFF")
    return d.as_posix()


def stylesheet() -> str:
    """QSS와 체크·화살표 그림 규칙. 그림을 못 만들면 기본 QSS만."""
    try:
        d = _icon_dir()
    except Exception:
        return QSS
    return QSS + f"""
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url("{d}/down.png"); width: 10px; height: 10px; }}
QSpinBox {{ padding-right: 22px; }}
QSpinBox::up-button, QSpinBox::down-button {{
    subcontrol-origin: border; width: 20px; border: none; background: transparent;
}}
QSpinBox::up-button {{ subcontrol-position: top right; }}
QSpinBox::down-button {{ subcontrol-position: bottom right; }}
QSpinBox::up-arrow {{ image: url("{d}/up.png"); width: 9px; height: 9px; }}
QSpinBox::down-arrow {{ image: url("{d}/down.png"); width: 9px; height: 9px; }}
QCheckBox::indicator:checked {{ image: url("{d}/check.png"); }}
QTableView::indicator {{ width: 16px; height: 16px; border: 1px solid #B8BCC2; border-radius: 4px; background: #FFFFFF; }}
QTableView::indicator:checked {{ background: {BLUE}; border-color: {BLUE}; image: url("{d}/check.png"); }}
QTableView::indicator:hover {{ border-color: {BLUE}; }}
"""


def light_palette():
    """다크 모드 설정과 상관없이 쓰는 밝은 색 팔레트."""
    from PySide6.QtGui import QColor, QPalette
    pal = QPalette()
    roles = {
        QPalette.ColorRole.Window: BG, QPalette.ColorRole.WindowText: TEXT,
        QPalette.ColorRole.Base: "#FFFFFF", QPalette.ColorRole.AlternateBase: "#FAFBFC",
        QPalette.ColorRole.Text: TEXT, QPalette.ColorRole.Button: "#FFFFFF", QPalette.ColorRole.ButtonText: TEXT,
        QPalette.ColorRole.ToolTipBase: "#FFFFFF", QPalette.ColorRole.ToolTipText: TEXT,
        QPalette.ColorRole.Highlight: BLUE_SOFT, QPalette.ColorRole.HighlightedText: TEXT,
        QPalette.ColorRole.PlaceholderText: "#9AA0A6", QPalette.ColorRole.Link: BLUE,
        QPalette.ColorRole.Light: "#FFFFFF", QPalette.ColorRole.Midlight: "#F0F2F4",
        QPalette.ColorRole.Mid: "#C8CCD2", QPalette.ColorRole.Dark: "#A0A4AB", QPalette.ColorRole.Shadow: "#6B7280",
    }
    for role, color in roles.items():
        pal.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor("#B8BCC2"))
    return pal
