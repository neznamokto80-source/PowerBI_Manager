#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Проверка новой версии на GitHub Releases.

Есть ручная проверка и тихая автопроверка не чаще одного раза в сутки.
"""

import re
from datetime import datetime, timedelta

import requests

UPDATE_CHECK_INTERVAL_HOURS = 24

GITHUB_LATEST_URL = (
    "https://api.github.com/repos/neznamokto80-source/PowerBI_Manager/releases/latest"
)
RELEASES_PAGE = (
    "https://github.com/neznamokto80-source/PowerBI_Manager/releases/latest"
)


def parse_version(tag: str):
    """'v1.2.3' → (1, 2, 3). Нечисловые части отбрасываются."""
    numbers = re.findall(r'\d+', str(tag or ''))
    return tuple(int(n) for n in numbers) if numbers else (0,)


def is_newer(latest_tag: str, current_version: str) -> bool:
    """True, если версия в теге новее текущей."""
    return parse_version(latest_tag) > parse_version(current_version)


def should_check_for_update(last_check: str, now=None,
                            hours: int = UPDATE_CHECK_INTERVAL_HOURS) -> bool:
    """True, если автопроверку версии пора выполнить.

    last_check — время прошлой проверки в формате ISO (или пустая строка).
    """
    if not last_check:
        return True
    try:
        last = datetime.fromisoformat(str(last_check))
    except (TypeError, ValueError):
        return True
    current = now or datetime.now()
    if last.tzinfo is not None and current.tzinfo is None:
        current = current.astimezone()
    elif last.tzinfo is None and current.tzinfo is not None:
        last = last.astimezone()
    return (current - last) >= timedelta(hours=hours)


def check_latest_release(timeout: int = 10) -> dict:
    """Запрашивает последний релиз на GitHub. Может бросить исключение сети."""
    response = requests.get(
        GITHUB_LATEST_URL,
        timeout=timeout,
        headers={'Accept': 'application/vnd.github+json',
                 'User-Agent': 'PowerBIManager'},
    )
    response.raise_for_status()
    data = response.json()
    return {
        'tag': data.get('tag_name') or '',
        'url': data.get('html_url') or RELEASES_PAGE,
        'name': data.get('name') or '',
    }
