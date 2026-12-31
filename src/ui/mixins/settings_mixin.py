#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Настройки окна: применение темы, интервала, уведомлений и т.п.
"""

import logging

from src.ui.theme_colors import apply_theme_to_app, get_active_theme
from src.ui.themes import THEMES, DEFAULT_THEME_NAME

logger = logging.getLogger(__name__)


class SettingsMixin:
    """Применение и открытие настроек приложения."""

    def _apply_pre_ui_settings(self):
        """Применяет настройки темы и сырых логов до создания интерфейса."""
        data = self.settings_manager.all()
        theme = data.get('theme')
        if theme and theme in THEMES:
            self.current_theme = theme
        else:
            self.current_theme = (
                DEFAULT_THEME_NAME if DEFAULT_THEME_NAME in THEMES
                else list(THEMES.keys())[0]
            )
        if data.get('raw_logs_enabled'):
            self.debug_data_path = data.get('raw_logs_path') or 'debug'
        else:
            self.debug_data_path = None

    def post_init_settings(self):
        """Применяет настройки после создания интерфейса."""
        self.apply_settings()
        if hasattr(self, 'notify_operations'):
            self.notify_operations.start_timer()
        if hasattr(self, '_init_update_check'):
            self._init_update_check()

    def show_settings(self):
        """Открывает окно настроек."""
        from src.ui.settings_dialog import SettingsDialog
        dialog = SettingsDialog(self, self.settings_manager, main_window=self)
        dialog.exec()

    def apply_settings(self):
        """Применяет сохранённые настройки к интерфейсу и бэкенду."""
        try:
            data = self.settings_manager.all()

            theme = data.get('theme')
            if theme and theme in THEMES and theme != self.current_theme:
                self.current_theme = theme
                apply_theme_to_app(theme)
                if getattr(self, 'dataset_table', None) is not None and getattr(self, 'datasets', None):
                    try:
                        self.update_dataset_table(self.datasets)
                    except Exception:
                        pass
                if getattr(self, 'log_handler', None) is not None:
                    try:
                        self.log_handler.set_theme(theme)
                    except Exception:
                        pass
                if hasattr(self, 'update_mode_badge'):
                    self.update_mode_badge()

            if data.get('raw_logs_enabled'):
                self.debug_data_path = data.get('raw_logs_path') or 'debug'
            else:
                self.debug_data_path = None
            client = getattr(self, 'client', None)
            if client is not None and hasattr(client, 'set_debug_path'):
                try:
                    client.set_debug_path(self.debug_data_path)
                except Exception:
                    pass

            self.refresh_result_popup_enabled = bool(data.get('refresh_result_popup_enabled', True))
            self.auto_refresh_on_refresh_enabled = bool(data.get('auto_refresh_on_refresh_enabled', True))

            interval = data.get('monitor_interval_sec', 30)
            radios = {15: getattr(self, 'monitor_radio_15', None),
                      30: getattr(self, 'monitor_radio_30', None),
                      60: getattr(self, 'monitor_radio_60', None)}
            radio = radios.get(interval) or radios.get(30)
            if radio is not None:
                for r in radios.values():
                    if r is not None:
                        r.blockSignals(True)
                        r.setChecked(r is radio)
                        r.blockSignals(False)
                if hasattr(self, '_update_monitor_group_title'):
                    self._update_monitor_group_title()

            if hasattr(self, 'notify_operations'):
                self.notify_operations.apply_settings()
        except Exception as e:
            logger.error("Ошибка применения настроек: %s", e)
