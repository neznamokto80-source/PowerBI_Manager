#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Неблокирующее окно «Результаты обновления».

Окно не модальное: пользователь может продолжать работу.
Для каждого объекта показываются статус, причина ошибки и время работы.
"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout, QHBoxLayout

from src.utils.stats_calculator import format_duration


def normalize_results(results):
    """Приводит результаты к словарям: name, status, error, duration_sec."""
    normalized = []
    for item in results or []:
        if isinstance(item, dict):
            normalized.append({
                'name': str(item.get('name', '')),
                'status': str(item.get('status', '')),
                'error': str(item.get('error') or ''),
                'duration_sec': item.get('duration_sec'),
            })
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            normalized.append({
                'name': str(item[0]),
                'status': str(item[1]),
                'error': '',
                'duration_sec': None,
            })
    return normalized


def format_result_lines(results) -> str:
    """Строки результата: статус, причина ошибки, время работы."""
    lines = []
    for item in normalize_results(results):
        lines.append(f"• {item['name']}: {item['status']}")
        if item['error']:
            error_lines = str(item['error']).splitlines()
            lines.append(f"    Причина: {error_lines[0]}")
            for extra_line in error_lines[1:]:
                lines.append(f"      {extra_line}")
        if item['duration_sec'] is not None:
            lines.append(f"    Время работы: {format_duration(item['duration_sec'])}")
    return "\n".join(lines)


class RefreshResultDialog(QDialog):
    """Показывает список результатов обновления и длительность наблюдения."""

    def __init__(self, parent, results, duration_sec=None):
        super().__init__(parent)
        self.setWindowTitle("Обновление завершено")
        self.setModal(False)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(10)

        title = QLabel("Результаты обновления")
        title.setObjectName("section_title")
        layout.addWidget(title)

        if duration_sec is not None:
            duration = QLabel(f"Длительность наблюдения: {format_duration(duration_sec)}")
            duration.setObjectName("subtitle")
            layout.addWidget(duration)

        self.body_label = QLabel(format_result_lines(results))
        self.body_label.setWordWrap(True)
        self.body_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.body_label.setToolTip(self.body_label.text())
        layout.addWidget(self.body_label)

        buttons = QHBoxLayout()
        buttons.addStretch()
        close_btn = QPushButton("Закрыть")
        close_btn.setObjectName("secondary")
        close_btn.clicked.connect(self.close)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

    def plain_text(self) -> str:
        """Текст результата для проверок и копирования."""
        return self.body_label.text()
