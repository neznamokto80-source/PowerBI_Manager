#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тихая автопроверка новой версии при запуске (не чаще раза в сутки).

При наличии новой версии в окне появляется полоса со ссылкой на скачивание.
"""

import logging
import os
from datetime import datetime

from PyQt5.QtCore import QTimer

logger = logging.getLogger(__name__)


class UpdateCheckMixin:
    """Автопроверка версии при запуске."""

    def _init_update_check(self):
        self._update_banner = None
        self._update_check_running = False
        # Задержка, чтобы окно успело открыться
        QTimer.singleShot(3000, self._auto_check_updates)

    def _auto_check_updates(self):
        if os.environ.get('POWERBIMANAGER_NO_UPDATE_CHECK'):
            return
        try:
            data = self.settings_manager.all()
        except Exception:  # noqa: BLE001
            return
        if not data.get('update_check_enabled', True):
            return
        from src.utils.update_checker import should_check_for_update
        if not should_check_for_update(data.get('last_update_check', '')):
            return
        self._run_update_check()

    def _save_last_update_check(self):
        try:
            self.settings_manager.set('last_update_check',
                                      datetime.now().isoformat(timespec='seconds'))
            self.settings_manager.save()
        except Exception as exc:  # noqa: BLE001
            logger.debug("Не удалось сохранить время проверки версии: %s", exc)

    def _run_update_check(self):
        """Запускает проверку версии в фоне. Ошибки не показываются пользователю."""
        if self._update_check_running:
            return
        self._update_check_running = True
        from src.utils.background import run_in_background
        from src.utils.update_checker import check_latest_release

        def done(info):
            self._update_check_running = False
            self._save_last_update_check()
            tag = (info or {}).get('tag', '')
            url = (info or {}).get('url', '')
            from src import __version__
            from src.utils.update_checker import is_newer
            if is_newer(tag, __version__):
                self._show_update_banner(tag, url)
                if hasattr(self, 'log_message'):
                    self.log_message(f"Доступна новая версия: {tag}")

        def fail(error):
            self._update_check_running = False
            self._save_last_update_check()
            logger.debug("Автопроверка версии не удалась: %s", error)

        run_in_background(self, check_latest_release, done, fail)

    def _show_update_banner(self, tag: str, url: str):
        """Показывает полосу с предложением скачать новую версию."""
        from src.ui.widgets.components import UpdateBanner
        if self._update_banner is not None:
            try:
                self._update_banner.setParent(None)
                self._update_banner.deleteLater()
            except Exception:  # noqa: BLE001
                pass
        self._update_banner = UpdateBanner(self, tag, url)
        layout = getattr(self, 'main_layout', None)
        if layout is not None:
            layout.insertWidget(1, self._update_banner)
        else:
            self._update_banner.setParent(self)
            self._update_banner.show()
