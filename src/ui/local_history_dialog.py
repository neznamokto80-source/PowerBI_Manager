#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Окно «Локальная история обновлений»: фильтры по датам, имени и статусу,
счётчик записей, экспорт в Excel и CSV, очистка старых записей.
"""

from PyQt5.QtCore import QDate
from PyQt5.QtWidgets import (
    QCheckBox, QDateEdit, QDialog, QFileDialog, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QHeaderView, QAbstractItemView,
)

from src.ui.table_export import install_table_export
from src.ui.widgets.dialogs import install_shortcuts, make_hint, make_title
from src.utils.refresh_history import RefreshHistory

_HEADERS = [
    "Завершено", "Режим", "Имя", "Статус", "Длительность, с", "Причина",
]


class LocalHistoryDialog(QDialog):
    """Просмотр и экспорт локальной истории результатов обновлений."""

    def __init__(self, parent=None, history=None):
        super().__init__(parent)
        self.history = history or RefreshHistory()
        self._rows = []
        self.setWindowTitle("Локальная история обновлений")
        self.resize(900, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(8)

        layout.addWidget(make_title("Локальная история обновлений"))
        layout.addWidget(make_hint(
            "Фильтры по датам, имени и статусу. Ctrl+S — показать записи, Esc — закрыть."
        ))

        filters = QHBoxLayout()
        filters.setSpacing(8)

        self.date_from_cb = QCheckBox("С:")
        self.date_from_edit = QDateEdit(QDate.currentDate().addDays(-30))
        self.date_from_edit.setCalendarPopup(True)
        self.date_from_edit.setDisplayFormat("yyyy-MM-dd")
        filters.addWidget(self.date_from_cb)
        filters.addWidget(self.date_from_edit)

        self.date_to_cb = QCheckBox("По:")
        self.date_to_edit = QDateEdit(QDate.currentDate())
        self.date_to_edit.setCalendarPopup(True)
        self.date_to_edit.setDisplayFormat("yyyy-MM-dd")
        filters.addWidget(self.date_to_cb)
        filters.addWidget(self.date_to_edit)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Имя (часть)")
        filters.addWidget(self.name_edit)

        self.status_edit = QLineEdit()
        self.status_edit.setPlaceholderText("Статус (например, Failed)")
        filters.addWidget(self.status_edit)

        apply_btn = QPushButton("Показать")
        apply_btn.setObjectName("secondary")
        apply_btn.clicked.connect(self.reload)
        filters.addWidget(apply_btn)
        layout.addLayout(filters)

        self.count_label = QLabel("Записей: 0")
        self.count_label.setObjectName("subtitle")
        layout.addWidget(self.count_label)

        self.table = QTableWidget()
        self.table.setColumnCount(len(_HEADERS))
        self.table.setHorizontalHeaderLabels(_HEADERS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        install_table_export(self.table)
        layout.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        xlsx_btn = QPushButton("Экспорт в Excel")
        xlsx_btn.setObjectName("secondary")
        xlsx_btn.clicked.connect(self.export_xlsx)
        buttons.addWidget(xlsx_btn)
        csv_btn = QPushButton("Экспорт в CSV")
        csv_btn.setObjectName("secondary")
        csv_btn.clicked.connect(self.export_csv)
        buttons.addWidget(csv_btn)
        buttons.addStretch()
        old_btn = QPushButton("Удалить старше 30 дней")
        old_btn.setObjectName("secondary")
        old_btn.clicked.connect(self.delete_old)
        buttons.addWidget(old_btn)
        clear_btn = QPushButton("Очистить всё")
        clear_btn.setObjectName("secondary")
        clear_btn.clicked.connect(self.clear_all)
        buttons.addWidget(clear_btn)
        close_btn = QPushButton("Закрыть")
        close_btn.setObjectName("secondary")
        close_btn.clicked.connect(self.close)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

        self.name_edit.returnPressed.connect(self.reload)
        self.status_edit.returnPressed.connect(self.reload)
        install_shortcuts(self, on_save=self.reload, on_cancel=self.reject)
        self.reload()

    def _filters(self):
        date_from = (self.date_from_edit.date().toString("yyyy-MM-dd")
                     if self.date_from_cb.isChecked() else None)
        date_to = (self.date_to_edit.date().toString("yyyy-MM-dd")
                   if self.date_to_cb.isChecked() else None)
        return {
            'date_from': date_from,
            'date_to': date_to,
            'name': self.name_edit.text().strip(),
            'status': self.status_edit.text().strip(),
        }

    def reload(self):
        """Перечитывает историю с учётом фильтров."""
        self._rows = self.history.query(limit=5000, **self._filters())
        self.table.setRowCount(len(self._rows))
        from src.utils.refresh_info import build_status_tooltip
        for row, entry in enumerate(self._rows):
            duration = entry.get('duration_sec')
            error_reason = entry.get('error_reason', '') or ''
            saved_status = entry.get('status', '')
            values = [
                entry.get('finished_at', ''),
                entry.get('mode', ''),
                entry.get('name', ''),
                saved_status,
                '' if duration is None else round(float(duration), 1),
                error_reason,
            ]
            for col, value in enumerate(values):
                if col == 5 and error_reason:
                    first_line = error_reason.splitlines()[0]
                    item = QTableWidgetItem(first_line)
                    item.setToolTip(error_reason)
                else:
                    item = QTableWidgetItem(str(value))
                    if col == 3:
                        item.setToolTip(build_status_tooltip(
                            saved_status, error_reason, duration))
                self.table.setItem(row, col, item)
        self.count_label.setText(
            f"Записей: {len(self._rows)} (всего в истории: {self.history.count()})"
        )

    def export_xlsx(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Экспорт истории в Excel", "refresh_history.xlsx",
            "Excel (*.xlsx);;Все файлы (*)"
        )
        if not path:
            return
        try:
            count = self.history.export_xlsx(path, rows=self._rows)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Экспорт истории", f"Не удалось сохранить файл:\n{exc}")
            return
        QMessageBox.information(self, "Экспорт истории", f"Сохранено записей: {count}")

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Экспорт истории в CSV", "refresh_history.csv",
            "CSV (*.csv);;Все файлы (*)"
        )
        if not path:
            return
        try:
            count = self.history.export_csv(path, rows=self._rows)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Экспорт истории", f"Не удалось сохранить файл:\n{exc}")
            return
        QMessageBox.information(self, "Экспорт истории", f"Сохранено записей: {count}")

    def delete_old(self):
        answer = QMessageBox.question(
            self, "Очистка истории",
            "Удалить записи старше 30 дней?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        removed = self.history.delete_older_than(30)
        self.reload()
        QMessageBox.information(self, "Очистка истории", f"Удалено записей: {removed}")

    def clear_all(self):
        answer = QMessageBox.question(
            self, "Очистка истории",
            "Удалить все записи локальной истории?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        removed = self.history.clear()
        self.reload()
        QMessageBox.information(self, "Очистка истории", f"Удалено записей: {removed}")
