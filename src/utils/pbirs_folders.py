#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Построение списка путей папок PBIRS для дерева в приложении.

Учитываются и реальные папки с сервера (в том числе пустые), и папки,
в которых лежат отчёты.
"""

from typing import Any, Dict, Iterable, List


def normalize_folder_path(path: Any) -> str:
    """Приводит путь к виду «/Папка/Вложенная» (корень — «/»)."""
    value = str(path or "/").strip().replace("\\", "/")
    if not value.startswith("/"):
        value = "/" + value
    while "//" in value:
        value = value.replace("//", "/")
    if len(value) > 1:
        value = value.rstrip("/")
    return value or "/"


def _add_with_ancestors(folders: set, path: Any):
    value = normalize_folder_path(path)
    folders.add(value)
    parts = value.strip("/").split("/") if value != "/" else []
    current = ""
    for part in parts:
        current += "/" + part
        if current:
            folders.add(current)


def extract_folder_paths(folder_items: Iterable[Dict[str, Any]] = None,
                         reports: Iterable[Dict[str, Any]] = None) -> List[str]:
    """Собирает уникальные пути папок из ответа API /Folders и списка отчётов."""
    folders = {"/"}
    for item in folder_items or []:
        if not isinstance(item, dict):
            continue
        if item.get("Type") not in (None, "", "Folder"):
            continue
        path = item.get("Path") or ""
        name = item.get("Name") or ""
        if path:
            _add_with_ancestors(folders, path)
        elif name:
            _add_with_ancestors(folders, "/" + str(name))
    for report in reports or []:
        if not isinstance(report, dict):
            continue
        path = normalize_folder_path(report.get("Path") or "")
        if path == "/":
            continue
        parts = path.strip("/").split("/")
        if len(parts) > 1:
            _add_with_ancestors(folders, "/" + "/".join(parts[:-1]))
    return sorted(folders)
