#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Хранилище настроек приложения.
Настройки хранятся в общей базе SQLite в папке данных
(%APPDATA%/PowerBIManager/powerbimanager.db на Windows).
"""

import copy
import logging
import os

from src.utils import database
from src.utils.app_paths import app_data_dir
from src.utils.secrets import protect, unprotect

logger = logging.getLogger(__name__)

# Секретные поля: шифруются при записи на диск (Windows DPAPI).
SECRET_FIELDS = (('telegram', 'bot_token'), ('email', 'password'))


def protect_secrets(data: dict) -> dict:
    """Возвращает копию словаря с зашифрованными секретами."""
    result = copy.deepcopy(data)
    for section_name, key in SECRET_FIELDS:
        section = result.get(section_name)
        if isinstance(section, dict) and section.get(key):
            section[key] = protect(str(section[key]))
    return result


def unprotect_secrets(data: dict) -> dict:
    """Расшифровывает секреты в словаре на месте и возвращает его."""
    for section_name, key in SECRET_FIELDS:
        section = data.get(section_name)
        if isinstance(section, dict) and section.get(key):
            section[key] = unprotect(str(section[key]))
    return data

DEFAULT_SETTINGS = {
    "theme": None,  # None = тема по умолчанию из themes.py
    "raw_logs_enabled": False,
    "raw_logs_path": "debug",
    "pbi_tools_path": "",
    "monitor_interval_sec": 30,
    "update_check_enabled": True,
    "storage_mode": "db",
    "diagnostics_include_logs": True,
    "diagnostics_log_lines": 200,
    "backups_enabled": True,
    "backups_dir": "",
    "backups_prefix": "",
    "backups_suffix": "_backup",
    "backups_timestamp": True,
    "backups_keep": 100,
    "last_update_check": "",
    "refresh_result_popup_enabled": True,
    "auto_refresh_on_refresh_enabled": True,
    "telegram": {
        "enabled": False,
        "bot_token": "",
        "chat_id": "",
        "parse_mode": "HTML",
    },
    "email": {
        "enabled": False,
        "smtp_host": "",
        "smtp_port": 587,
        "use_tls": True,
        "use_ssl": False,
        "username": "",
        "password": "",
        "from": "",
        "to": "",
        "subject_prefix": "[Power BI Monitor]",
    },
    "notify": {
        "channel": "telegram",
        "auto_enabled": False,
        "daily_time": "09:00",
        "send_on_finish_monitoring": True,
        "send_on_errors": True,
        "send_on_refresh": True,
        "include_all_statuses": False,
        "schedule_enabled": False,
        "schedule": {
            "freq": "daily",
            "interval": 1,
            "time": "09:00",
            "days": [0, 1, 2, 3, 4],
            "day_of_month": 1,
        },
    },
}


def _deep_merge(base, override):
    result = copy.deepcopy(base)
    if isinstance(override, dict):
        for key, value in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = _deep_merge(result[key], value)
            else:
                result[key] = value
    return result


class SettingsManager:
    """Синглтон для чтения и записи настроек приложения."""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if getattr(self, '_initialized', False):
            return
        self._initialized = True
        self._data = copy.deepcopy(DEFAULT_SETTINGS)
        self.load()

    @staticmethod
    def get_settings_dir():
        return app_data_dir()

    @staticmethod
    def get_settings_path():
        """Путь к базе данных с настройками (совместимость)."""
        return database.database_path()

    def load(self):
        data = copy.deepcopy(DEFAULT_SETTINGS)
        try:
            stored = database.load_settings_data()
            if isinstance(stored, dict):
                data = unprotect_secrets(_deep_merge(DEFAULT_SETTINGS, stored))
        except Exception as e:
            logger.warning("Не удалось прочитать настройки из БД: %s", e)
        self._data = data
        return self._data

    def save(self):
        try:
            payload = protect_secrets(self._data)
            if database.save_settings_data(payload):
                logger.info("Настройки сохранены в выбранное хранилище")
                return True
            return False
        except Exception as e:
            logger.error("Ошибка сохранения настроек в БД: %s", e)
            return False

    def all(self):
        return copy.deepcopy(self._data)

    def get(self, key, default=None):
        return self._data.get(key, default)

    def set(self, key, value):
        self._data[key] = value

    def section(self, name):
        return self._data.get(name, {})

    def update_section(self, name, values):
        if name not in self._data or not isinstance(self._data[name], dict):
            self._data[name] = {}
        self._data[name].update(values)

    def reset(self):
        self._data = copy.deepcopy(DEFAULT_SETTINGS)
        self.save()

    @staticmethod
    def mask_secret(value):
        if not value:
            return '***'
        return '***'
