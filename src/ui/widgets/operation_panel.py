# -*- coding: utf-8 -*-
"""Единая панель хода операций: прогресс по файлам, ошибки и «Повторить»."""

import os

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QHeaderView,
)


class OperationPanel(QFrame):
    """Показывает общий прогресс, строки файлов и кнопку повтора без диалога."""

    retryRequested = pyqtSignal(object)
    hideRequested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("operation_panel")
        self._rows = {}
        self._retry_handler = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(6)

        top = QHBoxLayout()
        self.title_label = QLabel("Операция")
        self.title_label.setObjectName("section_title")
        top.addWidget(self.title_label)
        top.addStretch()
        self.summary_label = QLabel("")
        self.summary_label.setObjectName("subtitle")
        top.addWidget(self.summary_label)
        self.retry_btn = QPushButton("Повторить")
        self.retry_btn.setObjectName("secondary")
        self.retry_btn.setToolTip("Повторить только неудачные файлы")
        self.retry_btn.clicked.connect(self._on_retry)
        self.retry_btn.setVisible(False)
        top.addWidget(self.retry_btn)
        self.hide_btn = QPushButton("Скрыть")
        self.hide_btn.setObjectName("secondary")
        self.hide_btn.clicked.connect(self._on_hide)
        top.addWidget(self.hide_btn)
        layout.addLayout(top)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedHeight(14)
        layout.addWidget(self.progress)

        self.files_table = QTableWidget(0, 3)
        self.files_table.setHorizontalHeaderLabels(["Файл", "Ход", "Ошибка"])
        self.files_table.setSelectionMode(QTableWidget.NoSelection)
        self.files_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.files_table.verticalHeader().setVisible(False)
        self.files_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.files_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.files_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.files_table.setColumnWidth(1, 90)
        self.files_table.setMaximumHeight(130)
        layout.addWidget(self.files_table)
        self.setVisible(False)

    def begin(self, title: str, files):
        """Открывает панель и создаёт строки файлов."""
        self.title_label.setText(str(title or "Операция"))
        self.summary_label.setText("")
        self.progress.setValue(0)
        self._rows = {}
        self._retry_handler = None
        self.retry_btn.setVisible(False)
        paths = [str(p) for p in (files or [])]
        self.files_table.setRowCount(len(paths))
        for row, path in enumerate(paths):
            name = os.path.basename(path)
            self._rows[name] = row
            self.files_table.setItem(row, 0, QTableWidgetItem(name))
            self.files_table.setItem(row, 1, QTableWidgetItem("0%"))
            self.files_table.setItem(row, 2, QTableWidgetItem(""))
        self.setVisible(True)

    def _row_for_text(self, text: str):
        text = str(text or '')
        for name, row in self._rows.items():
            if name in text:
                return row
        return None

    def update_progress(self, percent: int, text: str):
        """Обновляет общий прогресс и строку текущего файла."""
        if not self.isVisible():
            return
        self.progress.setValue(max(0, min(100, int(percent or 0))))
        row = self._row_for_text(text)
        if row is not None:
            self.files_table.setItem(
                row, 1, QTableWidgetItem(f"{int(percent or 0)}%")
            )

    def mark_file(self, name: str, ok: bool, error: str = ''):
        row = self._rows.get(os.path.basename(str(name or '')))
        if row is None:
            target = os.path.splitext(os.path.basename(str(name or '')))[0].lower()
            for current, index in self._rows.items():
                if os.path.splitext(current)[0].lower() == target:
                    row = index
                    break
        if row is None:
            return
        self.files_table.setItem(row, 1, QTableWidgetItem("Готово" if ok else "Ошибка"))
        self.files_table.setItem(row, 2, QTableWidgetItem("" if ok else str(error or '')))

    def finish(self, summary: str, failed=None, cancelled: bool = False,
               retry_handler=None):
        """Завершает операцию. Ошибки остаются в списке, повтор — кнопкой."""
        failed = [item for item in (failed or []) if isinstance(item, dict)]
        self.summary_label.setText(str(summary or ''))
        if cancelled:
            self.progress.setValue(0)
        elif not failed:
            self.progress.setValue(100)
        self._retry_handler = retry_handler
        self.retry_btn.setVisible(bool(failed) and callable(retry_handler))
        for item in failed:
            self.mark_file(item.get('name', ''), False, item.get('error', ''))
        if not self.files_table.rowCount():
            self.files_table.setVisible(False)
        else:
            self.files_table.setVisible(True)
        self.setVisible(True)

    def show_error(self, title: str, error: str, retry_handler=None):
        self.begin(title, [])
        self.files_table.setVisible(False)
        self.summary_label.setText(str(error or 'Ошибка'))
        self._retry_handler = retry_handler
        self.retry_btn.setVisible(callable(retry_handler))
        self.setVisible(True)

    def _on_retry(self):
        handler = self._retry_handler
        self.retry_btn.setVisible(False)
        if callable(handler):
            handler()

    def _on_hide(self):
        self.setVisible(False)
        self.hideRequested.emit()

    def failed_paths(self):
        """Пути неудачных файлов из таблицы (для повтора)."""
        paths = []
        for row in range(self.files_table.rowCount()):
            status = self.files_table.item(row, 1)
            name = self.files_table.item(row, 0)
            if status is not None and status.text() == "Ошибка" and name is not None:
                paths.append(name.text())
        return paths
