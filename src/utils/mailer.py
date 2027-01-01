#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Отправка писем через SMTP (стандартная библиотека smtplib).
"""

import logging
import smtplib
import socket
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


def resolve_tls_flags(use_tls: bool, use_ssl: bool, port):
    """Возвращает (use_tls, use_ssl). Если включены оба флага (старые настройки),
    режим выбирается по порту: 465 и 8465 — SSL, иначе STARTTLS."""
    if use_ssl and use_tls:
        try:
            ssl_port = int(port) in (465, 8465)
        except (TypeError, ValueError):
            ssl_port = False
        return (not ssl_port), ssl_port
    return use_tls, use_ssl


class EmailError(Exception):
    pass


class EmailSender:
    def __init__(self, config: Dict):
        self.config = config or {}

    @staticmethod
    def _open(host: str, port: int, use_ssl: bool, use_tls: bool):
        if use_ssl:
            return smtplib.SMTP_SSL(host, port, timeout=15)
        server = smtplib.SMTP(host, port, timeout=15)
        if use_tls:
            server.ehlo()
            server.starttls()
            server.ehlo()
        return server

    def _connect(self):
        host = (self.config.get('smtp_host') or '').strip()
        if not host:
            raise EmailError("Не задан SMTP-сервер")
        try:
            port = int(self.config.get('smtp_port') or 587)
        except (TypeError, ValueError):
            port = 587
        username = self.config.get('username') or ''
        password = self.config.get('password') or ''
        use_tls, use_ssl = resolve_tls_flags(
            bool(self.config.get('use_tls')), bool(self.config.get('use_ssl')), port)

        try:
            server = self._open(host, port, use_ssl, use_tls)
        except Exception as e:
            # Режим шифрования не подошёл (SSL на порту STARTTLS и наоборот) —
            # пробуем другой режим. Таймауты не повторяем: порт заблокирован.
            ssl_failed = isinstance(e, (ssl.SSLError, smtplib.SMTPException))
            if not (ssl_failed and (use_ssl or use_tls)):
                raise EmailError(self._connect_error(host, port, e)) from e
            try:
                server = self._open(host, port, not use_ssl, use_ssl)
            except Exception:
                raise EmailError(self._connect_error(host, port, e)) from e

        if username:
            try:
                server.login(username, password)
            except Exception as e:
                try:
                    server.quit()
                except Exception:
                    pass
                raise EmailError(f"Ошибка входа SMTP: {e}") from e
        return server

    @staticmethod
    def _connect_error(host: str, port: int, error) -> str:
        msg = f"Не удалось подключиться к SMTP {host}:{port}: {error}"
        text = str(error).lower()
        blocked = (isinstance(error, (socket.timeout, smtplib.SMTPServerDisconnected))
                   or 'timed out' in text or 'unexpectedly closed' in text)
        if blocked:
            return (msg + ". Порт не отвечает или соединение закрыто: SMTP-порты часто "
                         "блокируют VPN, прокси, антивирус или провайдер.")
        return msg

    def test_connection(self):
        server = self._connect()
        try:
            server.noop()
        finally:
            try:
                server.quit()
            except Exception:
                pass
        return True

    def send(self, subject: str, body_text: str, body_html: Optional[str] = None,
             to: Optional[str] = None):
        recipients = self._parse_recipients(to if to is not None else self.config.get('to', ''))
        if not recipients:
            raise EmailError("Не задан получатель (поле «Кому»)")

        sender_addr = (self.config.get('from') or self.config.get('username') or '').strip()
        if not sender_addr:
            raise EmailError("Не задан адрес отправителя")

        msg = MIMEMultipart('alternative')
        msg['Subject'] = subject
        msg['From'] = sender_addr
        msg['To'] = ', '.join(recipients)
        msg.attach(MIMEText(body_text, 'plain', 'utf-8'))
        if body_html:
            msg.attach(MIMEText(body_html, 'html', 'utf-8'))

        server = self._connect()
        try:
            server.sendmail(sender_addr, recipients, msg.as_string())
        except Exception as e:
            raise EmailError(f"Ошибка отправки письма: {e}") from e
        finally:
            try:
                server.quit()
            except Exception:
                pass
        return True

    @staticmethod
    def _parse_recipients(value) -> List[str]:
        if isinstance(value, list):
            return [v.strip() for v in value if v and v.strip()]
        parts = []
        for chunk in str(value or '').replace(',', ';').split(';'):
            chunk = chunk.strip()
            if chunk:
                parts.append(chunk)
        return parts
