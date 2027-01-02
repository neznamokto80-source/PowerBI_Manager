#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Таблицы PBIRS: отчёты, источники, детали, статистика, сортировка.
"""

import logging

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QBrush, QFontMetrics
from PyQt5.QtWidgets import QTableWidgetItem

from src.ui.theme_colors import ThemeColors
from src.ui.widgets.components import PILL_ROLE, make_strip_icon
from src.utils.pbirs_data_enricher import enrich_reports_list
from src.utils.stats_calculator import calc_refresh_state

logger = logging.getLogger(__name__)


class PBIRSTablesMixin:
    """Заполнение таблиц и статистики PBIRS."""

    def update_pbirs_reports_table(self, reports, selected_folder=None, name_filter=None):
        """
        Заполняет таблицу отчётов PBIRS данными с фильтрацией по выбранной папке и названию.
        
        Args:
            reports: Список словарей с информацией об отчётах (уже обогащенные данные)
            selected_folder: Выбранная папка для фильтрации (None или "Все папки" - показывать все)
            name_filter: Строка для фильтрации по названию отчета (None или пустая - без фильтра)
        """
        if not hasattr(self, 'pbirs_reports_table'):
            return
        
        table = self.pbirs_reports_table
        self._updating_tables = True
        table.setRowCount(0)
        
        if not reports:
            self._updating_tables = False
            self._fit_pbirs_reports_columns()
            self.update_pbirs_stats([])
            self._update_pbirs_counts(0)
            if hasattr(self, 'pbirs_reports_stack'):
                empty = self.pbirs_reports_empty
                total_all = len(getattr(self, 'pbirs_reports', []) or [])
                if getattr(self, '_connected', False) and total_all > 0:
                    empty.set_state('not_found')
                elif getattr(self, '_connected', False):
                    empty.set_state('no_data')
                else:
                    empty.set_state('disconnected')
                self.pbirs_reports_stack.setCurrentIndex(0)
            return
        
        # Обогащаем данные отчетов, если они еще не обогащены
        # Проверяем, есть ли уже обогащенные поля
        if reports and 'DataSourcesBrief' not in reports[0]:
            reports = enrich_reports_list(reports)
        
        # Фильтруем отчеты по выбранной папке
        filtered_reports = []
        if selected_folder and selected_folder != "Все папки":
            # Нормализуем выбранную папку: добавляем ведущий слеш если отсутствует
            if not selected_folder.startswith('/'):
                selected_folder = '/' + selected_folder
            # Для каждой папки включаем ее подпапки
            for report in reports:
                path = report.get('Path', '')
                # Убедимся, что path - строка
                if not isinstance(path, str):
                    path = str(path)
                # Получаем папку отчета (убираем имя файла)
                report_folder = '/'.join(path.split('/')[:-1]) if '/' in path else '/'
                if not report_folder.startswith('/'):
                    report_folder = '/' + report_folder
                # Проверяем, начинается ли папка отчета с выбранной папки (включая подпапки)
                if report_folder == selected_folder or report_folder.startswith(selected_folder + '/'):
                    filtered_reports.append(report)
        else:
            filtered_reports = reports
        
        # Дополнительная фильтрация по названию отчета
        if name_filter and name_filter.strip():
            name_filter_lower = name_filter.strip().lower()
            filtered_reports = [r for r in filtered_reports if name_filter_lower in r.get('Name', '').lower()]
        
        # Устанавливаем количество строк
        table.setRowCount(len(filtered_reports))
        
        for row, report in enumerate(filtered_reports):
            # Колонка 0: отметка строки (галочка)
            mark_item = QTableWidgetItem("")
            mark_item.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            report_id = report.get('Id', '')
            mark_item.setCheckState(
                Qt.Checked if report_id in self.marked_pbirs_ids else Qt.Unchecked
            )
            table.setItem(row, 0, mark_item)

            # Колонка 1: Папка (показываем имя папки, полный путь — в подсказке)
            folder = report.get('FolderDisplay', '/')
            folder_name = folder.rstrip('/').rsplit('/', 1)[-1]
            if not folder_name:
                folder_name = '/'
            if len(folder_name) > 22:
                folder_name = (folder_name[:11].rstrip() + '…'
                               + folder_name[-9:].lstrip())
            folder_item = QTableWidgetItem(folder_name)
            folder_item.setToolTip(folder)
            table.setItem(row, 1, folder_item)
            
            # Колонка 2: Название отчёта
            name = report.get('Name', 'Без имени')
            change_kind = (getattr(self, 'pbirs_change_flags', {}) or {}).get(report_id)
            name_item = QTableWidgetItem(name)
            if change_kind == 'new':
                name_item.setText(f"★ новый · {name}")
                name_item.setToolTip("Новый отчёт с прошлой загрузки")
                name_item.setForeground(QBrush(ThemeColors.get_status_color('ok', self.current_theme)))
            elif change_kind == 'changed':
                name_item.setText(f"✎ изменён · {name}")
                name_item.setToolTip("Отчёт изменён с прошлой загрузки")
                name_item.setForeground(QBrush(ThemeColors.get_status_color('warning', self.current_theme)))
            name_item.setData(Qt.UserRole + 6, change_kind or '')
            table.setItem(row, 2, name_item)
            
            # Колонка 3: Размер в МБ
            size_display = report.get('SizeDisplay', '0 МБ')
            table.setItem(row, 3, QTableWidgetItem(size_display))
            
            # Колонка 4: Тип отчёта
            from src.utils.ru_labels import ru_type
            report_type_display = ru_type(report.get('ReportTypeDisplay', 'Unknown'))
            type_item = QTableWidgetItem(report_type_display)
            type_item.setToolTip(str(report.get('ReportTypeDisplay', '')))
            table.setItem(row, 4, type_item)
            
            # Колонка 5: Источники данных (полный текст + tooltip)
            sources_brief = report.get('DataSourcesBrief', 'Нет источников')
            sources_item = QTableWidgetItem(sources_brief)
            table.setItem(row, 5, sources_item)
            # Tooltip с полными ConnectionString
            data_sources = report.get('DataSourcesList', [])
            if data_sources:
                tooltip_lines = []
                for ds in data_sources:
                    if ds is None:
                        continue
                    conn_str = ds.get('ConnectionString', '')
                    if conn_str:
                        tooltip_lines.append(f"• {conn_str}")
                if tooltip_lines:
                    sources_item.setToolTip("Полные строки подключения:\n" + "\n".join(tooltip_lines))
            
            # Колонка 6: Последний статус (полный текст + tooltip)
            last_status = report.get('LastStatus', 'Не запускался')
            last_run_time = report.get('LastRunTime')
            # Если есть планы обновления, но нет времени последнего запуска, показываем "Новое расписание обновления"
            if not last_run_time and report.get('RefreshPlansList'):
                last_status = 'Новое расписание обновления'
            
            from src.utils.refresh_info import (
                build_status_tooltip, extract_pbirs_refresh_info,
            )
            from src.utils.ru_labels import ru_status
            status_item = QTableWidgetItem(ru_status(last_status))
            _err, _dur = extract_pbirs_refresh_info(report)
            status_item.setToolTip(build_status_tooltip(last_status, _err, _dur))
            table.setItem(row, 6, status_item)
            
            # Колонка 7: Последнее обновление (полный формат)
            last_run_display = report.get('LastRunDisplayFull', report.get('LastRunDisplay', 'Никогда'))
            table.setItem(row, 7, QTableWidgetItem(last_run_display))
            
            # Колонка 8: Следующее обновление (детализированный формат)
            next_run_display = report.get('NextRunDisplayDetailed', report.get('NextRunDisplay', 'Не запланировано'))
            table.setItem(row, 8, QTableWidgetItem(next_run_display))
            
            # Сохраняем полные данные отчета в userData (колонка 2 — Название)
            table.item(row, 2).setData(Qt.UserRole, report)

            # Колонка 9: прямая ссылка на отчёт
            try:
                report_url = self.get_report_url(report) or ''
            except Exception:
                report_url = ''
            url_item = QTableWidgetItem("Открыть" if report_url else "")
            if report_url:
                url_item.setData(Qt.UserRole, report_url)
                url_item.setToolTip(report_url)
                url_item.setForeground(QBrush(ThemeColors.get_link_color(self.current_theme)))
                font = url_item.font()
                font.setUnderline(True)
                url_item.setFont(font)
            table.setItem(row, 9, url_item)

            # Числа и даты — по правому краю
            for _col in (3, 7, 8):
                _it = table.item(row, _col)
                if _it:
                    _it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

            # Статус — «пилюля»
            status_item.setData(PILL_ROLE, ThemeColors.pbirs_status_kind(report))

            # Спокойный статус: цветная полоса 4 px слева, без заливки строки
            kind = ThemeColors.pbirs_row_kind(report)
            if kind in ('error', 'no_schedule'):
                folder_item = table.item(row, 1)
                if folder_item:
                    folder_item.setIcon(make_strip_icon(
                        ThemeColors.get_status_color(kind, self.current_theme)
                    ))
        
        self._updating_tables = False
        self._fit_pbirs_reports_columns()
        self._update_pbirs_counts(len(filtered_reports))
        if hasattr(self, 'pbirs_reports_stack'):
            self.pbirs_reports_stack.setCurrentIndex(1 if filtered_reports else 0)
            if not filtered_reports:
                self.pbirs_reports_empty.set_state('not_found')
        
        # Обновляем статистику PBIRS на основе отфильтрованных данных
        self.update_pbirs_stats(filtered_reports)
        # Уведомления об ошибках (если включены в настройках)
        if hasattr(self, 'notify_operations'):
            try:
                self.notify_operations.check_errors(filtered_reports)
            except Exception:
                pass
    
    def _fit_pbirs_reports_columns(self):
        """
        Подгоняет ширины колонок таблицы отчётов PBIRS.

        Колонка «Размер (МБ)» — по ширине заголовка.
        «Тип», «Обновлено», «Следующее» — по максимуму из заголовка и значений.
        «Ссылка» — по слову «Открыть».
        «Папка» и «Название» растягиваются (режим Stretch в ui_panels).
        """
        table = getattr(self, 'pbirs_reports_table', None)
        if table is None:
            return
        try:
            from PyQt5.QtWidgets import QHeaderView
            header = table.horizontalHeader()
            fm = QFontMetrics(table.font())
            pad = 36  # отступы ячеек и заголовка + запас

            header_text = table.horizontalHeaderItem
            header_w = lambda col: fm.horizontalAdvance(
                header_text(col).text() if header_text(col) else "")

            def values_width(col: int) -> int:
                width = fm.horizontalAdvance(
                    header_text(col).text() if header_text(col) else "")
                for row in range(table.rowCount()):
                    item = table.item(row, col)
                    if item is not None and item.text():
                        width = max(width, fm.horizontalAdvance(item.text()))
                return width + pad

            # «Размер (МБ)» — только по заголовку
            table.setColumnWidth(3, header_w(3) + pad + 4)
            # «Тип», «Обновлено», «Следующее» — максимум из заголовка и значений
            for col in (4, 7, 8):
                table.setColumnWidth(col, values_width(col))
            # «Ссылка» — по слову «Открыть» (и заголовку, если он шире)
            link_w = max(fm.horizontalAdvance("Открыть"), header_w(9)) + pad
            table.setColumnWidth(9, link_w)
        except Exception as e:
            logger.error("Не удалось подогнать колонки отчётов PBIRS: %s", e)

    def update_pbirs_sources_table(self, sources_data, report_filter=None, source_filter=None, kind_filter=None, user_filter=None):
        """
        Заполняет таблицу источников данных PBIRS.
        
        Args:
            sources_data: Список словарей с информацией об источниках данных.
                Каждый словарь должен содержать ключи: Folder, ReportName, DataSource, ConnectionString
            report_filter: Строка для фильтрации по названию отчета (None - без фильтра)
            source_filter: Строка для фильтрации по ConnectionString (None - без фильтра)
            kind_filter: Строка для фильтрации по типу Kind (None - без фильтра, строгое соответствие)
            user_filter: Строка для фильтрации по пользователю (None - без фильтра, строгое соответствие)
        """
        if not hasattr(self, 'pbirs_sources_table'):
            return
        
        table = self.pbirs_sources_table
        table.setRowCount(0)
        
        if not sources_data:
            if hasattr(self, 'pbirs_sources_stack'):
                self.pbirs_sources_stack.setCurrentIndex(0)
            return
        
        # Фильтрация данных
        filtered_sources = []
        for source_item in sources_data:
            folder = source_item.get('Folder', '')
            report_name = source_item.get('ReportName', '')
            connection_string = source_item.get('ConnectionString', '')
            kind = source_item.get('Kind', '')
            username = source_item.get('Username', '')
            
            # Проверяем фильтр по названию отчета
            report_match = True
            if report_filter and report_filter.strip():
                report_match = report_filter.lower() in report_name.lower()
            
            # Проверяем фильтр по ConnectionString
            source_match = True
            if source_filter and source_filter.strip():
                filter_lower = source_filter.lower()
                connection_string_lower = connection_string.lower()
                source_match = filter_lower in connection_string_lower
            
            # Проверяем фильтр по типу (Kind) — строгое соответствие
            kind_match = True
            if kind_filter and kind_filter.strip():
                kind_match = kind.lower() == kind_filter.lower()
            
            # Проверяем фильтр по пользователю — строгое соответствие
            user_match = True
            if user_filter and user_filter.strip():
                user_match = username.lower() == user_filter.lower()
            
            if report_match and source_match and kind_match and user_match:
                filtered_sources.append(source_item)
        
        # Устанавливаем количество строк
        table.setRowCount(len(filtered_sources))
        if hasattr(self, 'pbirs_sources_stack'):
            self.pbirs_sources_stack.setCurrentIndex(1 if filtered_sources else 0)
        
        for row, source_item in enumerate(filtered_sources):
            # Колонка 0: Папка
            folder = source_item.get('Folder', '/')
            table.setItem(row, 0, QTableWidgetItem(folder))
            
            # Колонка 1: Название отчета
            report_name = source_item.get('ReportName', 'Без имени')
            table.setItem(row, 1, QTableWidgetItem(report_name))
            
            # Колонка 2: ConnectionString (сокращенный вид) с дополнительной информацией в tooltip
            connection_string = source_item.get('ConnectionString', '')
            data_source_type = source_item.get('DataSourceType', '')
            created_by = source_item.get('CreatedBy', '')
            created_date = source_item.get('CreatedDateFormatted', '')
            modified_date = source_item.get('ModifiedDateFormatted', '')
            
            # Обрезаем длинные строки
            if len(connection_string) > 100:
                display_string = connection_string[:97] + '...'
            else:
                display_string = connection_string
            table.setItem(row, 2, QTableWidgetItem(display_string))
            
            # Колонка 3: Тип (Kind)
            kind = source_item.get('Kind', '')
            table.setItem(row, 3, QTableWidgetItem(kind))
            
            # Колонка 4: Дата изменения
            table.setItem(row, 4, QTableWidgetItem(modified_date))
            
            # Колонка 5: Пользователь
            username = source_item.get('Username', '')
            table.setItem(row, 5, QTableWidgetItem(username))
            
            # Колонка 6: Следующее обновление
            next_run = source_item.get('NextRunDisplay', 'Не запланировано')
            table.setItem(row, 6, QTableWidgetItem(next_run))
            
            # Создаем расширенный tooltip с дополнительной информацией
            tooltip_lines = []
            if connection_string:
                tooltip_lines.append(f"Источник: {connection_string}")
            if data_source_type:
                tooltip_lines.append(f"Тип источника: {data_source_type}")
            if kind:
                tooltip_lines.append(f"Тип: {kind}")
            if created_by:
                tooltip_lines.append(f"Создатель: {created_by}")
            if created_date:
                tooltip_lines.append(f"Создан: {created_date}")
            if modified_date:
                tooltip_lines.append(f"Изменён: {modified_date}")
            if username:
                tooltip_lines.append(f"Пользователь: {username}")
            
            if tooltip_lines:
                table.item(row, 2).setToolTip("\n".join(tooltip_lines))
        
        # Автоматически подгоняем ширину колонок
        #table.resizeColumnsToContents()
    
    def update_pbirs_details_table(self, reports, name_filter=None):
        """
        Обновляет таблицу детальной информации об отчетах PBIRS.
        
        Args:
            reports: Список отчетов с расширенными данными
            name_filter: Фильтр по названию отчета (часть строки)
        """
        if not hasattr(self, 'pbirs_details_table'):
            return
        
        table = self.pbirs_details_table
        table.setRowCount(0)
        
        # Фильтрация отчетов
        filtered_reports = []
        for report in reports:
            if name_filter:
                report_name = report.get('Name', '')
                if name_filter.lower() not in report_name.lower():
                    continue
            filtered_reports.append(report)
        
        # Сохраняем отфильтрованные данные для использования в фильтрации
        self.pbirs_details_data = filtered_reports
        
        table.setRowCount(len(filtered_reports))
        
        for row, report in enumerate(filtered_reports):
            # ID
            report_id = report.get('Id', '')
            table.setItem(row, 0, QTableWidgetItem(str(report_id)))
            
            # Название
            name = report.get('Name', '')
            table.setItem(row, 1, QTableWidgetItem(name))
            
            # Путь
            path = report.get('Path', '')
            table.setItem(row, 2, QTableWidgetItem(path))
            
            # Тип
            from src.utils.ru_labels import ru_status, ru_type
            report_type = ru_type(report.get('ReportTypeDisplay', report.get('Type', '')))
            table.setItem(row, 3, QTableWidgetItem(report_type))
            
            # Размер (МБ)
            size_mb = report.get('SizeDisplay', '0')
            table.setItem(row, 4, QTableWidgetItem(size_mb))
            
            # Источники данных
            data_sources = report.get('DataSourcesDisplay', '')
            table.setItem(row, 5, QTableWidgetItem(data_sources))
            
            # Последний статус
            last_status = report.get('LastStatusDisplay', '')
            from src.utils.refresh_info import (
                build_status_tooltip, extract_pbirs_refresh_info,
            )
            _status_item = QTableWidgetItem(ru_status(last_status))
            _err, _dur = extract_pbirs_refresh_info(report)
            _status_item.setToolTip(build_status_tooltip(last_status, _err, _dur))
            table.setItem(row, 6, _status_item)
            
            # Последнее обновление
            last_refresh = report.get('LastRefreshDisplay', '')
            table.setItem(row, 7, QTableWidgetItem(last_refresh))
            
            # Следующее обновление
            next_refresh = report.get('NextRefreshDisplay', '')
            table.setItem(row, 8, QTableWidgetItem(next_refresh))
            
            # Создатель
            created_by = report.get('CreatedBy', '')
            table.setItem(row, 9, QTableWidgetItem(created_by))
        
        # Автоматически подгоняем ширину колонок
        #table.resizeColumnsToContents()
    
    def sort_pbirs_table(self, table_key: str, column: int):
        """
        Сортирует таблицу PBIRS по выбранной колонке.
        Первый двойной клик — сортировка по возрастанию,
        повторный по той же колонке — по убыванию.
        
        Args:
            table_key: Ключ таблицы ('reports' или 'sources')
            column: Индекс колонки для сортировки
        """
        table_map = {
            'reports': getattr(self, 'pbirs_reports_table', None),
            'sources': getattr(self, 'pbirs_sources_table', None),
        }
        table = table_map.get(table_key)
        if not table:
            return
        
        state = self._pbirs_sort_states.get(table_key, {})
        prev_col = state.get('column')
        prev_order = state.get('order', Qt.AscendingOrder)
        
        if prev_col == column:
            # Та же колонка — инвертируем порядок
            new_order = (Qt.DescendingOrder
                         if prev_order == Qt.AscendingOrder
                         else Qt.AscendingOrder)
        else:
            # Другая колонка — сортируем по возрастанию
            new_order = Qt.AscendingOrder
        
        self._pbirs_sort_states[table_key] = {'column': column, 'order': new_order}
        table.sortItems(column, new_order)
    
    def update_pbirs_stats(self, reports):
        """
        Обновляет блок статистики PBIRS на основе отфильтрованных данных.
        Считает: всего отчётов, с ошибками, общий размер в МБ,
        обновления за сутки и состояние расписаний.
        
        Args:
            reports: Список отфильтрованных отчётов PBIRS
        """
        if not hasattr(self, 'pbirs_stats_total'):
            return
        
        total = len(reports)
        
        # Считаем отчёты с ошибками
        errors = 0
        total_size_mb = 0.0
        for report in reports:
            # Проверка статуса ошибки
            last_status = report.get('LastStatus', '')
            if last_status and ('error' in last_status.lower()
                                or 'failed' in last_status.lower()
                                or 'ошибк' in last_status.lower()):
                errors += 1
            
            # Суммируем размер
            size_str = report.get('SizeDisplay', '0 МБ')
            try:
                size_val = float(size_str.replace(' МБ', '').replace(',', '.').strip())
                total_size_mb += size_val
            except (ValueError, AttributeError):
                pass
        
        self.pbirs_stats_total.setText(f"Всего: {total}")
        self.pbirs_stats_errors.setText(f"С ошибками: {errors}")
        self.pbirs_stats_size.setText(f"Общий размер: {total_size_mb:.1f} МБ")

        stats = calc_refresh_state(reports, 'server')
        if hasattr(self, 'pbirs_stats_today'):
            self.pbirs_stats_today.setText(
                f"Сегодня OK: {stats['today_ok']} / ошибок: {stats['today_failed']}"
            )
        if hasattr(self, 'pbirs_stats_state'):
            self.pbirs_stats_state.setText(
                f"Обновились: {stats['refreshed']} / нет расписания: {stats['no_schedule']}"
            )

        # KPI-карточки на вкладке «Отчёты PBIRS»
        cards = getattr(self, 'pbirs_kpi_cards', {})
        if cards:
            if 'total' in cards:
                cards['total'].set_value(str(total))
                cards['total'].set_tooltip(f"Все отчёты. Общий размер: {total_size_mb:.1f} МБ")
            if 'refreshed' in cards:
                cards['refreshed'].set_value(str(stats['refreshed']))
            if 'errors' in cards:
                cards['errors'].set_value(str(errors))
            if 'no_schedule' in cards:
                cards['no_schedule'].set_value(str(stats['no_schedule']))
            if 'today' in cards:
                cards['today'].set_value(f"{stats['today_ok']} / {stats['today_failed']}")

    def _update_pbirs_counts(self, shown):
        """Обновляет счётчик «Показано N из M» для отчётов PBIRS."""
        label = getattr(self, 'pbirs_count_label', None)
        if label is None:
            return
        total_all = len(getattr(self, 'pbirs_reports', []) or [])
        label.setText(f"Показано отчётов: {shown} из {total_all}")
