#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Маскирование секретов в логах и диагностике.

Секреты (токены, пароли) не должны попадать в файл лога и в окно логов.
"""

import logging
import re

_MASK_PATTERNS = (
    # Шифртекст Windows DPAPI
    (re.compile(r'dpapi:[A-Za-z0-9+/=]+'), 'dpapi:***'),
    # Заголовок Authorization: Bearer ...
    (re.compile(r'(?i)(Bearer\s+)[A-Za-z0-9._\-]+'), r'\1***'),
    # Токен Telegram вида 123456789:AAE...
    (re.compile(r'\b\d{6,}:[A-Za-z0-9_\-]{20,}\b'), '***'),
    # Поля вида password=..., "bot_token": "...", token: ...
    (re.compile(r'(?i)(["\']?(?:password|passwd|bot_token|token|secret|api_key)'
                r'["\']?\s*[=:]\s*["\']?)[^"\'\s,;}]+'), r'\1***'),
)

SECRET_SETTING_KEYS = frozenset({'password', 'bot_token'})


def mask_text(text) -> str:
    """Заменяет секреты в строке на ***."""
    if text is None:
        return ''
    value = str(text)
    for pattern, replacement in _MASK_PATTERNS:
        value = pattern.sub(replacement, value)
    return value


def mask_settings(data):
    """Копия словаря настроек без секретов (для диагностики)."""
    if isinstance(data, dict):
        result = {}
        for key, value in data.items():
            if key in SECRET_SETTING_KEYS and value:
                result[key] = '***'
            else:
                result[key] = mask_settings(value)
        return result
    if isinstance(data, list):
        return [mask_settings(item) for item in data]
    if isinstance(data, str):
        return mask_text(data)
    return data


class SecretMaskFilter(logging.Filter):
    """Фильтр logging: маскирует секреты в сообщении записи."""

    def filter(self, record):
        try:
            record.msg = mask_text(record.getMessage())
            record.args = ()
        except Exception:  # noqa: BLE001
            pass
        return True
