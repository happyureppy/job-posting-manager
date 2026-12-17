"""Qt 화면 스타일 (QSS: CSS와 거의 같은 문법). 색은 파란색 하나를 강조색으로 쓴다."""

BLUE = "#1E5AA8"
BLUE_DARK = "#174A8C"
BLUE_SOFT = "#E8F0FA"
TEXT = "#1F2328"
MUTED = "#6B7280"
LINE = "#E3E6EA"
BG = "#F6F7F9"
EXPIRED = "#A0A4AB"
DANGER = "#C0392B"

QSS = f"""
* {{
    font-family: "Malgun Gothic", "Noto Sans CJK KR", "Apple SD Gothic Neo", sans-serif;
    font-size: 10pt;
    color: {TEXT};
}}
QMainWindow, QWidget#page {{ background: {BG}; }}

/* 왼쪽 메뉴 */
QListWidget#nav {{
    background: #FFFFFF; border: none; border-right: 1px solid {LINE};
    padding: 12px 8px; outline: 0;
}}
QListWidget#nav::item {{ padding: 10px 12px; border-radius: 8px; margin: 2px 0; color: {MUTED}; }}
QListWidget#nav::item:hover {{ background: {BG}; }}
QListWidget#nav::item:selected {{ background: {BLUE_SOFT}; color: {BLUE}; font-weight: 700; }}
QLabel#brand {{ font-size: 12pt; font-weight: 700; color: {BLUE}; padding: 16px 16px 4px 16px; background: #FFFFFF; }}
QLabel#version {{ color: {MUTED}; font-size: 8.5pt; padding: 0 16px 8px 16px; background: #FFFFFF; }}

/* 카드 */
QFrame#card {{ background: #FFFFFF; border: 1px solid {LINE}; border-radius: 10px; }}
QLabel#pageTitle {{ font-size: 15pt; font-weight: 700; }}
QLabel#muted, QLabel#hint {{ color: {MUTED}; }}
QLabel#count {{ color: {MUTED}; font-weight: 700; }}

/* 버튼 */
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

/* 입력 */
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QListWidget#keywords {{
    background: #FFFFFF; border: 1px solid {LINE}; border-radius: 7px; padding: 5px 8px;
    selection-background-color: {BLUE_SOFT}; selection-color: {TEXT};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {{ border-color: {BLUE}; }}
QLineEdit#search {{ padding-left: 10px; min-width: 220px; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QListWidget#keywords::item {{ padding: 4px 6px; border-radius: 5px; }}
QListWidget#keywords::item:selected {{ background: {BLUE_SOFT}; color: {BLUE}; }}
QCheckBox {{ spacing: 6px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid #B8BCC2; border-radius: 4px; background: #FFFFFF; }}
QCheckBox::indicator:checked {{ background: {BLUE}; border-color: {BLUE}; image: none; }}
QCheckBox::indicator:hover {{ border-color: {BLUE}; }}

/* 공고 표 */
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

/* 진행 표시, 로그, 상태줄 */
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

/* 상세 패널 */
QLabel#detailTitle {{ font-size: 12.5pt; font-weight: 700; }}
QLabel#detailCompany {{ color: {BLUE}; font-weight: 700; }}
QLabel#chip {{ background: {BLUE_SOFT}; color: {BLUE}; border-radius: 9px; padding: 2px 9px; font-weight: 700; }}
QLabel#chipMuted {{ background: #EEF0F2; color: {MUTED}; border-radius: 9px; padding: 2px 9px; }}
QLabel#fieldName {{ color: {MUTED}; }}
"""
