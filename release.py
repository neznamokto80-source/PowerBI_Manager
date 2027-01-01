#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Публикация релиза GitHub с вложениями и правило: не больше 5 релизов.

Если релизов больше 5, самые старые удаляются (вместе с тегами).

Пример:
    python release.py --tag v1.3.2 --title "PowerBIManager v1.3.2" \
        --notes CHANGELOG.md --asset dist/PowerBIManager.exe
"""

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

REPO = 'neznamokto80-source/PowerBI_Manager'
MAX_RELEASES = 5
API = 'https://api.github.com'
UPLOAD_API = 'https://uploads.github.com'


def get_token() -> str:
    token = os.environ.get('GITHUB_TOKEN', '').strip()
    if token:
        return token
    try:
        proc = subprocess.run(
            ['git', 'credential', 'fill'],
            input='protocol=https\nhost=github.com\n\n',
            capture_output=True, text=True, timeout=20,
        )
        for line in proc.stdout.splitlines():
            if line.startswith('password='):
                return line.split('=', 1)[1].strip()
    except Exception:
        pass
    return ''


def _request(method: str, url: str, token: str, data=None, headers=None,
             raw: bool = False):
    hdrs = {
        'Authorization': f'Bearer {token}',
        'Accept': 'application/vnd.github+json',
        'User-Agent': 'PowerBIManager-release',
        'X-GitHub-Api-Version': '2022-11-28',
    }
    if headers:
        hdrs.update(headers)
    body = None
    if data is not None:
        if isinstance(data, (bytes, bytearray)):
            body = bytes(data)
        else:
            body = json.dumps(data).encode('utf-8')
            hdrs.setdefault('Content-Type', 'application/json')
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            payload = resp.read()
            if raw:
                return resp.status, payload
            return resp.status, json.loads(payload.decode('utf-8') or 'null')
    except urllib.error.HTTPError as e:
        detail = e.read().decode('utf-8', errors='replace')
        raise RuntimeError(f'GitHub API {method} {url}: {e.code} {detail}') from e


def list_releases(token: str):
    status, data = _request(
        'GET', f'{API}/repos/{REPO}/releases?per_page=100', token
    )
    return data if isinstance(data, list) else []


def find_release_by_tag(token: str, tag: str):
    try:
        status, data = _request(
            'GET', f"{API}/repos/{REPO}/releases/tags/{urllib.parse.quote(tag)}",
            token,
        )
        return data
    except RuntimeError:
        return None


def ensure_release(token: str, tag: str, title: str, notes: str):
    existing = find_release_by_tag(token, tag)
    if existing:
        status, data = _request(
            'PATCH', f"{API}/repos/{REPO}/releases/{existing['id']}", token,
            {'name': title, 'body': notes},
        )
        return data
    status, data = _request(
        'POST', f'{API}/repos/{REPO}/releases', token,
        {'tag_name': tag, 'name': title, 'body': notes},
    )
    return data


def upload_asset(token: str, release: dict, path: str):
    name = os.path.basename(path)
    for asset in release.get('assets') or []:
        if asset.get('name') == name:
            print(f'Ассет уже загружен: {name} ({asset.get("size", 0)} байт)')
            return asset
    with open(path, 'rb') as f:
        content = f.read()
    url = (
        f"{UPLOAD_API}/repos/{REPO}/releases/{release['id']}/assets"
        f"?name={urllib.parse.quote(name)}"
    )
    status, data = _request(
        'POST', url, token, content,
        headers={'Content-Type': 'application/octet-stream'},
    )
    print(f'Загружен ассет: {name} ({len(content)} байт)')
    return data


def prune_releases(token: str, keep: int = MAX_RELEASES):
    releases = list_releases(token)
    releases.sort(key=lambda r: r.get('created_at') or '')
    removed = []
    while len(releases) > keep:
        old = releases.pop(0)
        tag = old.get('tag_name') or ''
        _request('DELETE', f"{API}/repos/{REPO}/releases/{old['id']}", token)
        if tag:
            try:
                _request(
                    'DELETE',
                    f'{API}/repos/{REPO}/git/refs/tags/{urllib.parse.quote(tag)}',
                    token,
                )
            except RuntimeError:
                pass
        removed.append(tag or str(old.get('id')))
    print(f'Релизов осталось: {len(releases)} (удалено: {removed or "нет"})')
    return removed


def read_notes(path: str, tag: str) -> str:
    """Берёт заметки из CHANGELOG.md (раздел с версией) или из файла .md."""
    if not path:
        return ''
    with open(path, 'r', encoding='utf-8') as f:
        text = f.read()
    if not path.lower().endswith('.md') or '## ' not in text:
        return text
    version = tag.lstrip('vV')
    pattern = re.compile(
        r'^##\s*\[?' + re.escape(version) + r'\]?.*?$(.*?)(?=^##\s|\Z)',
        re.MULTILINE | re.DOTALL,
    )
    m = pattern.search(text)
    return m.group(1).strip() if m else text.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tag', default='')
    parser.add_argument('--title', default='')
    parser.add_argument('--notes', default='CHANGELOG.md')
    parser.add_argument('--notes-file', default='')
    parser.add_argument('--asset', action='append', default=[])
    parser.add_argument('--prune-only', action='store_true')
    parser.add_argument('--max', type=int, default=MAX_RELEASES)
    args = parser.parse_args()

    token = get_token()
    if not token:
        print('Не найден токен GitHub (GITHUB_TOKEN или git credential).')
        return 1

    if args.prune_only:
        prune_releases(token, args.max)
        return 0

    if not args.tag:
        print('Укажите --tag (например, v1.3.2).')
        return 1

    if args.notes_file:
        with open(args.notes_file, 'r', encoding='utf-8') as f:
            notes = f.read()
    else:
        notes = read_notes(args.notes, args.tag) if args.notes else ''

    title = args.title or f'PowerBIManager {args.tag}'
    release = ensure_release(token, args.tag, title, notes)
    print(f"Релиз: {release.get('html_url')}")

    for path in args.asset:
        if not os.path.isfile(path):
            print(f'Файл не найден: {path}')
            return 1
        upload_asset(token, release, path)

    prune_releases(token, args.max)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
