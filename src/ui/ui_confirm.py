#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Подтверждение опасных пакетных действий.

Один диалог для всех пакетных операций (обновление, расписания).
"""

from PyQt5.QtWidgets import QMessageBox


def confirm_batch_action(parent, title: str, text: str) -> bool:
    """Спрашивает подтверждение. Возвращает True только при выборе «Да»."""
    answer = QMessageBox.question(
        parent, title, text,
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.No,
    )
    return answer == QMessageBox.Yes
