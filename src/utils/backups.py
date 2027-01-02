# -*- coding: utf-8 -*-
"""Резервные копии отчётов PBIRS: настройки имени, журнал и восстановление."""

import logging
import os
import re
from datetime import datetime

from src.utils import database
from src.utils.app_paths import app_data_dir

logger = logging.getLogger(__name__)

BACKUP_JOURNAL_KEY = 'pbirs_backup_journal'
MAX_BACKUP_ENTRIES = 500

DEFAULTS = {
    'backups_enabled': True,
    'backups_dir': '',
    'backups_prefix': '',
    'backups_suffix': '_backup',
    'backups_timestamp': True,
    'backups_keep': 100,
}


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', '_', str(name or ''))
    cleaned = cleaned.strip(' .')
    return cleaned or 'report'


def get_backup_settings(settings_data=None) -> dict:
    data = settings_data
    if data is None:
        try:
            from src.core.settings_manager import SettingsManager
            data = SettingsManager().all()
        except Exception:  # noqa: BLE001
            data = {}
    result = dict(DEFAULTS)
    for key, default in DEFAULTS.items():
        if key in (data or {}):
            result[key] = data[key]
    return result


def get_backup_dir(settings_data=None) -> str:
    cfg = get_backup_settings(settings_data)
    directory = str(cfg.get('backups_dir') or '').strip()
    if not directory:
        directory = os.path.join(app_data_dir(), 'backups', 'pbirs')
    return directory


def is_backups_enabled(settings_data=None) -> bool:
    return bool(get_backup_settings(settings_data).get('backups_enabled', True))


def build_backup_path(report_name: str, settings_data=None, when=None) -> str:
    """Строит путь копии по настройкам: префикс, имя, суффикс, время."""
    cfg = get_backup_settings(settings_data)
    directory = get_backup_dir(settings_data)
    os.makedirs(directory, exist_ok=True)
    stamp = (when or datetime.now()).strftime('%Y%m%d_%H%M%S_%f')[:-3]
    prefix = str(cfg.get('backups_prefix') or '').strip()
    suffix = str(cfg.get('backups_suffix') or '').strip()
    base = f"{prefix}{_safe_filename(report_name)}{suffix}"
    if cfg.get('backups_timestamp', True):
        base = f"{base}_{stamp}"
    path = os.path.join(directory, base + '.pbix')
    counter = 1
    while os.path.exists(path):
        path = os.path.join(directory, f"{base}_{counter}.pbix")
        counter += 1
    return path


def list_backups(limit: int = 500) -> list:
    data = database.load_app_state(BACKUP_JOURNAL_KEY)
    if not isinstance(data, list):
        return []
    result = []
    for item in data:
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        entry['exists'] = os.path.isfile(str(entry.get('path') or ''))
        result.append(entry)
    return result[:int(limit)]


def record_backup(entry: dict) -> dict:
    entry = dict(entry)
    items = [item for item in list_backups() if isinstance(item, dict)]
    items.insert(0, entry)
    database.save_app_state(BACKUP_JOURNAL_KEY, items[:MAX_BACKUP_ENTRIES])
    return entry


def prune_backups(keep: int = 100) -> None:
    """Удаляет старые копии сверх лимита хранения."""
    keep = max(1, int(keep or 1))
    items = [item for item in list_backups() if isinstance(item, dict)]
    for old in items[keep:]:
        path = str(old.get('path') or '')
        if path and os.path.isfile(path):
            try:
                os.remove(path)
            except OSError as exc:
                logger.warning("Не удалось удалить старую копию %s: %s", path, exc)
    database.save_app_state(BACKUP_JOURNAL_KEY, items[:keep])


def download_backup(client, report_id: str, report_type: str, report_name: str,
                    settings_data=None, progress=None) -> str:
    """Скачивает старый .pbix в резервную копию и пишет журнал."""
    path = build_backup_path(report_name, settings_data)
    if progress is not None:
        progress("Резервная копия: скачивание «%s»" % report_name)
    content = client.download_report_content(report_id, report_type)
    with open(path, 'wb') as handle:
        handle.write(content)
    entry = {
        'time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'report_name': str(report_name or ''),
        'report_id': str(report_id or ''),
        'report_type': str(report_type or 'PowerBIReports'),
        'path': path,
        'size': len(content or b''),
    }
    record_backup(entry)
    cfg = get_backup_settings(settings_data)
    try:
        prune_backups(int(cfg.get('backups_keep', 100) or 100))
    except Exception:  # noqa: BLE001
        pass
    return path
