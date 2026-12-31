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
                self.workspace_group.setTitle("Расположение отчетов")
            else:
                self.workspace_group.setTitle("Рабочие области")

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
