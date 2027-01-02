#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Виджет «дерево рабочих областей / папок отчётов».
Совместим по API с QComboBox (addItem, clear, currentIndex, itemText и т.д.),
отображает элементы как иерархическое дерево с иконками папок и галочкой
у выбранного элемента.
"""

from PyQt5.QtCore import Qt, QSize, QEvent, QObject, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QIcon, QPainter, QPixmap
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QTreeWidget, QTreeWidgetItem, QAbstractItemView,
    QMenu, QInputDialog, QMessageBox, QLabel
)

_FOLDER_ICONS = {}


def folder_icon() -> QIcon:
    """Иконка папки в цветах текущей темы (без жёстких hex-цветов)."""
    from src.ui.design import theme as design_theme, tokens
    theme_id = tokens.normalize_theme_id(design_theme.theme_manager.theme_id)
    cached = _FOLDER_ICONS.get(theme_id)
    if cached is not None:
        return cached
    pal = tokens.palette(theme_id)
    back = tokens.mix(pal.accent, pal.bg, 0.30)
    main = pal.accent
    light = tokens.mix(pal.accent, pal.text, 0.35)
    pixmap = QPixmap(18, 16)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(Qt.NoPen)
    # Задняя часть с язычком
    painter.setBrush(QColor(back))
    painter.drawRoundedRect(1, 2, 8, 4, 1, 1)
    # Основная часть папки
    painter.setBrush(QColor(main))
    painter.drawRoundedRect(1, 4, 16, 11, 2, 2)
    # Светлая полоска сверху
    painter.setBrush(QColor(light))
    painter.drawRoundedRect(3, 6, 12, 2, 1, 1)
    painter.end()
    icon = QIcon(pixmap)
    _FOLDER_ICONS[theme_id] = icon
    return icon


ALL_FOLDERS_LABEL = "Все папки"


def pbix_paths_from_mime(mime) -> list:
    """Список локальных путей .pbix из MIME-данных перетаскивания."""
    if not mime or not mime.hasUrls():
        return []
    result = []
    for url in mime.urls():
        path = url.toLocalFile() if hasattr(url, 'toLocalFile') else ''
        if path and path.lower().endswith('.pbix'):
            result.append(path)
    return result


class _DropFilter(QObject):
    """Принимает перетаскивание .pbix на виджет и вызывает callback."""

    def __init__(self, widget, callback):
        super().__init__(widget)
        self.widget = widget
        self.callback = callback

    def eventFilter(self, obj, event):
        etype = event.type()
        if etype in (QEvent.DragEnter, QEvent.DragMove):
            if pbix_paths_from_mime(event.mimeData()):
                event.acceptProposedAction()
                return True
        elif etype == QEvent.Drop:
            paths = pbix_paths_from_mime(event.mimeData())
            if paths:
                event.acceptProposedAction()
                self.callback(paths)
                return True
        return False


def install_pbix_drop(widget, callback):
    """Включает перетаскивание .pbix на виджет (например, таблицу)."""
    widget.setAcceptDrops(True)
    if hasattr(widget, 'viewport'):
        widget.viewport().setAcceptDrops(True)
        filt = _DropFilter(widget.viewport(), callback)
        widget.viewport().installEventFilter(filt)
        widget._pbix_drop_filter = filt
    else:
        filt = _DropFilter(widget, callback)
        widget.installEventFilter(filt)
        widget._pbix_drop_filter = filt
    return filt


class _DropTreeWidget(QTreeWidget):
    """Дерево, принимающее .pbix на папку."""

    filesDropped = pyqtSignal(object, object)

    def dragEnterEvent(self, event):
        if pbix_paths_from_mime(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if pbix_paths_from_mime(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        paths = pbix_paths_from_mime(event.mimeData())
        if not paths:
            super().dropEvent(event)
            return
        event.acceptProposedAction()
        item = self.itemAt(event.pos())
        self.filesDropped.emit(item, paths)


class WorkspaceTree(QWidget):
    currentIndexChanged = pyqtSignal(int)
    addFolderRequested = pyqtSignal(str)      # путь родительской папки
    renameFolderRequested = pyqtSignal(str)   # путь папки
    deleteFolderRequested = pyqtSignal(str)   # путь папки
    uploadReportRequested = pyqtSignal(str)   # путь папки для загрузки
    filesDropped = pyqtSignal(str, object)    # папка и список .pbix

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []          # [{text, data, widget_item}]
        self._current_index = -1
        self._rebuilding = False
        self._folder_management_enabled = False
        self._search_text = ''

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.tree = _DropTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setIndentation(10)
        self.tree.setIconSize(QSize(18, 16))
        self.tree.setStyleSheet("QTreeWidget::item { padding: 1px 0; }")
        self.setMinimumHeight(120)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tree.setMinimumHeight(160)
        layout.addWidget(self.tree)

        self.empty_label = QLabel("")
        self.empty_label.setObjectName("hint")
        self.empty_label.setWordWrap(True)
        self.empty_label.setVisible(False)
        layout.addWidget(self.empty_label)

        self.tree.currentItemChanged.connect(self._on_current_item_changed)
        self.tree.itemClicked.connect(self._on_item_clicked)
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        self.tree.filesDropped.connect(self._on_files_dropped)

    def _on_files_dropped(self, item, paths):
        folder = self._item_path(item)
        if folder == ALL_FOLDERS_LABEL or (folder and not folder.startswith('/')):
            folder = ''
        self.filesDropped.emit(folder, list(paths or []))

    def set_search_text(self, text: str):
        """Фильтрует папки по части пути/имени и подсвечивает совпадения."""
        self._search_text = str(text or '').strip().lower()
        self._apply_search_filter()

    def _apply_search_filter(self):
        from src.ui.design import theme as design_theme, tokens
        theme_id = tokens.normalize_theme_id(design_theme.theme_manager.theme_id)
        accent = QColor(tokens.palette(theme_id).accent)
        term = self._search_text
        entries = {id(e.get('widget_item')): e for e in self._items}

        def apply(item):
            entry = entries.get(id(item))
            text = entry['text'] if entry else item.text(0)
            matched = bool(term) and term in str(text).lower()
            child_visible = False
            for i in range(item.childCount()):
                if apply(item.child(i)):
                    child_visible = True
            visible = (not term) or matched or child_visible
            item.setHidden(not visible)
            font = item.font(0)
            font.setBold(matched)
            item.setFont(0, font)
            if matched:
                item.setForeground(0, QBrush(accent))
            else:
                item.setData(0, Qt.ForegroundRole, None)
            return visible

        visible_count = 0
        for i in range(self.tree.topLevelItemCount()):
            if apply(self.tree.topLevelItem(i)):
                visible_count += 1
        if term:
            self.tree.expandAll()
        self.tree.setVisible(visible_count > 0)
        if visible_count:
            self.empty_label.setVisible(False)
        elif term:
            self.empty_label.setText(
                "Папка не найдена. Проверьте запрос или очистите поле поиска."
            )
            self.empty_label.setVisible(True)
        elif self.tree.topLevelItemCount() == 0:
            self.empty_label.setText(
                "Нет папок. Подключитесь к серверу или перетащите .pbix на таблицу отчётов."
            )
            self.empty_label.setVisible(True)
        else:
            self.empty_label.setVisible(False)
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
        upload_action = menu.addAction("Загрузить отчёт на сервер")
        menu.addSeparator()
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
        if chosen == upload_action:
            self.uploadReportRequested.emit(parent_path)
        elif chosen == add_action:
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
            label = label or '/'
            if len(label) > 28:
                label = label[:13].rstrip() + '…' + label[-11:].lstrip()
            return label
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
            self._apply_search_filter()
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

    def _on_item_clicked(self, item, column):
        """Клик по папке всегда ставит галочку на выбранной папке."""
        if self._rebuilding or item is None:
            return
        idx = item.data(0, Qt.UserRole)
        if idx is None:
            return
        idx = int(idx)
        if idx != self._current_index:
            self.setCurrentIndex(idx)
        else:
            self._update_check_states(-1)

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
