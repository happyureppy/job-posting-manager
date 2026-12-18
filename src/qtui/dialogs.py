"""알림·질문 창. 화면 점검(tests/ui_qt.py)에서 가짜로 바꿔 끼울 수 있게 한곳에 모았다."""
from __future__ import annotations

from PySide6.QtWidgets import QFileDialog, QMessageBox, QWidget


def info(parent: QWidget | None, title: str, text: str) -> None:
    QMessageBox.information(parent, title, text)


def warn(parent: QWidget | None, title: str, text: str) -> None:
    QMessageBox.warning(parent, title, text)


def error(parent: QWidget | None, title: str, text: str) -> None:
    QMessageBox.critical(parent, title, text)


def ask(parent: QWidget | None, title: str, text: str) -> bool:
    return QMessageBox.question(parent, title, text) == QMessageBox.StandardButton.Yes


def save_path(parent: QWidget | None, title: str, default_name: str, filter_text: str) -> str:
    path, _ = QFileDialog.getSaveFileName(parent, title, default_name, filter_text)
    return path


def ask_save(parent: QWidget | None, title: str, text: str) -> str:
    """저장 / 저장 안 함 / 취소 → 'save' | 'discard' | 'cancel'."""
    box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=parent)
    save = box.addButton("저장", QMessageBox.ButtonRole.AcceptRole)
    discard = box.addButton("저장 안 함", QMessageBox.ButtonRole.DestructiveRole)
    box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(save)
    box.exec()
    clicked = box.clickedButton()
    return "save" if clicked is save else "discard" if clicked is discard else "cancel"


def run(dlg) -> bool:
    """대화상자를 띄우고 '확인'으로 닫았는지 돌려준다."""
    from PySide6.QtWidgets import QDialog
    return dlg.exec() == QDialog.DialogCode.Accepted
