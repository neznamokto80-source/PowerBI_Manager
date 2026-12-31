#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Диагностический файл: версия, система, настройки без секретов, хвост лога.
"""

import json
import os
import platform
import sys
from datetime import datetime

from src.utils import app_paths
from src.utils.log_mask import mask_settings, mask_text


def _log_tail(log_path: str, max_lines: int = 200) -> str:
    if not log_path or not os.path.isfile(log_path):
        return "(файл лога не найден)"
    try:
        with open(log_path, 'r', encoding='utf-8', errors='replace') as handle:
            lines = handle.readlines()
    except OSError as exc:
        return f"(не удалось прочитать лог: {exc})"
    tail = lines[-max_lines:]
    return mask_text(''.join(tail)).strip() or "(лог пуст)"


def collect_diagnostics(app_version: str, settings_data: dict,
                        log_path: str = '', max_log_lines: int = 200) -> str:
    """Возвращает текст диагностического файла. Секреты замаскированы."""
    safe_settings = mask_settings(settings_data or {})
    try:
        settings_text = json.dumps(safe_settings, ensure_ascii=False, indent=2)
    except (TypeError, ValueError):
        settings_text = str(safe_settings)
    lines = [
        f"PowerBIManager {app_version}",
        f"Дата: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"ОС: {platform.platform()}",
        f"Python: {sys.version.split()[0]}",
        f"Папка данных: {app_paths.app_data_dir()}",
        f"Лог: {log_path or app_paths.log_file_path()}",
        "",
        "Настройки (без секретов):",
        settings_text,
        "",
        f"Последние строки лога (до {max_log_lines}):",
        _log_tail(log_path or app_paths.log_file_path(), max_log_lines),
        "",
    ]
    return '\n'.join(lines)
