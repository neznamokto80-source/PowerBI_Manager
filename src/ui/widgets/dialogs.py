#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Общие элементы диалогов: заголовок, подсказка, кнопки, горячие клавиши,
подсветка полей с ошибкой и единый текст ошибки."""

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import QLabel, QPushButton, QShortcut


def _pal():
    from src.ui.design import theme as design_theme, tokens
    return tokens.palette(design_theme.theme_manager.theme_id)


def make_title(text: str) -> QLabel:
    """Заголовок диалога."""
    label = QLabel(text)
    label.setObjectName("dialog_title")
    label.setWordWrap(True)
    return label


def make_hint(text: str, tooltip: str = None) -> QLabel:
    """Короткая подсказка серым цветом (стиль из QSS)."""
    label = QLabel(text)
    label.setObjectName("dialog_hint")
    label.setWordWrap(True)
    if tooltip:
        label.setToolTip(tooltip)
    return label


def style_button(btn: QPushButton, style: str = "secondary") -> QPushButton:
    """Присваивает кнопке стиль дизайн-системы: primary, secondary, danger."""
    if style in ("primary", "secondary", "danger"):
        btn.setObjectName(style)
    btn.setCursor(Qt.PointingHandCursor)
    return btn


def install_shortcuts(dialog, on_save=None, on_cancel=None):
    """Ctrl+S — сохранить, Esc — закрыть (через reject)."""
    save_sc = QShortcut(QKeySequence.Save, dialog)
    save_sc.activated.connect(on_save or dialog.accept)
    esc_sc = QShortcut(QKeySequence(Qt.Key_Escape), dialog)
    esc_sc.activated.connect(on_cancel or dialog.reject)
    return save_sc, esc_sc


def mark_invalid(widget, message: str = ""):
    """Красная рамка вокруг поля с ошибкой."""
    color = _pal().danger
    widget.setStyleSheet(f"border: 1px solid {color}; border-radius: 6px;")
    if message:
        widget.setToolTip(message)


def clear_invalid(widgets):
    """Снимает подсветку с полей."""
    for widget in widgets:
        try:
            widget.setStyleSheet("")
            widget.setToolTip("")
        except RuntimeError:
            pass


def format_error(error) -> str:
    """Единый вид ошибки: «Ошибка: что случилось»."""
    text = str(error or "").strip()
    if not text:
        return "Ошибка"
    return text if text.lower().startswith("ошибка") else f"Ошибка: {text}"
