#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Заголовок таблицы с фильтром «Отчёты/Датасеты» в столбце «Тип» (как в Excel).
"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QHeaderView, QMenu, QAction, QActionGroup

from ..icons import get_icon
from ..theme_colors import ThemeColors, get_active_theme


class TypeFilterHeader(QHeaderView):
    """Заголовок таблицы: в столбце «Тип» стрелка и меню фильтра."""

    def __init__(self, parent=None, filter_column=8, current='report',
                 on_change=None):
        super(TypeFilterHeader, self).__init__(Qt.Horizontal, parent)
        self._filter_column = filter_column
        self._current = current if current in ('report', 'dataset') else 'report'
        self._on_change = on_change
        self.setHighlightSections(True)
        self.setSectionsClickable(True)
        self.setToolTip(
            "Столбец «Тип»: нажмите, чтобы показать отчёты или датасеты"
        )

    def current_filter(self):
        """Текущий фильтр: 'report' или 'dataset'."""
        return self._current

    def set_filter(self, kind):
        """Устанавливает фильтр без вызова обработчика."""
        if kind in ('report', 'dataset'):
            self._current = kind
            self.viewport().update()

    def paintSection(self, painter, rect, logicalIndex):
        super(TypeFilterHeader, self).paintSection(painter, rect, logicalIndex)
        if logicalIndex != self._filter_column:
            return
        try:
            color = ThemeColors.get_icon_color(get_active_theme())
            pm = get_icon('chevron_down', color).pixmap(12, 12)
            if not pm.isNull():
                painter.save()
                x = rect.right() - pm.width() - 6
                y = rect.top() + (rect.height() - pm.height()) // 2
                painter.drawPixmap(x, y, pm)
                painter.restore()
        except Exception:  # noqa: BLE001
            pass

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self.logicalIndexAt(event.pos()) == self._filter_column:
                self._show_menu(event.globalPos())
                return
        super(TypeFilterHeader, self).mousePressEvent(event)

    def _show_menu(self, global_pos):
        menu = QMenu(self)
        group = QActionGroup(menu)
        group.setExclusive(True)
        for kind, label in (('report', 'Отчёты'), ('dataset', 'Датасеты')):
            action = QAction(label, menu)
            action.setCheckable(True)
            action.setChecked(kind == self._current)
            action.triggered.connect(
                lambda checked=False, k=kind: self._select(k)
            )
            group.addAction(action)
            menu.addAction(action)
        menu.exec(global_pos)

    def _select(self, kind):
        if kind == self._current:
            return
        self._current = kind
        self.viewport().update()
        if callable(self._on_change):
            self._on_change(kind)
