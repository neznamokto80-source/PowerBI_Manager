#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Модуль панелей инструментов пользовательского интерфейса.
"""

from PyQt5.QtWidgets import QWidget, QFrame, QHBoxLayout, QLabel
from PyQt5.QtCore import Qt

from .widgets import create_button
from .icons import get_icon
from .theme_colors import ThemeColors


class UIToolbars:
    """Класс для создания панелей инструментов."""

    def __init__(self, main_window):
        """
        Инициализация с ссылкой на главное окно.

        Args:
            main_window: Экземпляр PowerBIMonitorUI
        """
        self.main = main_window

    def _icon(self, name):
        theme = getattr(self.main, 'current_theme', 'Тёмная')
        return get_icon(name, ThemeColors.get_icon_color(theme))

    def create_button_panel(self):
        """Создает панель с отдельными кнопками (замена панели инструментов)."""
        panel = QWidget()
        panel.setObjectName("top_toolbar")
        layout = QHBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Левая часть шапки: кнопка боковой панели и переключатель режима.
        left_box = QWidget()
        left_box.setObjectName("toolbar_left_box")
        left_layout = QHBoxLayout(left_box)
        left_layout.setContentsMargins(16, 8, 8, 8)
        left_layout.setSpacing(8)

        self.main.action_buttons = []

        # Кнопка сворачивания левой панели
        sidebar_btn = create_button(
            "",
            tooltip="Свернуть или развернуть левую панель",
            callback=self.main.toggle_sidebar,
            style="secondary",
            fixed_height=36,
            icon=self._icon('sidebar'),
        )
        sidebar_btn.setFixedWidth(40)
        self.main.sidebar_toggle_btn = sidebar_btn
        left_layout.addWidget(sidebar_btn)

        # Переключатель режима: «Облако» и «Сервер» в одной группе
        mode_frame = QFrame()
        mode_frame.setObjectName("mode_switch")
        mode_layout = QHBoxLayout(mode_frame)
        mode_layout.setContentsMargins(2, 2, 2, 2)
        mode_layout.setSpacing(2)

        connect_cloud_btn = create_button(
            "Облако",
            tooltip="Режим Power BI Service (облако)",
            callback=self.main.connect_to_powerbi,
            style="primary",
            fixed_height=36,
            icon=self._icon('cloud'),
        )
        connect_cloud_btn.setCheckable(True)
        self.main.connect_cloud_btn = connect_cloud_btn
        mode_layout.addWidget(connect_cloud_btn)
        self.main.action_buttons.append(connect_cloud_btn)

        # Кнопка "Подключить Power BI Report Server" — выбранный режим подсвечен
        connect_server_btn = create_button(
            "Сервер",
            tooltip="Режим Power BI Report Server (сервер)",
            callback=self.main.connect_to_powerbi_report_server,
            style="secondary",
            fixed_height=36,
            icon=self._icon('server'),
        )
        connect_server_btn.setCheckable(True)
        self.main.connect_server_btn = connect_server_btn
        mode_layout.addWidget(connect_server_btn)
        self.main.action_buttons.append(connect_server_btn)
        left_layout.addWidget(mode_frame)
        left_layout.addStretch()
        layout.addWidget(left_box)

        right_box = QWidget()
        right_box.setObjectName("toolbar_right_box")
        right_layout = QHBoxLayout(right_box)
        right_layout.setContentsMargins(8, 8, 16, 8)
        right_layout.setSpacing(8)
        layout.addWidget(right_box, 1)

        # Ход фоновой задачи и наблюдения за обновлением (скрыт, пока нет работы)
        self.main.task_progress_label = QLabel("")
        self.main.task_progress_label.setObjectName("subtitle")
        self.main.task_progress_label.setVisible(False)
        right_layout.addWidget(self.main.task_progress_label)

        self.main.task_cancel_btn = create_button(
            "Отменить",
            tooltip="Отменить текущую операцию или наблюдение за обновлением",
            callback=self.main.cancel_current_task,
            style="secondary",
            fixed_height=32,
        )
        self.main.task_cancel_btn.setVisible(False)
        right_layout.addWidget(self.main.task_cancel_btn)

        # Растягиваемое пространство между левыми и правыми кнопками
        right_layout.addStretch()

        # Кнопка "Обновить" — справа, рядом с настройками
        refresh_btn = create_button(
            "Обновить",
            tooltip="Обновить данные (F5)",
            callback=self.main.refresh_data,
            style="secondary",
            fixed_height=36,
            icon=self._icon('refresh'),
        )
        self.main.refresh_btn = refresh_btn
        right_layout.addWidget(refresh_btn)
        self.main.action_buttons.append(refresh_btn)

        # Кнопка "Настройки"
        settings_btn = create_button(
            "Настройки",
            tooltip="Тема, сырые данные, рассылка в Telegram и на Email",
            callback=self.main.show_settings,
            style="secondary",
            fixed_height=36,
            icon=self._icon('settings'),
        )
        right_layout.addWidget(settings_btn)
        self.main.action_buttons.append(settings_btn)

        # Редкие команды в меню «Ещё ▾», чтобы панель не обрезалась
        more_btn = create_button(
            "Ещё ▾",
            tooltip="Дополнительные команды",
            callback=lambda: self._show_more_menu(more_btn),
            style="secondary",
            fixed_height=36,
        )
        self.main.more_btn = more_btn
        right_layout.addWidget(more_btn)
        self.main.action_buttons.append(more_btn)

        return panel

    def _show_more_menu(self, button):
        """Показывает меню редких команд под кнопкой «Ещё ▾»."""
        from PyQt5.QtWidgets import QMenu
        from PyQt5.QtGui import QIcon

        menu = QMenu(button)
        items = (
            ("Тестовые данные", "Загрузить демонстрационные данные",
             self.main.load_test_data, 'test'),
            ("Копировать для Excel",
             "Скопировать таблицу в буфер обмена; вставьте её в Excel как таблицу",
             self.main.copy_active_table_to_excel, 'copy'),
            ("Документировать отчёт",
             "Создать документацию (HTML) по шаблону .pbit",
             lambda: self.main.show_pbit_documentation(), 'report'),
            ("Справка", "Краткая справка по работе с программой",
             self.main.show_help, 'help'),
        )
        for text, tip, callback, icon_name in items:
            action = menu.addAction(self._icon(icon_name), text)
            action.setToolTip(tip)
            action.triggered.connect(callback)
        pos = button.mapToGlobal(button.rect().bottomLeft())
        menu.exec_(pos)
