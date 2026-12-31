#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Простой кэш в памяти с временем жизни записей (TTL).

Снижает нагрузку на API при частом мониторинге.
"""

import time


class TTLCache:
    """Кэш {ключ: значение} с ограниченным временем жизни."""

    def __init__(self, ttl_sec: float = 45.0, clock=None):
        self.ttl_sec = float(ttl_sec)
        self._clock = clock or time.monotonic
        self._items = {}

    def get(self, key, default=None):
        item = self._items.get(key)
        if item is None:
            return default
        expires_at, value = item
        if self._clock() >= expires_at:
            self._items.pop(key, None)
            return default
        return value

    def set(self, key, value):
        self._items[key] = (self._clock() + self.ttl_sec, value)

    def clear(self):
        self._items.clear()

    def __len__(self):
        return len(self._items)
