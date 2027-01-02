#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
HTTP-запросы с повторами: сетевые ошибки, коды 429 и 5xx.

Пауза растёт в геометрической прогрессии. Заголовок Retry-After учитывается.
Также здесь собраны понятные тексты ошибок и проверка доступности сервера.
"""

import logging
import time

import requests

logger = logging.getLogger(__name__)

RETRY_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
MAX_DELAY_SEC = 30.0

HTTP_ERROR_HINTS = {
    401: "Нужно войти заново: срок действия учётных данных истёк или они неверны.",
    403: "Доступ запрещён: у учётной записи нет нужных прав.",
    404: "Объект не найден на сервере.",
    409: "Такой объект уже существует на сервере.",
    429: "Слишком много запросов. Повторите попытку позже.",
    500: "Внутренняя ошибка сервера. Повторите попытку позже.",
    502: "Ошибка шлюза. Сервер временно недоступен.",
    503: "Сервер временно недоступен. Повторите попытку позже.",
    504: "Сервер не ответил вовремя. Повторите попытку позже.",
}


def friendly_http_error(status_code, detail: str = '', url: str = '') -> str:
    """Понятный текст ошибки HTTP для пользователя."""
    try:
        status = int(status_code)
    except (TypeError, ValueError):
        status = 0
    hint = HTTP_ERROR_HINTS.get(status)
    if hint is None:
        if 500 <= status < 600:
            hint = "Ошибка сервера. Повторите попытку позже."
        elif 400 <= status < 500:
            hint = "Сервер отклонил запрос. Проверьте параметры."
        else:
            hint = "Не удалось выполнить запрос."
    text = f"Ошибка {status}: {hint}"
    detail = str(detail or '').strip().replace('\n', ' ')[:200]
    if detail:
        text += f" Ответ сервера: {detail}"
    if url:
        text += f" ({url})"
    return text


def check_host_available(url: str, timeout: int = 8, session=None):
    """Проверяет доступность сервера до подключения.

    Возвращает (True, текст) или (False, причина).
    Ответ 401/403/405 тоже означает, что сервер доступен.
    """
    requester = session or requests
    try:
        response = requester.head(url, timeout=timeout, allow_redirects=True)
    except requests.exceptions.RequestException as exc:
        return False, f"Сервер недоступен: {exc}"
    if response.status_code >= 500:
        return False, f"Сервер недоступен: код {response.status_code}"
    return True, "Сервер доступен"


def _delay(attempt: int, backoff: float, response=None) -> float:
    if response is not None:
        retry_after = response.headers.get('Retry-After')
        if retry_after:
            try:
                return min(float(retry_after), MAX_DELAY_SEC)
            except (TypeError, ValueError):
                pass
    return min(backoff * (2 ** attempt), MAX_DELAY_SEC)


def request_with_retry(session, method: str, url: str, *, retries: int = 3,
                       backoff: float = 0.5, timeout=30, **kwargs):
    """Выполняет запрос через session.request с повторами.

    Возвращает последний ответ. Исключение requests поднимается после
    последней попытки.
    """
    response = None
    for attempt in range(retries + 1):
        try:
            response = session.request(method, url, timeout=timeout, **kwargs)
        except requests.exceptions.RequestException:
            if attempt >= retries:
                raise
            delay = _delay(attempt, backoff)
            logger.warning("Сеть недоступна (%s %s), повтор через %.1f с (%d/%d)",
                           method, url, delay, attempt + 1, retries)
            time.sleep(delay)
            continue
        if response.status_code not in RETRY_STATUS_CODES or attempt >= retries:
            return response
        delay = _delay(attempt, backoff, response)
        logger.warning("HTTP %s (%s %s), повтор через %.1f с (%d/%d)",
                       response.status_code, method, url, delay, attempt + 1, retries)
        time.sleep(delay)
    return response
