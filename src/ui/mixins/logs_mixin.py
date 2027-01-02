#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Логи и диагностика: панель логов, открытие папки логов, экспорт
диагностического файла. Секреты в логах маскируются.
"""

import logging
import os
from datetime import datetime

from PyQt5.QtCore import QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import QApplication, QFileDialog

from src.utils.log_handler import QTextEditLogHandler

logger = logging.getLogger(__name__)


class LogsMixin:
    """Методы панели логов и диагностики."""

    def setup_log_handler(self):
        """Настраивает обработчик логов для вывода в панель логов."""
        if not hasattr(self, 'logs_text'):
            logger.warning("logs_text не найден, обработчик логов не будет настроен.")
            return
        if self.logs_text is None:
            logger.warning("logs_text равен None, обработчик логов не будет настроен.")
            return

        logger.info("Настройка обработчика логов для UI...")

        handler = QTextEditLogHandler(self.logs_text)
        handler.setLevel(logging.INFO)
        handler.set_theme(self.current_theme)
        try:
            from src.utils import database
            handler.seed_history(database.recent_logs(500))
        except Exception:  # noqa: BLE001
            pass
        self.log_handler = handler

        root_logger = logging.getLogger()
        if root_logger.level == logging.NOTSET or root_logger.level > logging.INFO:
            root_logger.setLevel(logging.INFO)
        root_logger.addHandler(handler)

        logger.info("Обработчик логов для UI настроен.")

    def toggle_logs_panel(self):
        """Разворачивает или сворачивает панель логов."""
        self.logs_expanded = not getattr(self, 'logs_expanded', False)
        if hasattr(self, 'logs_text'):
            self.logs_text.setVisible(self.logs_expanded)
        btn = getattr(self, 'logs_toggle_btn', None)
        if btn is not None:
            btn.setText("▾ Логи" if self.logs_expanded else "▸ Логи")
        splitter = getattr(self, 'vertical_splitter', None)
        if splitter is not None:
            total = sum(splitter.sizes()) or 800
            if self.logs_expanded:
                h = max(160, int(total * 0.32))
                splitter.setSizes([max(200, total - h), h])
            else:
                splitter.setSizes([max(200, total - 44), 44])

    def on_log_filter_changed(self, idx=None):
        """Применяет фильтр уровня логов."""
        combo = getattr(self, 'logs_filter_combo', None)
        key = combo.currentData() if combo is not None else ""
        handler = getattr(self, 'log_handler', None)
        if handler is not None:
            handler.set_filter(key or "")

    def copy_logs(self):
        """Копирует содержимое логов в буфер обмена."""
        text = self.logs_text.toPlainText() if hasattr(self, 'logs_text') else ''
        QApplication.clipboard().setText(text)
        self.show_toast("Логи скопированы", "success")

    def clear_logs(self):
        """Очищает панель логов и записи логов в базе данных."""
        if hasattr(self, 'logs_text'):
            self.logs_text.clear()
        handler = getattr(self, 'log_handler', None)
        if handler is not None:
            handler.clear()
        try:
            from src.utils import database
            database.clear_logs()
        except Exception:  # noqa: BLE001
            pass
        self.show_toast("Логи очищены", "info")

    def open_logs_folder(self):
        """Открывает папку с базой данных и журналами в проводнике."""
        from src.utils import app_paths
        folder = app_paths.app_data_dir()
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        self.show_toast("Открыта папка данных", "info")

    def export_diagnostics(self):
        """Сохраняет диагностический файл: версия, настройки без секретов, лог."""
        from src import __version__
        from src.utils.diagnostics import collect_diagnostics
        from src.utils import app_paths
        default_name = (
            f"PowerBIManager_diagnostics_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        )
        path, _ = QFileDialog.getSaveFileName(
            self, "Сохранить диагностику", default_name,
            "Текстовый файл (*.txt);;Все файлы (*)"
        )
        if not path:
            return
        try:
            settings_data = self.settings_manager.all()
            include_logs = bool(settings_data.get('diagnostics_include_logs', True))
            try:
                max_lines = int(settings_data.get('diagnostics_log_lines', 200))
            except (TypeError, ValueError):
                max_lines = 200
            text = collect_diagnostics(
                __version__, settings_data,
                max_log_lines=max(20, min(1000, max_lines)),
                include_logs=include_logs,
            )
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(text)
        except Exception as exc:  # noqa: BLE001
            from PyQt5.QtWidgets import QMessageBox
            QMessageBox.warning(self, "Диагностика",
                                f"Не удалось сохранить файл:\n{exc}")
            return
        self.show_toast(f"Диагностика сохранена: {os.path.basename(path)}", "success")
