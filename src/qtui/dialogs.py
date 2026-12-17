"""안내 창 모음. 화면 코드는 QMessageBox·QFileDialog를 직접 부르지 않고 이 함수들을 부른다.
(테스트에서는 이 함수들을 바꿔 끼워 창 없이 흐름을 확인한다)"""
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
    """팝업을 띄우고 '확인'류로 닫혔는지."""
    from PySide6.QtWidgets import QDialog
    return dlg.exec() == QDialog.DialogCode.Accepted
