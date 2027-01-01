#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Окно настроек приложения: общие (тема, сырые логи, интервал мониторинга),
Telegram, Email, рассылки.
"""

import logging
import os

from PyQt5.QtCore import QTime, Qt
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox, QTabWidget,
    QLabel, QLineEdit, QPushButton, QCheckBox, QComboBox, QTimeEdit,
    QFileDialog, QMessageBox, QTextEdit, QWidget, QSpinBox, QRadioButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView
)

from src.core.settings_manager import SettingsManager
from src.ui.themes import THEMES
from src.ui.telegram_bot_wizard import TelegramBotWizard
from src.utils.telegram_client import TelegramClient
from src.utils.mailer import EmailSender, resolve_tls_flags
from src.utils.notifier import build_daily_summary
from src.utils.notify_history import clear_history, load_history
from src.utils.app_paths import (
    app_data_dir, default_data_dir, migrate_data, set_data_dir,
)
from src.operations.notify_operations import (
    WEEKDAY_NAMES, describe_schedule, normalize_schedule,
)

logger = logging.getLogger(__name__)


class SettingsDialog(QDialog):
    def __init__(self, parent=None, settings_manager=None, main_window=None):
        super().__init__(parent)
        self.setWindowTitle("Настройки")
        self.resize(700, 860)
        self.settings = settings_manager or SettingsManager()
        self.main_window = main_window

        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs)

        self.tabs.addTab(self._create_general_tab(), "Общие")
        self.tabs.addTab(self._create_telegram_tab(), "Telegram")
        self.tabs.addTab(self._create_email_tab(), "Email")
        self.tabs.addTab(self._create_notify_tab(), "Рассылки")
        self._history_tab = self._create_history_tab()
        self.tabs.addTab(self._history_tab, "История отправок")
        self.tabs.currentChanged.connect(self._on_tab_changed)

        btns = QHBoxLayout()
        btns.addStretch()
        save_btn = QPushButton("Сохранить")
        save_btn.clicked.connect(self._on_save)
        cancel_btn = QPushButton("Отмена")
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(save_btn)
        btns.addWidget(cancel_btn)
        root.addLayout(btns)

        self._load_values()

    # ---------- Вкладка «Общие» ----------

    def _create_general_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        theme_group = QGroupBox("Оформление")
        theme_form = QFormLayout(theme_group)
        self._theme_combo = QComboBox()
        for name in THEMES.keys():
            self._theme_combo.addItem(name)
        theme_form.addRow("Тема:", self._theme_combo)
        layout.addWidget(theme_group)

        logs_group = QGroupBox("Сырые данные (отладка)")
        logs_layout = QVBoxLayout(logs_group)
        self._raw_logs_cb = QCheckBox("Сохранять сырые логи API (debug)")
        logs_layout.addWidget(self._raw_logs_cb)
        path_row = QHBoxLayout()
        path_row.addWidget(QLabel("Каталог:"))
        self._raw_logs_path_edit = QLineEdit()
        self._raw_logs_path_edit.setPlaceholderText("debug")
        path_row.addWidget(self._raw_logs_path_edit, 1)
        browse_btn = QPushButton("Обзор…")
        browse_btn.clicked.connect(self._browse_raw_logs_path)
        path_row.addWidget(browse_btn)
        logs_layout.addLayout(path_row)
        layout.addWidget(logs_group)

        monitor_group = QGroupBox("Мониторинг")
        monitor_form = QFormLayout(monitor_group)
        self._interval_combo = QComboBox()
        self._interval_combo.addItem("15 сек", 15)
        self._interval_combo.addItem("30 сек", 30)
        self._interval_combo.addItem("60 сек", 60)
        monitor_form.addRow("Периодичность опроса:", self._interval_combo)
        layout.addWidget(monitor_group)

        refresh_group = QGroupBox("Обновление отчётов")
        refresh_layout = QVBoxLayout(refresh_group)
        self._refresh_popup_cb = QCheckBox("Показывать результат обновления (popup)")
        self._auto_refresh_on_refresh_cb = QCheckBox(
            "Автообновление при запуске обновления отчётов"
        )
        refresh_layout.addWidget(self._refresh_popup_cb)
        refresh_layout.addWidget(self._auto_refresh_on_refresh_cb)
        layout.addWidget(refresh_group)

        update_group = QGroupBox("Обновления программы")
        update_layout = QVBoxLayout(update_group)
        self._update_check_cb = QCheckBox(
            "Проверять новую версию при запуске (не чаще раза в сутки)"
        )
        update_layout.addWidget(self._update_check_cb)
        layout.addWidget(update_group)

        pbit_group = QGroupBox("Конвертация PBIX → PBIT (pbi-tools)")
        pbit_layout = QVBoxLayout(pbit_group)
        pbit_row = QHBoxLayout()
        pbit_row.addWidget(QLabel("pbi-tools.exe:"))
        self._pbi_tools_path_edit = QLineEdit()
        self._pbi_tools_path_edit.setPlaceholderText(
            "Путь к pbi-tools.exe (если пусто — поиск в PATH)"
        )
        pbit_row.addWidget(self._pbi_tools_path_edit, 1)
        pbit_browse_btn = QPushButton("Обзор…")
        pbit_browse_btn.clicked.connect(self._browse_pbi_tools_path)
        pbit_row.addWidget(pbit_browse_btn)
        pbit_layout.addLayout(pbit_row)
        pbit_hint = QLabel(
            "Нужны pbi-tools (Desktop Edition) и Power BI Desktop. "
            "Шаблон .pbit не содержит данных; при открытии Desktop попросит "
            "параметры и выполнит обновление."
        )
        pbit_hint.setWordWrap(True)
        pbit_layout.addWidget(pbit_hint)
        layout.addWidget(pbit_group)

        data_group = QGroupBox("Папка данных (настройки, логи, история)")
        data_layout = QVBoxLayout(data_group)
        self._data_dir_edit = QLineEdit()
        self._data_dir_edit.setReadOnly(True)
        data_layout.addWidget(self._data_dir_edit)
        data_row = QHBoxLayout()
        data_browse_btn = QPushButton("Изменить…")
        data_browse_btn.clicked.connect(self._browse_data_dir)
        data_row.addWidget(data_browse_btn)
        data_default_btn = QPushButton("По умолчанию")
        data_default_btn.clicked.connect(self._reset_data_dir)
        data_row.addWidget(data_default_btn)
        data_row.addStretch()
        data_layout.addLayout(data_row)
        data_hint = QLabel(
            "Новая папка применяется после перезапуска программы. "
            "Текущие настройки, журналы и история копируются в неё."
        )
        data_hint.setWordWrap(True)
        data_layout.addWidget(data_hint)
        layout.addWidget(data_group)

        demo_group = QGroupBox("Тестовые данные")
        demo_layout = QHBoxLayout(demo_group)
        demo_hint = QLabel(
            "Кнопка создаёт тестовые данные (с текущим временем) и заполняет ими окно."
        )
        demo_hint.setWordWrap(True)
        demo_layout.addWidget(demo_hint, 1)
        demo_btn = QPushButton("Перегенерировать тестовые данные")
        demo_btn.clicked.connect(self._regenerate_test_data)
        demo_layout.addWidget(demo_btn)
        layout.addWidget(demo_group)

        layout.addStretch()
        return tab

    def _browse_data_dir(self):
        """Выбор новой папки данных."""
        start_dir = self._data_dir_edit.text().strip() or app_data_dir()
        directory = QFileDialog.getExistingDirectory(self, "Папка данных", start_dir)
        if directory:
            self._data_dir_edit.setText(os.path.normpath(directory))

    def _reset_data_dir(self):
        """Возврат папки данных по умолчанию."""
        self._data_dir_edit.setText(os.path.normpath(default_data_dir()))

    def _regenerate_test_data(self):
        """Создаёт тестовые данные заново и загружает их в окно."""
        main_window = self.main_window
        if main_window is None or not hasattr(main_window, 'load_test_data'):
            QMessageBox.information(self, "Тестовые данные", "Перегенерация недоступна.")
            return
        main_window.load_test_data()
        self._refresh_preview()

    def _browse_pbi_tools_path(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Файл pbi-tools", "",
            "pbi-tools (pbi-tools.exe pbi-tools.core.exe);;Все файлы (*)"
        )
        if file_path:
            self._pbi_tools_path_edit.setText(file_path)

    def _browse_raw_logs_path(self):
        directory = QFileDialog.getExistingDirectory(self, "Каталог для сырых логов")
        if directory:
            self._raw_logs_path_edit.setText(directory)

    # ---------- Вкладка «Telegram» ----------

    def _create_telegram_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        tg_hint = QLabel(
            "Канал для уведомлений и сводок. Включите рассылку здесь, затем "
            "на вкладке «Рассылки» выберите события и расписание отправки."
        )
        tg_hint.setWordWrap(True)
        layout.addWidget(tg_hint)

        self._tg_enabled = QCheckBox("Включить рассылку в Telegram")
        layout.addWidget(self._tg_enabled)

        form = QFormLayout()
        token_row = QHBoxLayout()
        self._tg_token = QLineEdit()
        self._tg_token.setPlaceholderText("Токен бота от @BotFather")
        self._tg_token.setEchoMode(QLineEdit.Password)
        token_row.addWidget(self._tg_token, 1)
        self._tg_show_token = QCheckBox("Показать")
        self._tg_show_token.toggled.connect(
            lambda checked: self._tg_token.setEchoMode(
                QLineEdit.Normal if checked else QLineEdit.Password
            )
        )
        token_row.addWidget(self._tg_show_token)
        form.addRow("Токен бота:", token_row)

        self._tg_chat_id = QLineEdit()
        self._tg_chat_id.setPlaceholderText("Chat ID (личный чат, группа или канал)")
        form.addRow("Chat ID:", self._tg_chat_id)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        create_btn = QPushButton("Создать бота")
        create_btn.clicked.connect(self._create_bot)
        check_btn = QPushButton("Проверить бота")
        check_btn.clicked.connect(self._check_bot)
        find_btn = QPushButton("Определить Chat ID")
        find_btn.clicked.connect(self._find_chat_id)
        test_btn = QPushButton("Отправить тестовое сообщение")
        test_btn.clicked.connect(self._test_telegram)
        for b in (create_btn, check_btn, find_btn, test_btn):
            btn_row.addWidget(b)
        layout.addLayout(btn_row)

        self._tg_status = QLabel("—")
        self._tg_status.setWordWrap(True)
        layout.addWidget(self._tg_status)
        layout.addStretch()
        return tab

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
            self._tg_status.setText("✓ Данные бота заполнены")

    def _check_bot(self):
        token = self._tg_token.text().strip()
        if not token:
            self._tg_status.setText("Введите токен бота.")
            return
        try:
            me = TelegramClient(token).get_me()
            username = me.get('username', '')
            self._tg_status.setText(f"✓ Бот найден: @{username}")
        except Exception as e:
            self._tg_status.setText(f"✗ {e}")

    def _find_chat_id(self):
        token = self._tg_token.text().strip()
        if not token:
            self._tg_status.setText("Введите токен бота.")
            return
        try:
            found = TelegramClient(token).find_chat()
            if found:
                chat_id, title = found
                self._tg_chat_id.setText(chat_id)
                self._tg_status.setText(f"✓ Найден чат: {title or chat_id} (Chat ID: {chat_id})")
            else:
                self._tg_status.setText(
                    "Chat ID не найден. Напишите боту сообщение и нажмите ещё раз."
                )
        except Exception as e:
            self._tg_status.setText(f"✗ {e}")

    def _test_telegram(self):
        token = self._tg_token.text().strip()
        chat_id = self._tg_chat_id.text().strip()
        if not token or not chat_id:
            self._tg_status.setText("Введите токен и Chat ID.")
            return
        try:
            TelegramClient(token).send_message(
                chat_id, "Тестовое сообщение от PowerBIManager"
            )
            self._tg_status.setText("✓ Тестовое сообщение отправлено")
        except Exception as e:
            self._tg_status.setText(f"✗ {e}")

    # ---------- Вкладка «Email» ----------

    def _create_email_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        em_hint = QLabel(
            "Канал для уведомлений и сводок. Включите рассылку здесь, затем "
            "на вкладке «Рассылки» выберите события и расписание отправки."
        )
        em_hint.setWordWrap(True)
        layout.addWidget(em_hint)

        self._em_enabled = QCheckBox("Включить рассылку на Email")
        layout.addWidget(self._em_enabled)

        form = QFormLayout()
        self._em_host = QLineEdit()
        self._em_host.setPlaceholderText("smtp.example.com")
        form.addRow("SMTP-сервер:", self._em_host)

        self._em_port = QLineEdit()
        self._em_port.setPlaceholderText("587")
        form.addRow("Порт:", self._em_port)

        flags_row = QHBoxLayout()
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

        self._em_password = QLineEdit()
        self._em_password.setEchoMode(QLineEdit.Password)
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
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        check_btn = QPushButton("Проверить подключение")
        check_btn.clicked.connect(self._check_email)
        test_btn = QPushButton("Отправить тестовое письмо")
        test_btn.clicked.connect(self._test_email)
        btn_row.addWidget(check_btn)
        btn_row.addWidget(test_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        self._em_status = QLabel("—")
        self._em_status.setWordWrap(True)
        layout.addWidget(self._em_status)
        layout.addStretch()
        return tab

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

    def _check_email(self):
        cfg = self._email_config_from_ui()
        if not cfg["smtp_host"]:
            self._em_status.setText("Введите SMTP-сервер.")
            return
        try:
            EmailSender(cfg).test_connection()
            self._em_status.setText("✓ Подключение к SMTP успешно")
        except Exception as e:
            self._em_status.setText(f"✗ {e}")

    def _test_email(self):
        cfg = self._email_config_from_ui()
        if not cfg["smtp_host"] or not cfg["to"]:
            self._em_status.setText("Введите SMTP-сервер и получателя.")
            return
        try:
            EmailSender(cfg).send(
                f"{cfg['subject_prefix']} Тестовое письмо",
                "Это тестовое письмо от приложения PowerBIManager."
            )
            self._em_status.setText("✓ Тестовое письмо отправлено")
        except Exception as e:
            self._em_status.setText(f"✗ {e}")

    # ---------- Вкладка «Рассылки» ----------

    def _create_notify_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        hint = QLabel(
            "Здесь настраивается, КУДА и КОГДА отправлять сообщения. "
            "Telegram и Email включаются на своих вкладках (галочка «Включить рассылку»). "
            "Выберите канал доставки, события и расписание."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QFormLayout()
        self._notify_channel = QComboBox()
        self._notify_channel.addItem("Telegram", "telegram")
        self._notify_channel.addItem("Email", "email")
        self._notify_channel.addItem("Telegram и Email", "both")
        form.addRow("Куда отправлять:", self._notify_channel)
        layout.addLayout(form)

        events_group = QGroupBox("События (сообщение отправляется сразу)")
        events_layout = QVBoxLayout(events_group)
        self._notify_errors = QCheckBox("Сбой обновления (ошибка обновления датасета или отчёта)")
        events_layout.addWidget(self._notify_errors)
        self._notify_refresh = QCheckBox("Обновление завершено (успешное обновление)")
        events_layout.addWidget(self._notify_refresh)
        self._notify_finish = QCheckBox("Остановка мониторинга (итоговая сводка)")
        events_layout.addWidget(self._notify_finish)
        self._notify_all_statuses = QCheckBox(
            "Добавлять в сводку статусы всех объектов"
        )
        self._notify_all_statuses.setToolTip(
            "В сводку добавится список всех объектов: статус, время обновления, "
            "время работы. Сбои с причиной ошибки попадают в сводку всегда."
        )
        events_layout.addWidget(self._notify_all_statuses)
        layout.addWidget(events_group)

        sched_group = QGroupBox("Периодическая отправка сводки (расписание)")
        sched_layout = QVBoxLayout(sched_group)
        self._sched_enabled = QCheckBox("Включить периодическую отправку")
        sched_layout.addWidget(self._sched_enabled)

        row = QHBoxLayout()
        row.addWidget(QLabel("Периодичность:"))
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
        sched_layout.addLayout(row)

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
        sched_layout.addWidget(self._sched_days_widget)

        self._sched_dom_widget = QWidget()
        dom_layout = QHBoxLayout(self._sched_dom_widget)
        dom_layout.setContentsMargins(0, 0, 0, 0)
        dom_layout.addWidget(QLabel("День месяца:"))
        self._sched_dom = QSpinBox()
        self._sched_dom.setRange(1, 31)
        dom_layout.addWidget(self._sched_dom)
        dom_layout.addStretch()
        sched_layout.addWidget(self._sched_dom_widget)

        self._sched_desc = QLabel("—")
        self._sched_desc.setStyleSheet("color: #888;")
        sched_layout.addWidget(self._sched_desc)
        layout.addWidget(sched_group)

        self._sched_freq.currentIndexChanged.connect(self._update_schedule_ui)
        self._sched_interval.valueChanged.connect(self._update_schedule_ui)
        self._sched_time.timeChanged.connect(self._update_schedule_ui)
        self._sched_dom.valueChanged.connect(self._update_schedule_ui)
        for cb in self._sched_day_checks.values():
            cb.toggled.connect(self._update_schedule_ui)

        send_row = QHBoxLayout()
        send_now_btn = QPushButton("Отправить сводку сейчас")
        send_now_btn.clicked.connect(self._send_now)
        send_row.addWidget(send_now_btn)
        send_row.addStretch()
        layout.addLayout(send_row)

        layout.addWidget(QLabel("Предпросмотр сводки:"))
        self._preview = QTextEdit()
        self._preview.setReadOnly(True)
        self._preview.setMaximumHeight(120)
        layout.addWidget(self._preview)
        return tab

    # ---------- Вкладка «История отправок» ----------

    def _create_history_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        hint = QLabel(
            "Журнал отправок: когда, куда и с каким статусом уходили сообщения "
            "(по расписанию, вручную, по событиям). Файл журнала — "
            "notify_history.json в папке данных."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        hist_header = QHBoxLayout()
        hist_refresh_btn = QPushButton("Обновить")
        hist_refresh_btn.clicked.connect(self._reload_history)
        hist_header.addWidget(hist_refresh_btn)
        hist_clear_btn = QPushButton("Очистить")
        hist_clear_btn.clicked.connect(self._clear_history)
        hist_header.addWidget(hist_clear_btn)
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
        return tab

    def _on_tab_changed(self, index):
        """Обновляет историю отправок при открытии её вкладки."""
        if self.tabs.widget(index) is getattr(self, '_history_tab', None):
            self._reload_history()

    # ---------- История отправок ----------

    def _reload_history(self):
        """Заполняет таблицу истории отправок из файла журнала."""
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
        results = handler.send_summary_now(kind='Вручную')
        self._reload_history()
        lines = []
        for ch, (ok, msg) in (results or {}).items():
            mark = '✓' if ok else '✗'
            lines.append(f"{mark} {ch}: {msg}")
        QMessageBox.information(self, "Рассылка", "\n".join(lines) or "Нет каналов для отправки.")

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
        if hasattr(self, '_pbi_tools_path_edit'):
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
            'pbi_tools_path': (self._pbi_tools_path_edit.text().strip()
                               if hasattr(self, '_pbi_tools_path_edit') else ''),
            'monitor_interval_sec': self._interval_combo.currentData(),
            'refresh_result_popup_enabled': self._refresh_popup_cb.isChecked(),
            'auto_refresh_on_refresh_enabled': self._auto_refresh_on_refresh_cb.isChecked(),
            'update_check_enabled': self._update_check_cb.isChecked(),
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
        tg = data['telegram']
        if tg['enabled']:
            if not tg['bot_token']:
                return "Включена рассылка Telegram, но не задан токен бота."
            if ':' not in tg['bot_token']:
                return "Токен Telegram выглядит неверно (пример: 123456:ABC-DEF...)."
            if not tg['chat_id']:
                return "Включена рассылка Telegram, но не задан Chat ID."
        em = data['email']
        if em['enabled']:
            if not em['smtp_host']:
                return "Включена рассылка Email, но не задан SMTP-сервер."
            if not em['to']:
                return "Включена рассылка Email, но не задан получатель."
        return None

    def _on_save(self):
        self._save(close=True)

    def _save(self, close=True):
        data = self._collect()
        error = self._validate(data)
        if error:
            QMessageBox.warning(self, "Настройки", error)
            return False
        self.settings.set('theme', data['theme'])
        self.settings.set('raw_logs_enabled', data['raw_logs_enabled'])
        self.settings.set('raw_logs_path', data['raw_logs_path'])
        if 'pbi_tools_path' in data:
            self.settings.set('pbi_tools_path', data['pbi_tools_path'])
        self.settings.set('monitor_interval_sec', data['monitor_interval_sec'])
        self.settings.set('refresh_result_popup_enabled', data['refresh_result_popup_enabled'])
        self.settings.set('auto_refresh_on_refresh_enabled', data['auto_refresh_on_refresh_enabled'])
        self.settings.set('update_check_enabled', data['update_check_enabled'])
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
            QMessageBox.warning(self, "Настройки", "Не удалось сохранить файл настроек.")
            return False
        if self.main_window is not None and hasattr(self.main_window, 'apply_settings'):
            self.main_window.apply_settings()
        if close:
            self.accept()
        return True
