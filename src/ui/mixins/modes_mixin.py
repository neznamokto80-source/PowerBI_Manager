#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Режимы работы окна: облако (service) и сервер (PBIRS).
Переключение режима, видимость вкладок, подсветка кнопки режима.
"""

import logging

logger = logging.getLogger(__name__)


class ModesMixin:
    """Методы переключения режимов и видимости вкладок/фильтров."""

    def _update_workspace_group_title(self):
        """Обновляет заголовок группы 'Рабочие области' в зависимости от режима."""
        if hasattr(self, 'workspace_group'):
            if self.current_mode == 'server':
                self.workspace_group.setTitle("Папки")
            else:
                self.workspace_group.setTitle("Рабочие области")
        tree = getattr(self, 'workspace_combo', None)
        if tree is not None and hasattr(tree, 'set_folder_management_enabled'):
            tree.set_folder_management_enabled(self.current_mode == 'server')

    # ---------- Контекстное меню управления папками ----------

    def _workspace_item_texts(self):
        combo = getattr(self, 'workspace_combo', None)
        if combo is None:
            return []
        return [combo.itemText(i) for i in range(combo.count())]

    def _rebuild_workspace_items(self, texts, select_text=None):
        combo = getattr(self, 'workspace_combo', None)
        if combo is None:
            return
        combo.blockSignals(True)
        try:
            combo.clear()
            for text in texts:
                combo.addItem(text)
            if select_text in texts:
                combo.setCurrentIndex(texts.index(select_text))
        finally:
            combo.blockSignals(False)
        self.pbirs_folders = [t for t in texts if t.startswith('/')]

    @staticmethod
    def _valid_folder_name(name: str) -> bool:
        return bool(name) and '/' not in name and '\\' not in name

    def on_workspace_add_folder(self, parent_path):
        """Добавляет папку в дерево (правый клик → «Добавить папку»)."""
        from PyQt5.QtWidgets import QInputDialog, QMessageBox
        name, ok = QInputDialog.getText(self, "Новая папка", "Имя папки:")
        if not ok:
            return
        name = name.strip()
        if not self._valid_folder_name(name):
            QMessageBox.warning(self, "Новая папка", "Имя папки не должно быть пустым и не должно содержать / или \\.")
            return
        parent = parent_path if str(parent_path or '').startswith('/') else ''
        new_path = f"{parent}/{name}" if parent else f"/{name}"
        texts = self._workspace_item_texts()
        if new_path in texts:
            QMessageBox.information(self, "Новая папка", "Такая папка уже есть.")
            return
        insert_at = len(texts)
        for i, text in enumerate(texts):
            if parent and (text == parent or text.startswith(parent + '/')):
                insert_at = i + 1
        texts.insert(insert_at, new_path)
        self._rebuild_workspace_items(texts, select_text=new_path)
        self.log_message(f"Добавлена папка: {new_path}")

    def on_workspace_rename_folder(self, path):
        """Переименовывает папку и все вложенные папки."""
        from PyQt5.QtWidgets import QInputDialog, QMessageBox
        path = str(path or '')
        if not path.startswith('/'):
            return
        old_name = path.rsplit('/', 1)[-1]
        new_name, ok = QInputDialog.getText(
            self, "Переименовать папку", "Новое имя папки:", text=old_name
        )
        if not ok:
            return
        new_name = new_name.strip()
        if not self._valid_folder_name(new_name) or new_name == old_name:
            return
        prefix = path.rsplit('/', 1)[0]
        new_path = f"{prefix}/{new_name}" if prefix else f"/{new_name}"
        texts = self._workspace_item_texts()
        if new_path in texts:
            QMessageBox.information(self, "Переименовать папку", "Такая папка уже есть.")
            return
        updated = [new_path if t == path else new_path + t[len(path):] if t.startswith(path + '/') else t
                   for t in texts]
        self._rebuild_workspace_items(updated, select_text=new_path)
        # Обновляем пути загруженных отчётов, чтобы фильтр по папке работал
        for report in getattr(self, 'pbirs_reports', None) or []:
            report_path = report.get('Path') or ''
            if report_path == path or report_path.startswith(path + '/'):
                report['Path'] = new_path + report_path[len(path):]
        if hasattr(self, 'apply_filters'):
            self.apply_filters()
        self.log_message(f"Папка переименована: {path} → {new_path}")

    def on_workspace_delete_folder(self, path):
        """Удаляет папку и вложенные папки из дерева."""
        from PyQt5.QtWidgets import QMessageBox
        path = str(path or '')
        if not path.startswith('/'):
            return
        answer = QMessageBox.question(
            self, "Удалить папку",
            f"Удалить папку «{path.rsplit('/', 1)[-1]}» и все вложенные папки?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        texts = self._workspace_item_texts()
        remaining = [t for t in texts if t != path and not t.startswith(path + '/')]
        self._rebuild_workspace_items(remaining)
        # Убираем отчёты удалённой папки из загруженного списка
        reports = getattr(self, 'pbirs_reports', None)
        if reports:
            self.pbirs_reports = [
                r for r in reports
                if not ((r.get('Path') or '') == path
                        or (r.get('Path') or '').startswith(path + '/'))
            ]
        if hasattr(self, 'apply_filters'):
            self.apply_filters()
        self.log_message(f"Удалена папка: {path}")

    def _reset_backend_for_mode_switch(self, target_mode: str):
        """Сбрасывает бэкенд и UI при переключении между режимами Service и Server."""
        if self.current_mode == target_mode:
            return

        logger.info(f"Переключение режима с {self.current_mode} на {target_mode}")

        self.workspaces = []
        self.datasets = []
        self.current_workspace = None
        self.current_dataset = None
        self.current_pbirs_report = None

        self.update_ui_for_disconnected_state()

        if self.update_timer.isActive():
            self.update_timer.stop()
            self.log_message("Таймер автообновления остановлен при переключении режима.")
        self.auto_refresh_enabled = False
        self.cancel_refresh_watch()

        self.client = None
        self.refresh_manager = None
        self.integration = None
        self.data_provider = None

        self.current_mode = target_mode

        self.set_name_filter_text('')

        self.update_mode_badge()
        self._update_workspace_group_title()
        self.update_tabs_visibility()
        self.update_workflow_step()

        self.log_message(f"Режим переключен на {target_mode}. Готов к подключению.")

    def update_tabs_visibility(self):
        """Обновляет видимость вкладок в зависимости от текущего режима."""
        if not hasattr(self, 'tab_widget'):
            return

        if self.current_mode == 'server':
            self.tab_widget.setTabVisible(0, False)  # Обзор
            self.tab_widget.setTabVisible(1, False)  # Детали (облако)
            self.tab_widget.setTabVisible(2, True)   # Отчёты PBIRS
            self.tab_widget.setTabVisible(3, True)   # Источники PBIRS
            self.tab_widget.setTabVisible(4, True)   # Детали PBIRS
            if self.tab_widget.count() > 5:
                self.tab_widget.setTabVisible(5, False)  # История
            self.tab_widget.setCurrentIndex(2)
        else:
            self.tab_widget.setTabVisible(0, True)
            self.tab_widget.setTabVisible(1, True)
            self.tab_widget.setTabVisible(2, False)
            self.tab_widget.setTabVisible(3, False)
            self.tab_widget.setTabVisible(4, False)
            if self.tab_widget.count() > 5:
                self.tab_widget.setTabVisible(5, True)
            self.tab_widget.setCurrentIndex(0)

        if hasattr(self, 'pbirs_stats_widget'):
            self.pbirs_stats_widget.setVisible(False)

    def set_pbirs_filters_visible(self, visible: bool):
        """Переключает видимость PBIRS-фильтров в левой панели."""
        if hasattr(self, 'ui_components') and hasattr(self.ui_components, 'panels'):
            self.ui_components.panels._set_pbirs_filters_visible(visible)

    def update_mode_badge(self):
        """Подсвечивает кнопку выбранного режима: «Облако» или «Сервер»."""
        mode = self.current_mode
        pairs = (
            (getattr(self, 'connect_cloud_btn', None), mode == 'service'),
            (getattr(self, 'connect_server_btn', None), mode == 'server'),
        )
        for btn, active in pairs:
            if btn is None:
                continue
            btn.blockSignals(True)
            btn.setCheckable(True)
            btn.setChecked(active)
            btn.setObjectName('primary' if active else 'secondary')
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            btn.update()
            btn.blockSignals(False)
