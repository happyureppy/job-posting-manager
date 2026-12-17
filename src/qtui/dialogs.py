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
