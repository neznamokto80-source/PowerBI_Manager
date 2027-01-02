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

GITHUB_REPO_API = "https://api.github.com/repos/neznamokto80-source/PowerBI_Manager"
GITHUB_LATEST_URL = GITHUB_REPO_API + "/releases/latest"
GITHUB_TAGS_URL = GITHUB_REPO_API + "/tags"
RELEASES_PAGE = (
    "https://github.com/neznamokto80-source/PowerBI_Manager/releases/latest"
)
TAGS_PAGE = "https://github.com/neznamokto80-source/PowerBI_Manager/tags"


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
    headers = {'Accept': 'application/vnd.github+json',
               'User-Agent': 'PowerBIManager'}
    response = requests.get(GITHUB_LATEST_URL, timeout=timeout,
                            headers=headers)
    if response.status_code == 404:
        return check_repository_tags(timeout=timeout)
    response.raise_for_status()
    data = response.json()
    tag = data.get('tag_name') or ''
    if not tag:
        return check_repository_tags(timeout=timeout)
    return {
        'tag': tag,
        'url': data.get('html_url') or RELEASES_PAGE,
        'name': data.get('name') or '',
    }


def check_repository_tags(timeout: int = 10) -> dict:
    """Проверяет git-теги репозитория, если релизы ещё не созданы."""
    response = requests.get(
        GITHUB_TAGS_URL,
        timeout=timeout,
        headers={'Accept': 'application/vnd.github+json',
                 'User-Agent': 'PowerBIManager'},
    )
    response.raise_for_status()
    tags = response.json()
    if not isinstance(tags, list) or not tags:
        return {'tag': '', 'url': TAGS_PAGE, 'name': ''}
    best = tags[0]
    for item in tags:
        if isinstance(item, dict) and is_newer(item.get('name', ''),
                                              best.get('name', '')):
            best = item
    name = best.get('name') or ''
    url = TAGS_PAGE
    if isinstance(best.get('commit'), dict) and best['commit'].get('html_url'):
        url = best['commit']['html_url']
    return {'tag': name, 'url': url, 'name': name}
