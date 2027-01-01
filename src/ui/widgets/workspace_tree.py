#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Виджет «дерево рабочих областей / папок отчётов».
Совместим по API с QComboBox (addItem, clear, currentIndex, itemText и т.д.),
отображает элементы как иерархическое дерево с иконками папок и галочкой
у выбранного элемента.
"""

from PyQt5.QtCore import Qt, QSize, pyqtSignal
from PyQt5.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QTreeWidget, QTreeWidgetItem, QAbstractItemView,
    QMenu, QInputDialog, QMessageBox
)

_FOLDER_ICON = None


def folder_icon() -> QIcon:
    """Синяя иконка папки (как в дереве папок)."""
    global _FOLDER_ICON
    if _FOLDER_ICON is not None:
        return _FOLDER_ICON
    pixmap = QPixmap(18, 16)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(Qt.NoPen)
    # Задняя часть с язычком
    painter.setBrush(QColor('#2F7FE0'))
    painter.drawRoundedRect(1, 2, 8, 4, 1, 1)
    # Основная часть папки
    painter.setBrush(QColor('#4C9AFF'))
    painter.drawRoundedRect(1, 4, 16, 11, 2, 2)
    # Светлая полоска сверху
    painter.setBrush(QColor('#7DB8FF'))
    painter.drawRoundedRect(3, 6, 12, 2, 1, 1)
    painter.end()
    _FOLDER_ICON = QIcon(pixmap)
    return _FOLDER_ICON


ALL_FOLDERS_LABEL = "Все папки"


class WorkspaceTree(QWidget):
    currentIndexChanged = pyqtSignal(int)
    addFolderRequested = pyqtSignal(str)      # путь родительской папки
    renameFolderRequested = pyqtSignal(str)   # путь папки
    deleteFolderRequested = pyqtSignal(str)   # путь папки

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []          # [{text, data, widget_item}]
        self._current_index = -1
        self._rebuilding = False
        self._folder_management_enabled = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setIndentation(16)
        self.tree.setIconSize(QSize(18, 16))
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tree.setMinimumHeight(160)
        layout.addWidget(self.tree)

        self.tree.currentItemChanged.connect(self._on_current_item_changed)
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)

    def set_folder_management_enabled(self, enabled: bool):
        """Включает контекстное меню управления папками (режим сервера)."""
        self._folder_management_enabled = bool(enabled)

    # ---------- Контекстное меню папок ----------

    def _item_path(self, widget_item) -> str:
        """Полный путь элемента дерева (или пустая строка)."""
        if widget_item is None:
            return ''
        idx = widget_item.data(0, Qt.UserRole)
        if idx is None:
            return ''
        try:
            return self._items[int(idx)]['text']
        except (IndexError, TypeError, ValueError):
            return ''

    def _show_context_menu(self, pos):
        if not self._folder_management_enabled:
            return
        widget_item = self.tree.itemAt(pos)
        path = self._item_path(widget_item)
        is_root_entry = not path or path == ALL_FOLDERS_LABEL or not path.startswith('/')

        menu = QMenu(self)
        add_action = menu.addAction("Добавить папку")
        rename_action = menu.addAction("Переименовать")
        delete_action = menu.addAction("Удалить")
        if is_root_entry:
            rename_action.setEnabled(False)
            delete_action.setEnabled(False)

        chosen = menu.exec_(self.tree.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        parent_path = '' if is_root_entry else path
        if chosen == add_action:
            self.addFolderRequested.emit(parent_path)
        elif chosen == rename_action and not is_root_entry:
            self.renameFolderRequested.emit(path)
        elif chosen == delete_action and not is_root_entry:
            self.deleteFolderRequested.emit(path)

    # ---------- QComboBox-совместимый API ----------

    def clear(self):
        self._rebuilding = True
        try:
            self._items = []
            self._current_index = -1
            self.tree.clear()
        finally:
            self._rebuilding = False

    def addItem(self, text, data=None):
        self._items.append({'text': str(text), 'data': data})
        self._rebuild()

    def addItems(self, texts):
        for t in texts:
            self._items.append({'text': str(t), 'data': None})
        self._rebuild()

    def count(self):
        return len(self._items)

    def itemText(self, index):
        if 0 <= index < len(self._items):
            return self._items[index]['text']
        return ''

    def itemData(self, index, role=None):
        if 0 <= index < len(self._items):
            return self._items[index]['data']
        return None

    def currentIndex(self):
        return self._current_index

    def currentText(self):
        return self.itemText(self._current_index)

    def findText(self, text):
        for i, item in enumerate(self._items):
            if item['text'] == text:
                return i
        return -1

    def setCurrentIndex(self, index):
        if index < 0 or index >= len(self._items):
            return
        if index == self._current_index:
            return
        previous = self._current_index
        self._current_index = index
        self._update_check_states(previous)
        self._select_widget_item(index)
        self.currentIndexChanged.emit(index)

    def setEnabled(self, enabled):
        self.tree.setEnabled(enabled)
        super().setEnabled(enabled)

    # ---------- Внутренняя логика дерева ----------

    @staticmethod
    def _display_label(text: str) -> str:
        if text.startswith('/') and text != '/':
            label = text.rstrip('/').rsplit('/', 1)[-1]
            return label or '/'
        return text

    def _rebuild(self):
        self._rebuilding = True
        try:
            selected_text = self.itemText(self._current_index) if self._current_index >= 0 else None
            self.tree.blockSignals(True)
            self.tree.clear()
            path_items = {}
            icon = folder_icon()
            for idx, entry in enumerate(self._items):
                text = entry['text']
                widget_item = QTreeWidgetItem([self._display_label(text)])
                widget_item.setData(0, Qt.UserRole, idx)
                widget_item.setToolTip(0, text)
                widget_item.setIcon(0, icon)
                widget_item.setFlags(
                    widget_item.flags()
                    | Qt.ItemIsUserCheckable
                    | Qt.ItemIsSelectable
                )
                widget_item.setCheckState(
                    0, Qt.Checked if idx == self._current_index else Qt.Unchecked
                )
                entry['widget_item'] = widget_item
                parent_path = None
                if text.startswith('/') and text != '/':
                    parent_path = text.rsplit('/', 1)[0] or '/'
                if parent_path and parent_path in path_items:
                    path_items[parent_path].addChild(widget_item)
                else:
                    self.tree.addTopLevelItem(widget_item)
                if text.startswith('/'):
                    path_items[text] = widget_item
            self.tree.expandAll()
            if selected_text is not None:
                idx = self.findText(selected_text)
                if idx >= 0:
                    self._current_index = idx
                    self._select_widget_item(idx)
            self.tree.blockSignals(False)
        finally:
            self._rebuilding = False

    def _select_widget_item(self, index):
        if index < 0 or index >= len(self._items):
            return
        widget_item = self._items[index].get('widget_item')
        if widget_item is not None:
            self.tree.blockSignals(True)
            try:
                self.tree.setCurrentItem(widget_item)
                widget_item.setSelected(True)
            finally:
                self.tree.blockSignals(False)

    def _update_check_states(self, previous_index):
        self.tree.blockSignals(True)
        try:
            for idx, entry in enumerate(self._items):
                item = entry.get('widget_item')
                if item is None:
                    continue
                state = Qt.Checked if idx == self._current_index else Qt.Unchecked
                if item.checkState(0) != state:
                    item.setCheckState(0, state)
        finally:
            self.tree.blockSignals(False)

    def _on_current_item_changed(self, current, previous):
        if self._rebuilding or current is None:
            return
        idx = current.data(0, Qt.UserRole)
        if idx is None:
            return
        idx = int(idx)
        if idx == self._current_index:
            return
        previous_index = self._current_index
        self._current_index = idx
        self._update_check_states(previous_index)
        self.currentIndexChanged.emit(self._current_index)

    def _on_item_changed(self, item, column):
        if self._rebuilding or item is None or column != 0:
            return
        idx = item.data(0, Qt.UserRole)
        if idx is None:
            return
        idx = int(idx)
        checked = item.checkState(0) == Qt.Checked
        if checked and idx != self._current_index:
            self.setCurrentIndex(idx)
        elif not checked and idx == self._current_index:
            self._update_check_states(-1)
