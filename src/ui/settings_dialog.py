#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Окно настроек приложения: левое меню разделов (Общие, Telegram, Email,
Рассылки, История отправок, Папки и логи, Тестовые данные), прокручиваемые
страницы, подсветка ошибок, предпросмотр темы и индикатор несохранённых
изменений.
"""

import logging
import os

from PyQt5.QtCore import QSize, QTime, Qt
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QLineEdit,
    QPushButton, QCheckBox, QComboBox, QTimeEdit, QFileDialog, QMessageBox,
    QTextEdit, QWidget, QSpinBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView, QListWidget, QListWidgetItem,
    QStackedWidget, QScrollArea, QFrame, QShortcut,
)

from src.core.settings_manager import SettingsManager
from src.ui import icons
from src.ui.design import tokens
from src.ui.design.theme import apply_theme, theme_manager
from src.ui.themes import THEMES
from src.ui.telegram_bot_wizard import TelegramBotWizard
from src.ui.widgets.components import PasswordLineEdit
from src.ui.widgets.dialogs import format_error
from src.utils.telegram_client import TelegramClient
from src.utils.mailer import EmailSender, resolve_tls_flags
from src.utils.notifier import build_daily_summary
from src.utils.notify_history import clear_history, load_history
from src.utils import audit, backups, database
from src.utils.app_paths import (
    app_data_dir, default_data_dir, migrate_data, set_data_dir,
)
from src.operations.notify_operations import (
    WEEKDAY_NAMES, describe_schedule, normalize_schedule,
)

logger = logging.getLogger(__name__)

#: Разделы настроек: (заголовок, иконка, описание, метод-построитель).
SECTIONS = (
    ("Общие", "settings",
     "Тема, периодичность опроса и обновления программы.",
     "_create_general_page"),
    ("Telegram", "sources",
     "Канал доставки: бот и чат.",
     "_create_telegram_page"),
    ("Email", "report",
     "Канал доставки: SMTP-сервер и получатели.",
     "_create_email_page"),
    ("Рассылки", "monitor",
     "Что и когда отправлять.",
     "_create_notify_page"),
    ("История отправок", "history",
     "Журнал прошлых отправок: время, канал, статус.",
     "_create_history_page"),
    ("Папки и логи", "folder",
     "Папка данных, отладочные логи и pbi-tools.",
     "_create_paths_page"),
    ("Резервные копии", "copy",
     "Копии отчётов PBIRS: включение, путь, имена файлов и восстановление.",
     "_create_backups_page"),
    ("Журнал операций", "history",
     "Аудит изменений на сервере: кто, что, когда и с каким результатом.",
     "_create_audit_page"),
    ("Диагностика", "copy",
     "Файл для разработчика: версия, система, настройки без секретов и логи.",
     "_create_diagnostics_page"),
    ("Тестовые данные", "test",
     "Демонстрационные данные для проверки окна.",
     "_create_test_data_page"),
)


class SettingsDialog(QDialog):
    def __init__(self, parent=None, settings_manager=None, main_window=None):
        super().__init__(parent)
        self.setWindowTitle("Настройки")
        self.resize(1080, 760)
        self.setMinimumSize(1000, 640)
        self.settings = settings_manager or SettingsManager()
        self.main_window = main_window
        self._theme_id = tokens.normalize_theme_id(
            self.settings.all().get('theme')
        )
        self._original_theme = theme_manager.theme_name
        self._invalid_widgets = []
        self._status_last = {}
        self._initial_state = None
        self._nav_icons = {}

        root = QVBoxLayout(self)

        body = QHBoxLayout()
        self.nav = QListWidget()
        self.nav.setObjectName("settings_nav")
        self.nav.setFixedWidth(200)
        self.nav.setIconSize(QSize(16, 16))
        self.nav.setFocusPolicy(Qt.NoFocus)
        body.addWidget(self.nav)

        right = QVBoxLayout()
        self._desc_label = QLabel("")
        self._desc_label.setObjectName("dialog_hint")
        self._desc_label.setWordWrap(True)
        right.addWidget(self._desc_label)

        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        body.addLayout(right, 1)
        root.addLayout(body, 1)

        self._history_row = -1
        for title, icon_name, description, method in SECTIONS:
            if title == "История отправок":
                self._history_row = self.stack.count()
            self._add_section(title, icon_name, description, getattr(self, method))

        self.nav.currentRowChanged.connect(self._on_section_changed)

        bottom = QHBoxLayout()
        self._dirty_label = QLabel("Есть несохранённые изменения")
        self._dirty_label.setObjectName("dialog_hint")
        self._dirty_label.setVisible(False)
        bottom.addWidget(self._dirty_label)
        bottom.addStretch()
        self._cancel_btn = self._btn("Отмена", style="secondary", slot=self.reject)
        self._save_btn = self._btn("Сохранить", style="primary", slot=self._on_save)
        bottom.addWidget(self._cancel_btn)
        bottom.addWidget(self._save_btn)
        root.addLayout(bottom)

        self._load_values()
        self._connect_dirty_tracking()
        self._restore_section()
        self._initial_state = self._collect()
        self._update_dirty()
        self._update_tg_enabled()
        self._update_em_enabled()
        self._update_sched_enabled()
        self._update_raw_logs_enabled()
        self._update_nav_state()

        self._save_shortcut = QShortcut(QKeySequence.Save, self)
        self._save_shortcut.activated.connect(self._on_save)

    # ---------- Общие элементы ----------

    def _pal(self):
        """Палитра текущей темы (цвета берутся из токенов)."""
        return tokens.palette(self._theme_id)

    def _btn(self, text, style=None, icon=None, slot=None, tooltip=None):
        """Кнопка в стиле дизайн-системы; style: primary, secondary, danger."""
        btn = QPushButton(text)
        if style in ("primary", "secondary", "danger"):
            btn.setObjectName(style)
        if icon:
            pal = self._pal()
            color = pal.accent_text if style == "primary" else pal.text
            btn.setIcon(icons.get_icon(icon, color))
            btn.setIconSize(QSize(16, 16))
        if tooltip:
            btn.setToolTip(tooltip)
        if slot is not None:
            btn.clicked.connect(slot)
        btn.setCursor(Qt.PointingHandCursor)
        return btn

    def _hint(self, text, tooltip=None):
        """Одна строка подсказки серым; подробности — во всплывающей подсказке."""
        label = QLabel(text)
        label.setWordWrap(True)
        label.setObjectName("dialog_hint")
        if tooltip:
            label.setToolTip(tooltip)
        return label

    def _group(self, title):
        """Подзаголовок блока с линией вместо рамки QGroupBox."""
        label = QLabel(title)
        label.setObjectName("group_title")
        return label

    def _form(self):
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(8)
        return form

    def _align_form(self, form):
        """Одинаковая ширина подписей полей слева."""
        for row in range(form.rowCount()):
            item = form.itemAt(row, QFormLayout.LabelRole)
            if item is not None and item.widget() is not None:
                item.widget().setMinimumWidth(150)

    def _pair(self, left_caption, left_widget, right_caption, right_widget):
        """Два коротких поля в одной строке."""
        row = QHBoxLayout()
        row.setSpacing(16)
        for caption, widget in ((left_caption, left_widget),
                                (right_caption, right_widget)):
            col = QVBoxLayout()
            col.setSpacing(4)
            label = QLabel(caption)
            label.setObjectName("dialog_hint")
            col.addWidget(label)
            col.addWidget(widget)
            row.addLayout(col, 1)
        return row

    def _page(self):
        page = QWidget()
        page.setObjectName("settings_page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(10)
        return page, layout

    def _add_section(self, title, icon_name, description, builder):
        item = QListWidgetItem(icons.get_icon(icon_name, self._pal().text_muted), title)
        item.setSizeHint(QSize(0, 38))
        self.nav.addItem(item)
        self._nav_icons[self.nav.count() - 1] = icon_name
        scroll = QScrollArea()
        scroll.setObjectName("settings_scroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(builder())
        self.stack.addWidget(scroll)

    def _on_section_changed(self, row):
        if row < 0:
            return
        self.stack.setCurrentIndex(row)
        if 0 <= row < len(SECTIONS):
            self._desc_label.setText(SECTIONS[row][2])
        if row == getattr(self, '_history_row', -1):
            self._reload_history()

    def _restore_section(self):
        """Открывает раздел, который был открыт в прошлый раз."""
        try:
            row = int(self.settings.all().get('settings_section', 0) or 0)
        except (TypeError, ValueError):
            row = 0
        if not 0 <= row < self.nav.count():
            row = 0
        self.nav.setCurrentRow(row)
        self._on_section_changed(row)

    def _safe_error(self, error):
        """Скрывает токен бота в тексте ошибки."""
        text = str(error)
        token = self._tg_token.text().strip() if hasattr(self, '_tg_token') else ''
        if token and token in text:
            text = text.replace(token, '***')
        return format_error(text)

    def _status_label(self):
        label = QLabel("")
        label.setWordWrap(True)
        label.setMinimumHeight(32)
        return label

    def _set_status(self, label, ok, text):
        """Показывает результат проверки плашкой: зелёной или красной."""
        self._status_last[label] = (ok, text)
        if not text and ok is None:
            label.setText("")
            label.setStyleSheet("")
            return
        pal = self._pal()
        if ok is None:
            fg, bg, border = pal.text_muted, pal.surface_2, pal.border
            prefix = ""
        else:
            prefix = "✓ " if ok else "✗ "
            fg = pal.badge_success_text if ok else pal.badge_danger_text
            bg = pal.badge_success_bg if ok else pal.badge_danger_bg
            border = pal.success if ok else pal.danger
        label.setText(prefix + text)
        label.setStyleSheet(
            f"color: {fg}; background-color: {bg}; "
            f"border: 1px solid {border}; border-radius: 6px; padding: 6px 10px;"
        )

    def _apply_palette(self):
        """Перекрашивает плашки и подсветку после смены темы."""
        for label, (ok, text) in list(self._status_last.items()):
            try:
                self._set_status(label, ok, text)
            except RuntimeError:
                pass
        invalid = list(self._invalid_widgets)
        self._invalid_widgets = []
        for widget in invalid:
            try:
                tips = widget.toolTip()
                self._mark_invalid(widget, message=tips)
            except RuntimeError:
                pass

    def _mark_invalid(self, *widgets, message=''):
        """Подсвечивает поля с ошибкой красной рамкой."""
        color = self._pal().danger
        for widget in widgets:
            widget.setStyleSheet(
                f"border: 1px solid {color}; border-radius: 6px;"
            )
            if message:
                widget.setToolTip(message)
            if widget not in self._invalid_widgets:
                self._invalid_widgets.append(widget)

    def _clear_invalid(self, *args):
        for widget in list(self._invalid_widgets):
            try:
                widget.setStyleSheet('')
                widget.setToolTip('')
            except RuntimeError:
                pass
        self._invalid_widgets = []

    def _show_section_of(self, widget):
        """Переключает левое меню на раздел, где находится поле с ошибкой."""
        for row in range(self.stack.count()):
            if self.stack.widget(row).isAncestorOf(widget):
                self.nav.setCurrentRow(row)
                return

    def _update_nav_state(self, *args):
        """Зелёная точка у Telegram/Email, если канал включён и заполнен."""
        pal = self._pal()
        tg = getattr(self, '_tg_enabled', None)
        em = getattr(self, '_em_enabled', None)
        states = {
            1: bool(tg and tg.isChecked()
                    and self._tg_token.text().strip()
                    and self._tg_chat_id.text().strip()),
            2: bool(em and em.isChecked()
                    and self._em_host.text().strip()
                    and self._em_to.text().strip()),
        }
        for row, enabled in states.items():
            icon_name = self._nav_icons.get(row)
            item = self.nav.item(row)
            if not icon_name or item is None:
                continue
            if enabled:
                item.setIcon(icons.get_icon_with_dot(
                    icon_name, pal.text_muted, pal.success
                ))
                item.setToolTip("Рассылка включена")
            else:
                item.setIcon(icons.get_icon(icon_name, pal.text_muted))
                item.setToolTip("")

    def _preview_theme(self, *args):
        """Показывает выбранную тему сразу в окне настроек."""
        name = self._theme_combo.currentText()
        theme_id = tokens.resolve_theme_id(name)
        if not theme_id:
            return
        self._theme_id = theme_id
        apply_theme(self, name)
        self._apply_palette()
        self._update_nav_state()

    # ---------- Раздел «Общие» ----------

    def _create_general_page(self):
        page, layout = self._page()

        layout.addWidget(self._group("Оформление и мониторинг"))
        theme_combo = QComboBox()
        for name in THEMES.keys():
            theme_combo.addItem(name)
        self._theme_combo = theme_combo
        self._interval_combo = QComboBox()
        self._interval_combo.addItem("15 сек", 15)
        self._interval_combo.addItem("30 сек", 30)
        self._interval_combo.addItem("60 сек", 60)
        layout.addLayout(self._pair(
            "Тема", self._theme_combo,
            "Периодичность опроса", self._interval_combo,
        ))
        self._theme_combo.currentIndexChanged.connect(self._preview_theme)

        layout.addWidget(self._group("Обновление отчётов"))
        self._refresh_popup_cb = QCheckBox(
            "Показывать окно с результатом обновления"
        )
        self._auto_refresh_on_refresh_cb = QCheckBox(
            "Автообновление при запуске обновления отчётов"
        )
        layout.addWidget(self._refresh_popup_cb)
        layout.addWidget(self._auto_refresh_on_refresh_cb)

        layout.addWidget(self._group("Обновления программы"))
        self._update_check_cb = QCheckBox(
            "Проверять новую версию в GitHub-репозитории при запуске"
        )
        self._update_check_cb.setToolTip(
            "Сравнивает версию программы с релизами и тегами репозитория GitHub"
        )
        layout.addWidget(self._update_check_cb)

        layout.addWidget(self._group("Хранилище данных"))
        self._storage_combo = QComboBox()
        self._storage_combo.addItem("База данных SQLite (по умолчанию)", "db")
        self._storage_combo.addItem("Файлы в папке данных", "file")
        self._storage_combo.setToolTip(
            "Где хранить настройки, логи, журналы и историю обновлений. "
            "Файлы: settings.json, logs/powerbi_monitor.log, notify_history.json, "
            "refresh_history.sqlite3."
        )
        storage_label = QLabel("Где хранить данные")
        storage_label.setObjectName("dialog_hint")
        layout.addWidget(storage_label)
        layout.addWidget(self._storage_combo)
        storage_hint = QLabel(
            "По умолчанию всё хранится в powerbimanager.db. При смене хранилища "
            "настройки, логи, журналы и история переносятся автоматически."
        )
        storage_hint.setWordWrap(True)
        storage_hint.setObjectName("dialog_hint")
        layout.addWidget(storage_hint)

        layout.addStretch()
        return page

    # ---------- Раздел «Telegram» ----------

    def _create_telegram_page(self):
        page, layout = self._page()

        layout.addWidget(self._hint(
            "Канал доставки. Что и когда отправлять — в разделе «Рассылки».",
            "Включите рассылку здесь, затем в разделе «Рассылки» выберите "
            "события и расписание отправки.",
        ))

        self._tg_enabled = QCheckBox("Включить рассылку в Telegram")
        layout.addWidget(self._tg_enabled)
        self._tg_state = QLabel("")
        self._tg_state.setObjectName("dialog_hint")
        layout.addWidget(self._tg_state)

        form = self._form()
        self._tg_token = PasswordLineEdit()
        self._tg_token.setPlaceholderText("Токен бота от @BotFather")
        form.addRow("Токен бота:", self._tg_token)

        self._tg_chat_id = QLineEdit()
        self._tg_chat_id.setPlaceholderText("Chat ID (личный чат, группа или канал)")
        form.addRow("Chat ID:", self._tg_chat_id)
        self._align_form(form)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        self._tg_create_btn = self._btn(
            "Создать бота", "secondary", "settings", self._create_bot
        )
        btn_row.addWidget(self._tg_create_btn)
        self._tg_check_btn = self._btn(
            "Проверить бота", "secondary", "check", self._check_bot
        )
        btn_row.addWidget(self._tg_check_btn)
        self._tg_find_btn = self._btn(
            "Определить Chat ID", "secondary", "refresh", self._find_chat_id
        )
        btn_row.addWidget(self._tg_find_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        test_row = QHBoxLayout()
        self._tg_test_btn = self._btn(
            "Отправить тест сейчас", "secondary", "test", self._test_telegram,
            "Отправляет тестовое сообщение сейчас, без сохранения настроек",
        )
        test_row.addWidget(self._tg_test_btn)
        test_row.addStretch()
        layout.addLayout(test_row)

        self._tg_status = self._status_label()
        layout.addWidget(self._tg_status)
        layout.addStretch()
        return page

    def _update_tg_enabled(self, *args):
        """Гасит поля Telegram, пока канал выключен."""
        enabled = self._tg_enabled.isChecked()
        self._tg_state.setText(
            "Рассылка включена" if enabled else "Рассылка выключена"
        )
        for widget in (self._tg_token, self._tg_chat_id, self._tg_create_btn,
                       self._tg_check_btn, self._tg_find_btn, self._tg_test_btn):
            widget.setEnabled(enabled)
        self._update_nav_state()

    def _tg_invalid_fields(self):
        """Возвращает незаполненные поля Telegram (для подсветки)."""
        missing = []
        if not self._tg_token.text().strip():
            missing.append(self._tg_token.edit)
        if not self._tg_chat_id.text().strip():
            missing.append(self._tg_chat_id)
        return missing

    def _create_bot(self):
        wizard = TelegramBotWizard(
            self,
            token=self._tg_token.text().strip(),
            chat_id=self._tg_chat_id.text().strip(),
        )
        if wizard.exec() == QDialog.Accepted:
            self._tg_token.setText(wizard.get_token())
            if wizard.get_chat_id():
                self._tg_chat_id.setText(wizard.get_chat_id())
            self._tg_enabled.setChecked(True)
            self._set_status(self._tg_status, True, "Данные бота заполнены")

    def _check_bot(self):
        self._clear_invalid()
        token = self._tg_token.text().strip()
        if not token:
            self._mark_invalid(self._tg_token.edit, message="Введите токен бота")
            self._set_status(self._tg_status, False, "Введите токен бота.")
            return
        try:
            me = TelegramClient(token).get_me()
            username = me.get('username', '')
            self._set_status(self._tg_status, True, f"Бот найден: @{username}")
        except Exception as e:
            self._set_status(self._tg_status, False, self._safe_error(e))

    def _find_chat_id(self):
        self._clear_invalid()
        token = self._tg_token.text().strip()
        if not token:
            self._mark_invalid(self._tg_token.edit, message="Введите токен бота")
            self._set_status(self._tg_status, False, "Введите токен бота.")
            return
        try:
            found = TelegramClient(token).find_chat()
            if found:
                chat_id, title = found
                self._tg_chat_id.setText(chat_id)
                self._set_status(
                    self._tg_status, True,
                    f"Найден чат: {title or chat_id} (Chat ID: {chat_id})",
                )
            else:
                self._set_status(
                    self._tg_status, False,
                    "Chat ID не найден. Напишите боту сообщение и нажмите ещё раз.",
                )
        except Exception as e:
            self._set_status(self._tg_status, False, self._safe_error(e))

    def _test_telegram(self):
        self._clear_invalid()
        missing = self._tg_invalid_fields()
        if missing:
            message = (
                "Введите токен и Chat ID."
                if len(missing) > 1 else
                ("Введите токен бота." if missing[0] is self._tg_token.edit
                 else "Введите Chat ID.")
            )
            self._mark_invalid(*missing, message=message)
            self._set_status(self._tg_status, False, message)
            return
        try:
            TelegramClient(self._tg_token.text().strip()).send_message(
                self._tg_chat_id.text().strip(),
                "Тестовое сообщение от PowerBIManager",
            )
            self._set_status(self._tg_status, True, "Тестовое сообщение отправлено")
        except Exception as e:
            self._set_status(self._tg_status, False, self._safe_error(e))

    # ---------- Раздел «Email» ----------

    def _create_email_page(self):
        page, layout = self._page()

        layout.addWidget(self._hint(
            "Канал доставки. Что и когда отправлять — в разделе «Рассылки».",
            "Включите рассылку здесь, затем в разделе «Рассылки» выберите "
            "события и расписание отправки.",
        ))

        self._em_enabled = QCheckBox("Включить рассылку на Email")
        layout.addWidget(self._em_enabled)
        self._em_state = QLabel("")
        self._em_state.setObjectName("dialog_hint")
        layout.addWidget(self._em_state)

        self._em_host = QLineEdit()
        self._em_host.setPlaceholderText("smtp.example.com")
        self._em_port = QLineEdit()
        self._em_port.setPlaceholderText("587")
        layout.addLayout(self._pair(
            "SMTP-сервер", self._em_host,
            "Порт", self._em_port,
        ))

        form = self._form()
        flags_row = QVBoxLayout()
        self._em_tls = QCheckBox("STARTTLS (обычно порт 587)")
        self._em_ssl = QCheckBox("SSL (обычно порт 465)")
        flags_row.addWidget(self._em_tls)
        flags_row.addWidget(self._em_ssl)
        # Режимы шифрования взаимоисключающие: SSL на порту 587 даёт ошибку WRONG_VERSION_NUMBER.
        self._em_tls.toggled.connect(self._on_em_tls_toggled)
        self._em_ssl.toggled.connect(self._on_em_ssl_toggled)
        form.addRow("Шифрование:", flags_row)

        self._em_username = QLineEdit()
        self._em_username.setPlaceholderText("Логин (часто совпадает с адресом)")
        form.addRow("Логин:", self._em_username)

        self._em_password = PasswordLineEdit()
        form.addRow("Пароль:", self._em_password)

        self._em_from = QLineEdit()
        self._em_from.setPlaceholderText("Адрес отправителя")
        form.addRow("От кого:", self._em_from)

        self._em_to = QLineEdit()
        self._em_to.setPlaceholderText("Адреса получателей через ;")
        form.addRow("Кому:", self._em_to)

        self._em_prefix = QLineEdit()
        self._em_prefix.setPlaceholderText("[Power BI Monitor]")
        form.addRow("Тема (префикс):", self._em_prefix)
        self._align_form(form)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        self._em_check_btn = self._btn(
            "Проверить подключение", "secondary", "check", self._check_email
        )
        btn_row.addWidget(self._em_check_btn)
        self._em_test_btn = self._btn(
            "Отправить тест сейчас", "secondary", "test", self._test_email,
            "Отправляет тестовое письмо сейчас, без сохранения настроек",
        )
        btn_row.addWidget(self._em_test_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        self._em_status = self._status_label()
        layout.addWidget(self._em_status)
        layout.addStretch()
        return page

    def _update_em_enabled(self, *args):
        """Гасит поля Email, пока канал выключен."""
        enabled = self._em_enabled.isChecked()
        self._em_state.setText(
            "Рассылка включена" if enabled else "Рассылка выключена"
        )
        for widget in (self._em_host, self._em_port, self._em_tls, self._em_ssl,
                       self._em_username, self._em_password, self._em_from,
                       self._em_to, self._em_prefix, self._em_check_btn,
                       self._em_test_btn):
            widget.setEnabled(enabled)
        self._update_nav_state()

    def _on_em_tls_toggled(self, checked):
        if checked:
            self._em_ssl.setChecked(False)

    def _on_em_ssl_toggled(self, checked):
        if checked:
            self._em_tls.setChecked(False)

    def _email_config_from_ui(self):
        try:
            port = int(self._em_port.text().strip() or 587)
        except ValueError:
            port = 587
        return {
            "enabled": self._em_enabled.isChecked(),
            "smtp_host": self._em_host.text().strip(),
            "smtp_port": port,
            "use_tls": self._em_tls.isChecked(),
            "use_ssl": self._em_ssl.isChecked(),
            "username": self._em_username.text().strip(),
            "password": self._em_password.text(),
            "from": self._em_from.text().strip(),
            "to": self._em_to.text().strip(),
            "subject_prefix": self._em_prefix.text().strip() or "[Power BI Monitor]",
        }

    def _valid_port(self):
        text = self._em_port.text().strip()
        if not text:
            return True
        try:
            port = int(text)
        except ValueError:
            return False
        return 1 <= port <= 65535

    def _check_email(self):
        self._clear_invalid()
        cfg = self._email_config_from_ui()
        if not cfg["smtp_host"]:
            self._mark_invalid(self._em_host, message="Введите SMTP-сервер")
            self._set_status(self._em_status, False, "Введите SMTP-сервер.")
            return
        if not self._valid_port():
            self._mark_invalid(self._em_port, message="Порт — число от 1 до 65535")
            self._set_status(self._em_status, False, "Порт — число от 1 до 65535.")
            return
        try:
            EmailSender(cfg).test_connection()
            self._set_status(self._em_status, True, "Подключение к SMTP успешно")
        except Exception as e:
            self._set_status(self._em_status, False, format_error(e))

    def _test_email(self):
        self._clear_invalid()
        cfg = self._email_config_from_ui()
        invalid = []
        if not cfg["smtp_host"]:
            invalid.append(self._em_host)
        if not cfg["to"]:
            invalid.append(self._em_to)
        if invalid:
            self._mark_invalid(*invalid, message="Заполните поле")
            self._set_status(
                self._em_status, False, "Введите SMTP-сервер и получателя."
            )
            return
        if not self._valid_port():
            self._mark_invalid(self._em_port, message="Порт — число от 1 до 65535")
            self._set_status(self._em_status, False, "Порт — число от 1 до 65535.")
            return
        try:
            EmailSender(cfg).send(
                f"{cfg['subject_prefix']} Тестовое письмо",
                "Это тестовое письмо от приложения PowerBIManager."
            )
            self._set_status(self._em_status, True, "Тестовое письмо отправлено")
        except Exception as e:
            self._set_status(self._em_status, False, format_error(e))

    # ---------- Раздел «Рассылки» ----------

    def _create_notify_page(self):
        page, layout = self._page()

        layout.addWidget(self._hint(
            "Куда и когда отправлять. Каналы включаются в разделах Telegram и Email.",
        ))

        form = self._form()
        self._notify_channel = QComboBox()
        self._notify_channel.addItem("Telegram", "telegram")
        self._notify_channel.addItem("Email", "email")
        self._notify_channel.addItem("Telegram и Email", "both")
        form.addRow("Куда отправлять:", self._notify_channel)
        self._align_form(form)
        layout.addLayout(form)

        layout.addWidget(self._group("События (сообщение отправляется сразу)"))
        self._notify_errors = QCheckBox("Сбой обновления (ошибка обновления датасета или отчёта)")
        layout.addWidget(self._notify_errors)
        self._notify_refresh = QCheckBox("Обновление завершено (успешное обновление)")
        layout.addWidget(self._notify_refresh)
        self._notify_finish = QCheckBox("Остановка мониторинга (итоговая сводка)")
        layout.addWidget(self._notify_finish)
        self._notify_all_statuses = QCheckBox(
            "Добавлять в сводку статусы всех объектов"
        )
        self._notify_all_statuses.setToolTip(
            "В сводку добавится список всех объектов: статус, время обновления, "
            "время работы. Сбои с причиной ошибки попадают в сводку всегда."
        )
        layout.addWidget(self._notify_all_statuses)

        layout.addWidget(self._group("Периодическая отправка сводки (расписание)"))
        self._sched_enabled = QCheckBox("Включить периодическую отправку")
        layout.addWidget(self._sched_enabled)

        row = QHBoxLayout()
        self._sched_freq_label = QLabel("Периодичность:")
        row.addWidget(self._sched_freq_label)
        self._sched_freq = QComboBox()
        self._sched_freq.addItem("Каждые N минут", "minutes")
        self._sched_freq.addItem("Каждые N часов", "hours")
        self._sched_freq.addItem("Ежедневно", "daily")
        self._sched_freq.addItem("Еженедельно", "weekly")
        self._sched_freq.addItem("Ежемесячно", "monthly")
        row.addWidget(self._sched_freq)
        self._sched_interval_label = QLabel("N:")
        row.addWidget(self._sched_interval_label)
        self._sched_interval = QSpinBox()
        self._sched_interval.setRange(1, 1440)
        self._sched_interval.setValue(1)
        row.addWidget(self._sched_interval)
        self._sched_time_label = QLabel("Время:")
        row.addWidget(self._sched_time_label)
        self._sched_time = QTimeEdit()
        self._sched_time.setDisplayFormat("HH:mm")
        row.addWidget(self._sched_time)
        row.addStretch()
        layout.addLayout(row)

        self._sched_days_widget = QWidget()
        days_layout = QHBoxLayout(self._sched_days_widget)
        days_layout.setContentsMargins(0, 0, 0, 0)
        days_layout.addWidget(QLabel("Дни недели:"))
        self._sched_day_checks = {}
        for i, name in enumerate(WEEKDAY_NAMES):
            cb = QCheckBox(name)
            self._sched_day_checks[i] = cb
            days_layout.addWidget(cb)
        days_layout.addStretch()
        layout.addWidget(self._sched_days_widget)

        self._sched_dom_widget = QWidget()
        dom_layout = QHBoxLayout(self._sched_dom_widget)
        dom_layout.setContentsMargins(0, 0, 0, 0)
        dom_layout.addWidget(QLabel("День месяца:"))
        self._sched_dom = QSpinBox()
        self._sched_dom.setRange(1, 31)
        dom_layout.addWidget(self._sched_dom)
        dom_layout.addStretch()
        layout.addWidget(self._sched_dom_widget)

        self._sched_desc = QLabel("—")
        self._sched_desc.setObjectName("dialog_hint")
        layout.addWidget(self._sched_desc)

        self._sched_freq.currentIndexChanged.connect(self._update_schedule_ui)
        self._sched_interval.valueChanged.connect(self._update_schedule_ui)
        self._sched_time.timeChanged.connect(self._update_schedule_ui)
        self._sched_dom.valueChanged.connect(self._update_schedule_ui)
        for cb in self._sched_day_checks.values():
            cb.toggled.connect(self._update_schedule_ui)
        self._sched_enabled.toggled.connect(self._update_sched_enabled)

        send_row = QHBoxLayout()
        send_row.addWidget(self._btn(
            "Отправить сводку сейчас", "secondary", "play",
            self._send_now, "Работает сразу, без сохранения настроек",
        ))
        send_row.addStretch()
        layout.addLayout(send_row)

        layout.addWidget(self._hint("Предпросмотр сводки:"))
        self._preview = QTextEdit()
        self._preview.setReadOnly(True)
        self._preview.setMaximumHeight(140)
        layout.addWidget(self._preview)
        layout.addStretch()
        return page

    def _update_sched_enabled(self, *args):
        """Гасит поля расписания, пока периодическая отправка выключена."""
        enabled = self._sched_enabled.isChecked()
        for widget in (self._sched_freq_label, self._sched_freq,
                       self._sched_interval_label, self._sched_interval,
                       self._sched_time_label, self._sched_time,
                       self._sched_days_widget, self._sched_dom_widget,
                       self._sched_desc):
            widget.setEnabled(enabled)
        for cb in self._sched_day_checks.values():
            cb.setEnabled(enabled)

    def _schedule_from_ui(self):
        """Возвращает расписание из элементов управления."""
        freq = self._sched_freq.currentData() or 'daily'
        days = [i for i, cb in self._sched_day_checks.items() if cb.isChecked()]
        return normalize_schedule({
            'freq': freq,
            'interval': self._sched_interval.value(),
            'time': self._sched_time.time().toString('HH:mm'),
            'days': days,
            'day_of_month': self._sched_dom.value(),
        })

    def _update_schedule_ui(self, *args):
        """Показывает поля, нужные для выбранной периодичности."""
        if not hasattr(self, '_sched_freq'):
            return
        freq = self._sched_freq.currentData() or 'daily'
        show_interval = freq in ('minutes', 'hours')
        show_time = freq in ('daily', 'weekly', 'monthly')
        self._sched_interval_label.setVisible(show_interval)
        self._sched_interval.setVisible(show_interval)
        self._sched_time_label.setVisible(show_time)
        self._sched_time.setVisible(show_time)
        self._sched_interval.setMaximum(1440 if freq == 'minutes' else 24)
        self._sched_days_widget.setVisible(freq == 'weekly')
        self._sched_dom_widget.setVisible(freq == 'monthly')
        self._sched_desc.setText("Отправка: " + describe_schedule(self._schedule_from_ui()))

    def _send_now(self):
        if not self._save(close=False):
            return
        handler = getattr(self.main_window, 'notify_operations', None)
        if handler is None:
            QMessageBox.information(self, "Рассылка", "Отправка недоступна.")
            return
        results = handler.send_summary_now(kind='Ручная отправка')
        self._reload_history()
        lines = []
        for ch, (ok, msg) in (results or {}).items():
            mark = '✓' if ok else '✗'
            lines.append(f"{mark} {ch}: {msg}")
        QMessageBox.information(self, "Рассылка", "\n".join(lines) or "Нет каналов для отправки.")

    # ---------- Раздел «История отправок» ----------

    def _create_history_page(self):
        page, layout = self._page()

        layout.addWidget(self._hint(
            "Журнал отправок: когда, куда и с каким статусом уходили сообщения.",
            "Типы: «По расписанию», «Ручная отправка», «Остановка "
            "мониторинга», «Событие: …». Журнал хранится в базе данных "
            "SQLite в папке данных.",
        ))

        hist_header = QHBoxLayout()
        hist_header.addWidget(self._btn("Обновить", "secondary", "refresh", self._reload_history))
        hist_header.addWidget(self._btn("Очистить", "secondary", "trash", self._clear_history))
        hist_header.addStretch()
        layout.addLayout(hist_header)

        self._history_table = QTableWidget(0, 4)
        self._history_table.setHorizontalHeaderLabels(["Время", "Тип", "Канал", "Статус"])
        self._history_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._history_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._history_table.verticalHeader().setVisible(False)
        hist_table_header = self._history_table.horizontalHeader()
        hist_table_header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hist_table_header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hist_table_header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hist_table_header.setSectionResizeMode(3, QHeaderView.Stretch)
        layout.addWidget(self._history_table)
        return page

    def _reload_history(self):
        """Заполняет таблицу истории отправок из базы данных."""
        if not hasattr(self, '_history_table'):
            return
        entries = load_history()
        table = self._history_table
        table.setRowCount(len(entries))
        channels = {'telegram': 'Telegram', 'email': 'Email'}
        for row, entry in enumerate(entries):
            ok = bool(entry.get('ok'))
            status = str(entry.get('status', '') or '')
            values = [
                str(entry.get('time', '') or ''),
                str(entry.get('kind', '') or ''),
                channels.get(str(entry.get('channel', '')), str(entry.get('channel', ''))),
                ('✓ ' if ok else '✗ ') + (status or ('отправлено' if ok else 'ошибка')),
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                table.setItem(row, col, item)

    def _clear_history(self):
        """Очищает историю отправок после подтверждения."""
        if not load_history():
            return
        answer = QMessageBox.question(
            self, "История отправок", "Удалить все записи истории?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if answer != QMessageBox.Yes:
            return
        clear_history()
        self._reload_history()

    # ---------- Раздел «Папки и логи» ----------

    def _create_paths_page(self):
        page, layout = self._page()

        layout.addWidget(self._group("Папка данных"))
        self._data_dir_edit = QLineEdit()
        self._data_dir_edit.setReadOnly(True)
        layout.addWidget(self._data_dir_edit)
        data_row = QHBoxLayout()
        data_row.addWidget(self._btn("Изменить…", "secondary", "folder", self._browse_data_dir))
        data_row.addWidget(self._btn("По умолчанию", "secondary", None, self._reset_data_dir))
        data_row.addStretch()
        layout.addLayout(data_row)
        layout.addWidget(self._hint(
            "Применяется после перезапуска; база данных копируется в новую папку.",
            "Здесь хранится база SQLite с настройками, логами, журналами и историей. "
            "По умолчанию — %APPDATA%\\PowerBIManager.",
        ))

        layout.addWidget(self._group("Журнал логов"))
        logs_row = QHBoxLayout()
        logs_row.addWidget(self._btn(
            "Очистить логи", "secondary", "trash",
            self._clear_logs_from_settings,
        ))
        logs_row.addWidget(self._btn(
            "Открыть папку данных", "secondary", "folder",
            self._open_data_folder,
        ))
        logs_row.addStretch()
        layout.addLayout(logs_row)
        layout.addWidget(self._hint(
            "Очищает журнал в выбранном хранилище (база или файл).",
            "Кнопка «Открыть папку данных» открывает папку с базой и файлами журналов.",
        ))

        layout.addWidget(self._group("Отладочные логи"))
        self._raw_logs_cb = QCheckBox("Сохранять отладочные логи API")
        layout.addWidget(self._raw_logs_cb)
        path_row = QHBoxLayout()
        path_row.addWidget(QLabel("Каталог:"))
        self._raw_logs_path_edit = QLineEdit()
        self._raw_logs_path_edit.setPlaceholderText("debug")
        path_row.addWidget(self._raw_logs_path_edit, 1)
        self._raw_logs_browse_btn = self._btn(
            "Обзор…", "secondary", "folder", self._browse_raw_logs_path
        )
        path_row.addWidget(self._raw_logs_browse_btn)
        layout.addLayout(path_row)

        layout.addWidget(self._group("Конвертация PBIX → PBIT (pbi-tools)"))
        pbit_row = QHBoxLayout()
        pbit_row.addWidget(QLabel("pbi-tools.exe:"))
        self._pbi_tools_path_edit = QLineEdit()
        self._pbi_tools_path_edit.setPlaceholderText(
            "Путь к pbi-tools.exe (если пусто — поиск в PATH)"
        )
        pbit_row.addWidget(self._pbi_tools_path_edit, 1)
        pbit_row.addWidget(self._btn("Обзор…", "secondary", "folder", self._browse_pbi_tools_path))
        layout.addLayout(pbit_row)
        layout.addWidget(self._hint(
            "Нужны pbi-tools (Desktop Edition) и Power BI Desktop.",
            "Шаблон .pbit не содержит данных; при открытии Desktop попросит "
            "параметры и выполнит обновление.",
        ))

        layout.addStretch()
        return page

    def _browse_data_dir(self):
        """Выбор новой папки данных."""
        start_dir = self._data_dir_edit.text().strip() or app_data_dir()
        directory = QFileDialog.getExistingDirectory(self, "Папка данных", start_dir)
        if directory:
            self._data_dir_edit.setText(os.path.normpath(directory))

    def _reset_data_dir(self):
        """Возврат папки данных по умолчанию."""
        self._data_dir_edit.setText(os.path.normpath(default_data_dir()))

    def _browse_pbi_tools_path(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Файл pbi-tools", "",
            "pbi-tools (pbi-tools.exe pbi-tools.core.exe);;Все файлы (*)"
        )
        if file_path:
            self._pbi_tools_path_edit.setText(file_path)

    def _browse_raw_logs_path(self):
        directory = QFileDialog.getExistingDirectory(self, "Каталог для отладочных логов")
        if directory:
            self._raw_logs_path_edit.setText(directory)

    def _clear_logs_from_settings(self):
        """Очищает журнал логов из настроек."""
        answer = QMessageBox.question(
            self, "Очистить логи", "Удалить все записи журнала логов?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        if self.main_window is not None and hasattr(self.main_window, 'clear_logs'):
            self.main_window.clear_logs()
        else:
            from src.utils import database
            database.clear_logs()

    def _open_data_folder(self):
        """Открывает папку данных в проводнике."""
        if self.main_window is not None and hasattr(self.main_window, 'open_logs_folder'):
            self.main_window.open_logs_folder()
            return
        from PyQt5.QtCore import QUrl
        from PyQt5.QtGui import QDesktopServices
        folder = app_data_dir()
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    # ---------- Раздел «Резервные копии» ----------

    def _create_backups_page(self):
        page, layout = self._page()
        layout.addWidget(self._hint(
            "Резервная копия создаётся перед заменой отчёта .pbix. "
            "Копии хранятся в отдельной папке с журналом.",
            "Отключите создание копий или измените путь и шаблон имени ниже. "
            "Старые копии сверх лимита удаляются.",
        ))
        layout.addWidget(self._group("Создание и хранение"))
        self._backup_enabled_cb = QCheckBox(
            "Создавать резервные копии перед заменой отчёта"
        )
        layout.addWidget(self._backup_enabled_cb)
        dir_row = QHBoxLayout()
        dir_row.addWidget(QLabel("Папка хранения:"))
        self._backup_dir_edit = QLineEdit()
        self._backup_dir_edit.setPlaceholderText(
            "По умолчанию: папка данных / backups / pbirs"
        )
        dir_row.addWidget(self._backup_dir_edit, 1)
        self._backup_dir_browse_btn = self._btn(
            "Обзор…", "secondary", "folder", self._browse_backup_dir
        )
        dir_row.addWidget(self._backup_dir_browse_btn)
        layout.addLayout(dir_row)
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("Префикс имени:"))
        self._backup_prefix_edit = QLineEdit()
        self._backup_prefix_edit.setPlaceholderText("например, old_")
        name_row.addWidget(self._backup_prefix_edit)
        name_row.addWidget(QLabel("Суффикс имени:"))
        self._backup_suffix_edit = QLineEdit()
        self._backup_suffix_edit.setPlaceholderText("_backup")
        name_row.addWidget(self._backup_suffix_edit)
        layout.addLayout(name_row)
        keep_row = QHBoxLayout()
        self._backup_timestamp_cb = QCheckBox("Добавлять дату и время в имя файла")
        keep_row.addWidget(self._backup_timestamp_cb)
        keep_row.addStretch()
        keep_row.addWidget(QLabel("Хранить копий:"))
        self._backup_keep_spin = QSpinBox()
        self._backup_keep_spin.setRange(1, 1000)
        self._backup_keep_spin.setValue(100)
        keep_row.addWidget(self._backup_keep_spin)
        layout.addLayout(keep_row)

        layout.addWidget(self._group("Журнал копий"))
        self._backups_table = QTableWidget(0, 4)
        self._backups_table.setHorizontalHeaderLabels(
            ["Время", "Отчёт", "Размер, КБ", "Файл"]
        )
        self._backups_table.setSelectionBehavior(QTableWidget.SelectRows)
        self._backups_table.setSelectionMode(QTableWidget.SingleSelection)
        self._backups_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._backups_table.verticalHeader().setVisible(False)
        self._backups_table.horizontalHeader().setStretchLastSection(True)
        self._backups_table.setMinimumHeight(160)
        layout.addWidget(self._backups_table)
        row = QHBoxLayout()
        row.addWidget(self._btn(
            "Восстановить из копии", "primary", "refresh",
            self._restore_selected_backup,
        ))
        row.addWidget(self._btn(
            "Обновить журнал", "secondary", None, self._reload_backups,
        ))
        row.addWidget(self._btn(
            "Открыть папку копий", "secondary", "folder", self._open_backups_folder,
        ))
        row.addStretch()
        layout.addLayout(row)
        layout.addStretch()
        return page

    def _browse_backup_dir(self):
        start_dir = self._backup_dir_edit.text().strip() or backups.get_backup_dir()
        directory = QFileDialog.getExistingDirectory(self, "Папка резервных копий", start_dir)
        if directory:
            self._backup_dir_edit.setText(os.path.normpath(directory))

    def _reload_backups(self):
        entries = backups.list_backups()
        self._backups_table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            size_kb = round(float(entry.get('size') or 0) / 1024.0, 1)
            values = [
                str(entry.get('time') or ''),
                str(entry.get('report_name') or ''),
                str(size_kb),
                str(entry.get('path') or ''),
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                self._backups_table.setItem(row, col, item)
            self._backups_table.item(row, 0).setData(Qt.UserRole, entry)

    def _restore_selected_backup(self):
        row = self._backups_table.currentRow()
        if row < 0 or row >= self._backups_table.rowCount():
            QMessageBox.information(self, "Восстановление из копии",
                                    "Выберите запись в журнале копий.")
            return
        item = self._backups_table.item(row, 0)
        entry = item.data(Qt.UserRole) if item is not None else None
        if not isinstance(entry, dict):
            return
        if self.main_window is None or not hasattr(self.main_window, 'restore_pbirs_backup'):
            QMessageBox.information(self, "Восстановление из копии",
                                    "Восстановление доступно из главного окна.")
            return
        self.main_window.restore_pbirs_backup(entry)

    def _open_backups_folder(self):
        from PyQt5.QtCore import QUrl
        from PyQt5.QtGui import QDesktopServices
        folder = self._backup_dir_edit.text().strip() or backups.get_backup_dir()
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    # ---------- Раздел «Журнал операций» ----------

    def _create_audit_page(self):
        page, layout = self._page()
        layout.addWidget(self._hint(
            "Журнал хранит операции с сервером PBIRS: загрузку, замену, "
            "переименование, перенос, удаление и восстановление. В записи есть "
            "пользователь, действие, объект, время и результат.",
            "Журнал общий для всех действий с сервером и хранится в выбранном "
            "хранилище данных.",
        ))
        self._audit_table = QTableWidget(0, 6)
        self._audit_table.setHorizontalHeaderLabels(
            ["Время", "Пользователь", "Действие", "Объект", "Результат", "Детали"]
        )
        self._audit_table.setSelectionBehavior(QTableWidget.SelectRows)
        self._audit_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._audit_table.verticalHeader().setVisible(False)
        self._audit_table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self._audit_table, 1)
        row = QHBoxLayout()
        row.addWidget(self._btn(
            "Обновить журнал", "secondary", None, self._reload_audit,
        ))
        row.addWidget(self._btn(
            "Очистить журнал", "secondary", "trash", self._clear_audit,
        ))
        row.addStretch()
        layout.addLayout(row)
        return page

    def _reload_audit(self):
        entries = audit.list_operations()
        self._audit_table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            values = [
                entry.get('time', ''), entry.get('user', ''),
                entry.get('action', ''), entry.get('target', ''),
                entry.get('result', ''), entry.get('details', ''),
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(str(text))
                item.setToolTip(str(text))
                self._audit_table.setItem(row, col, item)

    def _clear_audit(self):
        answer = QMessageBox.question(
            self, "Журнал операций", "Удалить все записи журнала операций?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer == QMessageBox.Yes:
            audit.clear_operations()
            self._reload_audit()

    # ---------- Раздел «Диагностика» ----------

    def _create_diagnostics_page(self):
        page, layout = self._page()
        layout.addWidget(self._hint(
            "Диагностический файл нужен для отправки разработчику при ошибке. "
            "Он содержит версию программы, ОС, папку данных, настройки без "
            "секретов и последние строки журнала.",
            "Пароли и токены маскируются. Файл сохраняется в выбранное место "
            "через диалог сохранения.",
        ))
        layout.addWidget(self._group("Содержимое файла"))
        self._diag_logs_cb = QCheckBox("Добавлять последние строки журнала логов")
        self._diag_logs_cb.toggled.connect(self._update_diag_fields)
        layout.addWidget(self._diag_logs_cb)
        lines_row = QHBoxLayout()
        lines_row.addWidget(QLabel("Сколько строк журнала:"))
        self._diag_lines_spin = QSpinBox()
        self._diag_lines_spin.setRange(20, 1000)
        self._diag_lines_spin.setSingleStep(20)
        self._diag_lines_spin.setSuffix(" строк")
        lines_row.addWidget(self._diag_lines_spin)
        lines_row.addStretch()
        layout.addLayout(lines_row)
        layout.addWidget(self._hint(
            "Настройки в файл включаются всегда, без паролей и токенов."
        ))
        layout.addWidget(self._group("Экспорт"))
        export_row = QHBoxLayout()
        export_row.addWidget(self._btn(
            "Сохранить диагностический файл…", "primary", "copy",
            self._export_diagnostics_from_settings,
        ))
        export_row.addStretch()
        layout.addLayout(export_row)
        layout.addStretch()
        return page

    def _update_diag_fields(self, *args):
        self._diag_lines_spin.setEnabled(self._diag_logs_cb.isChecked())

    def _export_diagnostics_from_settings(self):
        """Сохраняет текущие настройки и создаёт диагностический файл."""
        if not self._save(close=False):
            return
        if self.main_window is not None and hasattr(self.main_window, 'export_diagnostics'):
            self.main_window.export_diagnostics()
        else:
            QMessageBox.information(
                self, "Диагностика", "Экспорт доступен из главного окна."
            )

    # ---------- Раздел «Тестовые данные» ----------

    def _create_test_data_page(self):
        page, layout = self._page()

        layout.addWidget(self._hint(
            "Создаёт тестовые данные с текущим временем и заполняет ими окно. "
            "Работает сразу, без сохранения.",
            "Тестовые данные заполняют окно без подключения к Power BI и PBIRS. "
            "Работает в обоих режимах: облако и сервер.",
        ))
        demo_row = QHBoxLayout()
        demo_row.addWidget(self._btn(
            "Перегенерировать тестовые данные сейчас", "secondary", "test",
            self._regenerate_test_data,
        ))
        demo_row.addStretch()
        layout.addLayout(demo_row)
        layout.addStretch()
        return page

    def _regenerate_test_data(self):
        """Создаёт тестовые данные заново и загружает их в окно."""
        main_window = self.main_window
        if main_window is None or not hasattr(main_window, 'load_test_data'):
            QMessageBox.information(self, "Тестовые данные", "Перегенерация недоступна.")
            return
        main_window.load_test_data()
        self._refresh_preview()

    # ---------- Загрузка/сохранение ----------

    def _load_values(self):
        self._data_dir_edit.setText(os.path.normpath(app_data_dir()))
        data = self.settings.all()
        theme = data.get('theme')
        if theme and theme in THEMES:
            idx = self._theme_combo.findText(theme)
            if idx >= 0:
                self._theme_combo.setCurrentIndex(idx)
        self._raw_logs_cb.setChecked(bool(data.get('raw_logs_enabled')))
        self._raw_logs_path_edit.setText(data.get('raw_logs_path') or 'debug')
        self._pbi_tools_path_edit.setText(data.get('pbi_tools_path') or '')

        interval = data.get('monitor_interval_sec', 30)
        idx = self._interval_combo.findData(interval)
        self._interval_combo.setCurrentIndex(idx if idx >= 0 else 1)

        self._refresh_popup_cb.setChecked(
            bool(data.get('refresh_result_popup_enabled', True))
        )
        self._auto_refresh_on_refresh_cb.setChecked(
            bool(data.get('auto_refresh_on_refresh_enabled', True))
        )
        self._update_check_cb.setChecked(
            bool(data.get('update_check_enabled', True))
        )
        storage_mode = database.get_storage_mode()
        self._storage_combo.setCurrentIndex(
            self._storage_combo.findData(storage_mode)
        )
        self._backup_enabled_cb.setChecked(bool(data.get('backups_enabled', True)))
        self._backup_dir_edit.setText(str(data.get('backups_dir') or ''))
        self._backup_prefix_edit.setText(str(data.get('backups_prefix') or ''))
        self._backup_suffix_edit.setText(str(data.get('backups_suffix', '_backup') or ''))
        self._backup_timestamp_cb.setChecked(bool(data.get('backups_timestamp', True)))
        try:
            keep = int(data.get('backups_keep', 100))
        except (TypeError, ValueError):
            keep = 100
        self._backup_keep_spin.setValue(max(1, min(1000, keep)))
        self._reload_backups()
        self._reload_audit()
        self._diag_logs_cb.setChecked(bool(data.get('diagnostics_include_logs', True)))
        try:
            diag_lines = int(data.get('diagnostics_log_lines', 200))
        except (TypeError, ValueError):
            diag_lines = 200
        self._diag_lines_spin.setValue(max(20, min(1000, diag_lines)))
        self._update_diag_fields()

        tg = data.get('telegram', {})
        self._tg_enabled.setChecked(bool(tg.get('enabled')))
        self._tg_token.setText(tg.get('bot_token', '') or '')
        self._tg_chat_id.setText(tg.get('chat_id', '') or '')

        em = data.get('email', {})
        self._em_enabled.setChecked(bool(em.get('enabled')))
        self._em_host.setText(em.get('smtp_host', '') or '')
        self._em_port.setText(str(em.get('smtp_port', 587) or 587))
        use_tls, use_ssl = resolve_tls_flags(
            bool(em.get('use_tls', True)), bool(em.get('use_ssl', False)),
            em.get('smtp_port', 587))
        self._em_tls.setChecked(use_tls)
        self._em_ssl.setChecked(use_ssl)
        self._em_username.setText(em.get('username', '') or '')
        self._em_password.setText(em.get('password', '') or '')
        self._em_from.setText(em.get('from', '') or '')
        self._em_to.setText(em.get('to', '') or '')
        self._em_prefix.setText(em.get('subject_prefix', '[Power BI Monitor]') or '[Power BI Monitor]')

        notify = data.get('notify', {})
        idx = self._notify_channel.findData(notify.get('channel', 'telegram'))
        self._notify_channel.setCurrentIndex(idx if idx >= 0 else 0)
        self._notify_errors.setChecked(bool(notify.get('send_on_errors', True)))
        self._notify_refresh.setChecked(bool(notify.get('send_on_refresh', True)))
        self._notify_finish.setChecked(bool(notify.get('send_on_finish_monitoring', True)))
        self._notify_all_statuses.setChecked(
            bool(notify.get('include_all_statuses', False))
        )
        schedule_enabled = notify.get('schedule_enabled', notify.get('auto_enabled', False))
        self._sched_enabled.setChecked(bool(schedule_enabled))
        schedule = notify.get('schedule')
        if not isinstance(schedule, dict):
            schedule = {'freq': 'daily', 'time': notify.get('daily_time', '09:00')}
        sched = normalize_schedule(schedule)
        freq_idx = self._sched_freq.findData(sched['freq'])
        self._sched_freq.setCurrentIndex(freq_idx if freq_idx >= 0 else 2)
        self._sched_interval.setValue(sched['interval'])
        sched_time = QTime.fromString(sched['time'], 'HH:mm')
        if sched_time.isValid():
            self._sched_time.setTime(sched_time)
        for day, cb in self._sched_day_checks.items():
            cb.setChecked(day in sched['days'])
        self._sched_dom.setValue(sched['day_of_month'])
        self._update_schedule_ui()

        self._refresh_preview()
        self._reload_history()

    def _refresh_preview(self):
        """Обновляет предпросмотр сводки по текущим данным окна."""
        if self.main_window is None:
            return
        try:
            self._preview.setPlainText(build_daily_summary(
                self.main_window,
                include_all_statuses=self._notify_all_statuses.isChecked(),
            ))
        except Exception:
            self._preview.setPlainText("Нет данных для сводки.")

    def _collect(self):
        try:
            port = int(self._em_port.text().strip() or 587)
        except ValueError:
            port = 587
        return {
            'theme': self._theme_combo.currentText(),
            'raw_logs_enabled': self._raw_logs_cb.isChecked(),
            'raw_logs_path': self._raw_logs_path_edit.text().strip() or 'debug',
            'pbi_tools_path': self._pbi_tools_path_edit.text().strip(),
            'monitor_interval_sec': self._interval_combo.currentData(),
            'refresh_result_popup_enabled': self._refresh_popup_cb.isChecked(),
            'auto_refresh_on_refresh_enabled': self._auto_refresh_on_refresh_cb.isChecked(),
            'update_check_enabled': self._update_check_cb.isChecked(),
            'storage_mode': self._storage_combo.currentData(),
            'diagnostics_include_logs': self._diag_logs_cb.isChecked(),
            'diagnostics_log_lines': self._diag_lines_spin.value(),
            'backups_enabled': self._backup_enabled_cb.isChecked(),
            'backups_dir': self._backup_dir_edit.text().strip(),
            'backups_prefix': self._backup_prefix_edit.text().strip(),
            'backups_suffix': self._backup_suffix_edit.text().strip(),
            'backups_timestamp': self._backup_timestamp_cb.isChecked(),
            'backups_keep': self._backup_keep_spin.value(),
            'telegram': {
                'enabled': self._tg_enabled.isChecked(),
                'bot_token': self._tg_token.text().strip(),
                'chat_id': self._tg_chat_id.text().strip(),
            },
            'email': self._email_config_from_ui(),
            'notify': self._collect_notify(),
        }

    def _collect_notify(self):
        schedule = self._schedule_from_ui()
        schedule_enabled = self._sched_enabled.isChecked()
        return {
            'channel': self._notify_channel.currentData(),
            'schedule_enabled': schedule_enabled,
            'schedule': schedule,
            # Совместимость со старым форматом настроек
            'auto_enabled': schedule_enabled,
            'daily_time': schedule.get('time', '09:00'),
            'send_on_finish_monitoring': self._notify_finish.isChecked(),
            'send_on_errors': self._notify_errors.isChecked(),
            'send_on_refresh': self._notify_refresh.isChecked(),
            'include_all_statuses': self._notify_all_statuses.isChecked(),
        }

    def _validate(self, data):
        """Проверяет настройки и подсвечивает неверно заполненные поля."""
        self._clear_invalid()
        tg = data['telegram']
        if tg['enabled']:
            if not tg['bot_token']:
                message = "Включена рассылка Telegram, но не задан токен бота."
                self._mark_invalid(self._tg_token.edit, message=message)
                return message, self._tg_token.edit
            if ':' not in tg['bot_token']:
                message = "Токен Telegram выглядит неверно (пример: 123456:ABC-DEF...)."
                self._mark_invalid(self._tg_token.edit, message=message)
                return message, self._tg_token.edit
            if not tg['chat_id']:
                message = "Включена рассылка Telegram, но не задан Chat ID."
                self._mark_invalid(self._tg_chat_id, message=message)
                return message, self._tg_chat_id
        em = data['email']
        if em['enabled']:
            if not em['smtp_host']:
                message = "Включена рассылка Email, но не задан SMTP-сервер."
                self._mark_invalid(self._em_host, message=message)
                return message, self._em_host
            if not self._valid_port():
                message = "Порт SMTP — число от 1 до 65535."
                self._mark_invalid(self._em_port, message=message)
                return message, self._em_port
            if not em['to']:
                message = "Включена рассылка Email, но не задан получатель."
                self._mark_invalid(self._em_to, message=message)
                return message, self._em_to
        return None, None

    # ---------- Отслеживание изменений ----------

    def _connect_dirty_tracking(self):
        self._diag_lines_spin.valueChanged.connect(self._update_dirty)
        self._backup_keep_spin.valueChanged.connect(self._update_dirty)
        self._backup_dir_edit.textChanged.connect(self._update_dirty)
        self._backup_prefix_edit.textChanged.connect(self._update_dirty)
        self._backup_suffix_edit.textChanged.connect(self._update_dirty)
        for widget in (self._theme_combo, self._interval_combo, self._notify_channel,
                       self._sched_freq, self._storage_combo):
            widget.currentIndexChanged.connect(self._update_dirty)
        checkboxes = [
            self._raw_logs_cb, self._refresh_popup_cb,
            self._auto_refresh_on_refresh_cb, self._update_check_cb,
            self._tg_enabled, self._em_enabled, self._em_tls, self._em_ssl,
            self._notify_errors, self._notify_refresh, self._notify_finish,
            self._notify_all_statuses, self._sched_enabled,
            self._diag_logs_cb, self._backup_enabled_cb, self._backup_timestamp_cb,
            *self._sched_day_checks.values(),
        ]
        for cb in checkboxes:
            cb.toggled.connect(self._update_dirty)
        edits = [
            self._raw_logs_path_edit, self._pbi_tools_path_edit,
            self._tg_token.edit, self._tg_chat_id, self._em_host,
            self._em_port, self._em_username, self._em_password.edit,
            self._em_from, self._em_to, self._em_prefix, self._data_dir_edit,
        ]
        for edit in edits:
            edit.textChanged.connect(self._update_dirty)
            edit.textChanged.connect(self._clear_invalid)
        self._sched_interval.valueChanged.connect(self._update_dirty)
        self._sched_time.timeChanged.connect(self._update_dirty)
        self._sched_dom.valueChanged.connect(self._update_dirty)
        self._raw_logs_cb.toggled.connect(self._update_raw_logs_enabled)
        self._tg_enabled.toggled.connect(self._update_tg_enabled)
        self._em_enabled.toggled.connect(self._update_em_enabled)
        self._tg_token.edit.textChanged.connect(self._update_nav_state)
        self._tg_chat_id.textChanged.connect(self._update_nav_state)
        self._em_host.textChanged.connect(self._update_nav_state)
        self._em_to.textChanged.connect(self._update_nav_state)

    def _update_raw_logs_enabled(self, *args):
        enabled = self._raw_logs_cb.isChecked()
        self._raw_logs_path_edit.setEnabled(enabled)
        self._raw_logs_browse_btn.setEnabled(enabled)

    def _is_dirty(self):
        if self._initial_state is None:
            return False
        return self._collect() != self._initial_state

    def _update_dirty(self, *args):
        dirty = self._is_dirty()
        self._save_btn.setEnabled(dirty)
        self._dirty_label.setVisible(dirty)

    def reject(self):
        """Закрытие окна: при изменениях спросить, сохранить ли их."""
        if self._is_dirty():
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Question)
            box.setWindowTitle("Настройки")
            box.setText("Есть несохранённые изменения. Сохранить их?")
            save_btn = box.addButton("Сохранить", QMessageBox.AcceptRole)
            box.addButton("Не сохранять", QMessageBox.DestructiveRole)
            cancel_btn = box.addButton("Отмена", QMessageBox.RejectRole)
            box.setDefaultButton(save_btn)
            box.exec_()
            clicked = box.clickedButton()
            if clicked is cancel_btn or clicked is None:
                return
            if clicked is save_btn:
                if not self._save(close=True):
                    return
                return
        self._restore_original_theme()
        super().reject()

    def _restore_original_theme(self):
        """Возвращает тему, которая была до предпросмотра в окне настроек."""
        if theme_manager.theme_name != self._original_theme:
            apply_theme(None, self._original_theme)

    def _on_save(self):
        self._save(close=True)

    def _save(self, close=True):
        data = self._collect()
        error, widget = self._validate(data)
        if error:
            if widget is not None:
                self._show_section_of(widget)
            QMessageBox.warning(self, "Настройки", error)
            return False
        self.settings.set('theme', data['theme'])
        self.settings.set('raw_logs_enabled', data['raw_logs_enabled'])
        self.settings.set('raw_logs_path', data['raw_logs_path'])
        self.settings.set('pbi_tools_path', data['pbi_tools_path'])
        self.settings.set('monitor_interval_sec', data['monitor_interval_sec'])
        self.settings.set('refresh_result_popup_enabled', data['refresh_result_popup_enabled'])
        self.settings.set('auto_refresh_on_refresh_enabled', data['auto_refresh_on_refresh_enabled'])
        self.settings.set('update_check_enabled', data['update_check_enabled'])
        self.settings.set('storage_mode', data['storage_mode'])
        self.settings.set('diagnostics_include_logs', data['diagnostics_include_logs'])
        self.settings.set('diagnostics_log_lines', data['diagnostics_log_lines'])
        self.settings.set('backups_enabled', data['backups_enabled'])
        self.settings.set('backups_dir', data['backups_dir'])
        self.settings.set('backups_prefix', data['backups_prefix'])
        self.settings.set('backups_suffix', data['backups_suffix'])
        self.settings.set('backups_timestamp', data['backups_timestamp'])
        self.settings.set('backups_keep', data['backups_keep'])
        old_storage = database.get_storage_mode()
        if data['storage_mode'] != old_storage:
            database.set_storage_mode(data['storage_mode'])
        self.settings.set('settings_section', self.nav.currentRow())
        self.settings.update_section('telegram', data['telegram'])
        self.settings.update_section('email', data['email'])
        self.settings.update_section('notify', data['notify'])
        new_dir = self._data_dir_edit.text().strip()
        if new_dir and os.path.normcase(os.path.abspath(new_dir)) != os.path.normcase(os.path.abspath(app_data_dir())):
            migrate_data(app_data_dir(), new_dir)
            set_data_dir(new_dir)
            QMessageBox.information(
                self, "Папка данных",
                "Папка данных изменена. Перезапустите программу, чтобы изменения применились."
            )
        if not self.settings.save():
            QMessageBox.warning(self, "Настройки", "Не удалось сохранить настройки в выбранное хранилище.")
            return False
        if self.main_window is not None and hasattr(self.main_window, 'apply_settings'):
            self.main_window.apply_settings()
        else:
            apply_theme(None, data['theme'])
        self._initial_state = self._collect()
        self._update_dirty()
        if close:
            self.accept()
        return True
