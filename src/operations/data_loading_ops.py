#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Методы загрузки данных из Power BI (рабочие области, датасеты, обновление).
"""

import logging
from datetime import datetime, timedelta

from PyQt5.QtWidgets import QTableWidgetItem, QTreeWidgetItem
from PyQt5.QtGui import QBrush

from src.operations.refresh_operations import ProgressManager
from src.operations.base_operations import BaseOperations
from src.ui.theme_colors import ThemeColors
from src.ui.widgets.components import make_strip_icon, PILL_ROLE
from src.core.data_provider import get_data_provider
from src.utils.background import CancelToken, run_in_background

logger = logging.getLogger(__name__)

_WINDOWS_TZ_OFFSETS = {
    'utc': 0,
    'gmt standard time': 0,
    'w. europe standard time': 1,
    'central european standard time': 1,
    'russian standard time': 3,
    'ekaterinburg standard time': 5,
    'central asia standard time': 6,
    'eastern standard time': -5,
    'pacific standard time': -8,
}


def _system_offset_hours() -> int:
    """Смещение местного часового пояса системы относительно UTC."""
    offset = datetime.now().astimezone().utcoffset()
    if offset is None:
        return 0
    return int(round(offset.total_seconds() / 3600))


def _timezone_id_offset(tz_value) -> int:
    """Смещение часового пояса из идентификатора Windows или строки UTC+HH:MM."""
    text = str(tz_value or '').strip()
    if not text:
        return _system_offset_hours()
    mapped = _WINDOWS_TZ_OFFSETS.get(text.casefold())
    if mapped is not None:
        return mapped
    upper = text.upper().replace('GMT', 'UTC')
    if upper.startswith('UTC'):
        tail = upper[3:].strip()
        sign = 1
        if tail.startswith('-'):
            sign = -1
            tail = tail[1:]
        elif tail.startswith('+'):
            tail = tail[1:]
        if tail:
            try:
                hours = float(tail.split(':')[0])
                return int(sign * hours)
            except ValueError:
                pass
    return _system_offset_hours()


class DataLoadingMethods(BaseOperations):
    """Методы для загрузки данных из Power BI."""
    
    def __init__(self, main_window):
        """
        Инициализирует методы загрузки данных.
        
        Args:
            main_window: Экземпляр главного окна (PowerBIMonitorUI)
        """
        super().__init__(main_window)
        self.progress = ProgressManager(main_window)
    
    # ========== Вспомогательные функции для работы со временем ==========
    # Унаследованы от BaseMethods (_parse_time, _convert_utc_to_local,
    # _convert_schedule_times, _calculate_next_refresh, _format_datetime_for_display)
    
    # ========== ИСПРАВЛЕНИЕ: новый метод для обогащения датасета ==========
    def _enrich_dataset_refresh_info(self, dataset: dict) -> None:
        """
        Обновляет в словаре dataset поля, связанные со следующим обновлением:
        - nextRefreshTime (строка для отображения)
        Модифицирует переданный словарь на месте.
        """
        refresh_schedule = dataset.get('refresh_schedule', {})
        enabled = refresh_schedule.get('enabled') if isinstance(refresh_schedule, dict) else None

        # Значение по умолчанию
        next_refresh = dataset.get('nextRefreshTime', 'не запланировано')

        # Если автообновление выключено
        if enabled is False:
            next_refresh = "N/A"
        else:
            # Пытаемся вычислить следующее обновление, если есть времена
            times = refresh_schedule.get('times', []) if isinstance(refresh_schedule, dict) else []
            if enabled is True and times:
                # Переводим время расписания в местный часовой пояс системы
                from_offset = _timezone_id_offset(
                    refresh_schedule.get('localTimeZoneId', '')
                )
                to_offset = _system_offset_hours()
                schedule_times_local = self._convert_schedule_times(
                    times, from_offset, to_offset
                )
                current_time = datetime.now()
                next_refresh_dt = self._calculate_next_refresh(schedule_times_local, current_time)
                if next_refresh_dt:
                    next_refresh = self._format_datetime_for_display(next_refresh_dt)
                else:
                    next_refresh = "не запланировано"
            elif enabled is True:
                # Включено, но нет времен → не запланировано
                next_refresh = "не запланировано"

        # Сохраняем обратно
        dataset['nextRefreshTime'] = next_refresh
    
    # ========== Основные методы ==========
    
    def refresh_data(self):
        """Обновление данных в фоне: прогресс, прошедшее время и отмена."""
        mw = self.main_window
        worker = getattr(self, '_refresh_worker', None)
        if worker is not None and worker.isRunning():
            return
        mode = mw.current_mode
        if mode == 'server':
            if not mw.client:
                mw.log_message("Не подключено к Power BI Report Server")
                mw.status_bar.showMessage("Не подключено к PBIRS", 3000)
                mw.show_toast("Нет подключения к PBIRS", "info")
                return
        else:
            if not mw.client or not mw.current_workspace:
                mw.log_message("Не подключено к Power BI или не выбрана рабочая область")
                mw.status_bar.showMessage("Не подключено к Power BI", 3000)
                mw.show_toast("Нет подключения к Power BI", "info")
                return
        try:
            if hasattr(mw.client, 'clear_cache'):
                mw.client.clear_cache()
        except Exception:
            pass
        ctx = self._capture_refresh_context()
        token = CancelToken()
        mw.log_message("Обновление данных...")
        mw.status_bar.showMessage("Обновление данных...")
        if hasattr(mw, 'start_task_progress'):
            mw.start_task_progress("Обновление данных", token)
        if hasattr(mw, 'set_busy'):
            mw.set_busy(True)

        def task(tok, report):
            report(5, "Обновление данных")
            if mode == 'server':
                return ('server', self._fetch_pbirs_reports_bg(tok, report))
            return ('service', self._fetch_service_datasets_bg(tok, report))

        def on_progress(_percent, text):
            if hasattr(mw, 'update_task_progress'):
                mw.update_task_progress(text or "Обновление данных")

        def done(result):
            self._refresh_worker = None
            kind, payload = result
            try:
                if kind == 'server':
                    self._apply_pbirs_reports_bg(payload)
                else:
                    self._apply_service_datasets_bg(payload)
                self._restore_refresh_context(ctx)
            except Exception as exc:
                self._on_refresh_error(exc)
            finally:
                self._finish_refresh_bg()

        def fail(error):
            self._refresh_worker = None
            self._on_refresh_error(error)
            self._finish_refresh_bg()

        def cancelled():
            self._refresh_worker = None
            mw.status_bar.showMessage("Обновление отменено", 4000)
            mw.log_message("Обновление данных отменено")
            if hasattr(mw, 'show_toast'):
                mw.show_toast("Обновление отменено", "info")
            self._finish_refresh_bg()

        self._refresh_worker = run_in_background(
            mw, task, done, fail, on_progress=on_progress,
            cancellable=True, on_cancelled=cancelled,
        )

    def _capture_refresh_context(self):
        """Запоминает выбранную папку и строку перед обновлением."""
        mw = self.main_window
        ctx = {
            'folder': mw.workspace_combo.currentText()
            if hasattr(mw, 'workspace_combo') else '',
            'dataset_name': '',
            'report_id': '',
            'report_name': '',
        }
        dataset = getattr(mw, 'current_dataset', None)
        if isinstance(dataset, dict):
            ctx['dataset_name'] = str(dataset.get('name', '') or '')
        report = getattr(mw, 'current_pbirs_report', None)
        if isinstance(report, dict):
            ctx['report_id'] = str(report.get('Id', '') or '')
            ctx['report_name'] = str(report.get('Name', '') or '')
        return ctx

    def _restore_refresh_context(self, ctx):
        """Восстанавливает выбранную папку и строку после обновления."""
        if not ctx:
            return
        mw = self.main_window
        from PyQt5.QtCore import Qt
        combo = getattr(mw, 'workspace_combo', None)
        folder = ctx.get('folder')
        if combo is not None and folder:
            idx = combo.findText(folder)
            if idx >= 0 and combo.currentIndex() != idx:
                combo.setCurrentIndex(idx)
        table = getattr(mw, 'dataset_table', None)
        name = ctx.get('dataset_name')
        if table is not None and name and hasattr(mw, '_select_dataset_row'):
            for row in range(table.rowCount()):
                item = table.item(row, 1)
                if item is not None and item.text() == name:
                    table.selectRow(row)
                    mw._select_dataset_row(row)
                    break
        reports_table = getattr(mw, 'pbirs_reports_table', None)
        if reports_table is not None and (ctx.get('report_id') or ctx.get('report_name')):
            for row in range(reports_table.rowCount()):
                item = reports_table.item(row, 2)
                report = item.data(Qt.UserRole) if item is not None else None
                if not isinstance(report, dict):
                    continue
                if ((ctx.get('report_id') and str(report.get('Id', '')) == ctx['report_id'])
                        or item.text() == ctx.get('report_name')):
                    reports_table.selectRow(row)
                    mw.current_pbirs_report = report
                    break

    def _finish_refresh_bg(self):
        mw = self.main_window
        if hasattr(mw, 'stop_task_progress'):
            mw.stop_task_progress()
        if hasattr(mw, 'set_busy'):
            mw.set_busy(False)

    def _on_refresh_error(self, error):
        mw = self.main_window
        mw.log_message(f"✗ Ошибка при обновлении данных: {error}")
        mw.status_bar.showMessage("Ошибка обновления", 5000)
        if hasattr(mw, 'show_toast'):
            mw.show_toast("Ошибка обновления", "error")

    def _fetch_service_datasets_bg(self, token, report):
        mw = self.main_window
        token.raise_if_cancelled()
        workspace_id = mw.current_workspace
        report(20, "Загрузка датасетов")
        if mw.integration:
            datasets = mw.integration.get_dataset_list(workspace_id)
        else:
            datasets = mw.client.get_datasets_in_workspace(workspace_id)
        token.raise_if_cancelled()
        return list(datasets or [])

    def _apply_service_datasets_bg(self, datasets):
        mw = self.main_window
        for ds in datasets:
            self._enrich_dataset_refresh_info(ds)
        mw.datasets = datasets
        mw.log_message(f"✓ Загружено датасетов: {len(datasets)}")
        self.update_stats(datasets)
        mw.apply_filters()
        doc_tab = getattr(mw, 'documentation_tab', None)
        if doc_tab is not None:
            doc_tab.refresh_sources()
        if mw.current_dataset:
            mw.update_dataset_details(mw.current_dataset)
        mw.status_bar.showMessage("Данные обновлены", 3000)
        mw.log_message("✓ Данные обновлены")
        mw.show_toast(f"Обновлено датасетов: {len(datasets)}", "success")
        mw.update_workflow_step()
        mw.check_refresh_watch()

    def _fetch_pbirs_reports_bg(self, token, report):
        mw = self.main_window
        token.raise_if_cancelled()
        report(20, "Загрузка отчётов PBIRS")
        reports = mw.client.get_extended_reports(include_ssrs=True)
        token.raise_if_cancelled()
        folder_items = []
        if hasattr(mw.client, 'get_folders'):
            report(80, "Загрузка структуры папок PBIRS")
            try:
                folder_items = mw.client.get_folders() or []
            except Exception as exc:
                mw.log_message(f"⚠ Не удалось загрузить список папок PBIRS: {exc}")
        token.raise_if_cancelled()
        return (reports, folder_items)

    def _apply_pbirs_reports_bg(self, payload):
        mw = self.main_window
        if isinstance(payload, tuple) and len(payload) == 2:
            reports, folder_items = payload
        else:
            reports, folder_items = payload, None
        if hasattr(mw, 'load_pbirs_reports'):
            mw.load_pbirs_reports(reports, folder_items)
        if hasattr(mw, 'apply_filters'):
            mw.apply_filters()
        doc_tab = getattr(mw, 'documentation_tab', None)
        if doc_tab is not None:
            doc_tab.refresh_sources()
        count = len(getattr(mw, 'pbirs_reports', []) or [])
        mw.status_bar.showMessage("Данные PBIRS обновлены", 3000)
        mw.log_message("✓ Данные PBIRS обновлены")
        mw.show_toast(f"Обновлено отчётов: {count}", "success")
        mw.update_workflow_step()
        mw.check_refresh_watch()

    def load_workspaces(self):
        """Загружает список рабочих областей (для service) или папок отчетов (для server)."""
        # Используем контекстный менеджер для автоматического управления прогресс-баром
        with self.progress.with_progress("Загрузка...", indeterminate=True):
            try:
                if self.main_window.current_mode == 'server':
                    self.main_window.log_message("Обновление списка папок отчетов PBIRS...")
                    self.main_window.status_bar.showMessage("Загрузка папок отчетов...")
                    
                    # Если отчеты еще не загружены, загружаем их
                    if not hasattr(self.main_window, 'pbirs_reports') or not self.main_window.pbirs_reports:
                        self.main_window.load_pbirs_reports()
                    
                    # Используем уже извлеченные папки
                    if hasattr(self.main_window, 'pbirs_folders'):
                        folders = self.main_window.pbirs_folders
                    else:
                        # Извлекаем папки из отчетов
                        from src.core.connection_pbirs import PBIRSConnectionMethods
                        extractor = PBIRSConnectionMethods(self.main_window)
                        folders = extractor._extract_folders_from_reports(self.main_window.pbirs_reports)
                        self.main_window.pbirs_folders = folders
                    
                    self.main_window.log_message(f"✓ Загружено папок: {len(folders)}")
                    
                    # Обновление комбобокса с опцией "Все папки"
                    self.main_window.workspace_combo.clear()
                    # Добавляем опцию "Все папки" в начало
                    self.main_window.workspace_combo.addItem("Все папки")
                    if folders:
                        for folder in folders:
                            self.main_window.workspace_combo.addItem(folder)
                        self.main_window.workspace_combo.setCurrentIndex(0)  # Выбираем "Все папки"
                        # Вызываем обработчик выбора папки (пока ничего)
                        # self.main_window.on_workspace_selected(0)
                    else:
                        # Если папок нет, оставляем только "Все папки"
                        pass
                    
                    self.main_window.status_bar.showMessage("Папки отчетов обновлены", 3000)
                    
                else:  # режим service или None
                    self.main_window.log_message("Обновление списка рабочих областей...")
                    self.main_window.status_bar.showMessage("Загрузка рабочих областей...")
                    
                    self.main_window.workspaces = self.main_window.client.get_workspaces()
                    self.main_window.log_message(f"✓ Загружено рабочих областей: {len(self.main_window.workspaces)}")
                    
                    # Обновление комбобокса
                    self.main_window.workspace_combo.clear()
                    if self.main_window.workspaces:
                        for ws in self.main_window.workspaces:
                            name = ws.get('name', 'Без имени')
                            self.main_window.workspace_combo.addItem(name, ws.get('id'))
                    else:
                        self.main_window.workspace_combo.addItem("Нет рабочих областей")
                    
                    # Если есть рабочие области, выбираем первую
                    if self.main_window.workspaces:
                        self.main_window.current_workspace = self.main_window.workspaces[0].get('id')
                        self.main_window.workspace_combo.setCurrentIndex(0)
                        self.main_window.load_datasets()
                    
                    self.main_window.status_bar.showMessage("Рабочие области обновлены", 3000)
                
            except Exception as e:
                self.main_window.log_message(f"✗ Ошибка загрузки: {e}")
                self.main_window.status_bar.showMessage("Ошибка загрузки", 5000)
    
    def load_datasets(self):
        """Загружает датасеты из выбранной рабочей области."""
        if not self.main_window.current_workspace:
            self.main_window.log_message("Не выбрана рабочая область")
            return
        
        # Показываем прогресс-бар в режиме с конкретным процентом (без текста, только процент)
        self.progress.show(None, indeterminate=False)
        try:
            self.main_window.log_message(
                f"Загрузка датасетов из рабочей области {self.main_window.current_workspace}..."
            )
            self.main_window.status_bar.showMessage("Загрузка датасетов...")
            
            # Определяем callback для обновления прогресса
            def update_progress(current, total, message):
                if total > 0:
                    percent = int(current / total * 100)
                else:
                    percent = 0
                # Обновляем прогресс-бар (без текста, только процент)
                self.progress.update(percent, 100, None)
                # Обновляем статус-бар
                self.main_window.status_bar.showMessage(f"Загрузка: {percent}%")
                # Принудительно обрабатываем события UI
                from PyQt5.QtWidgets import QApplication
                QApplication.processEvents()
            
            # Используем integration для получения обогащенных данных с отслеживанием прогресса
            if self.main_window.integration:
                datasets = self.main_window.integration.get_dataset_list(
                    self.main_window.current_workspace,
                    progress_callback=update_progress
                )
            else:
                datasets = self.main_window.client.get_datasets_in_workspace(self.main_window.current_workspace)
            
            # ========== ИСПРАВЛЕНИЕ: обогащаем каждый датасет актуальным nextRefreshTime ==========
            for ds in datasets:
                self._enrich_dataset_refresh_info(ds)
            
            self.main_window.datasets = datasets
            self.main_window.log_message(f"✓ Загружено датасетов: {len(datasets)}")
            
            # Обновление статистики (по всем датасетам)
            self.update_stats(datasets)
            
            # Применяем текущие фильтры для обновления таблицы и дерева
            self.main_window.apply_filters()
            
            self.main_window.status_bar.showMessage("Датасеты загружены", 3000)
            
        except Exception as e:
            self.main_window.log_message(f"✗ Ошибка загрузки датасетов: {e}")
            self.main_window.status_bar.showMessage("Ошибка загрузки", 5000)
        finally:
            self.progress.hide()   # скрываем прогресс-бар после завершения
    
    def load_test_data(self):
        """Загружает тестовые данные (демо-режим) для скриншотов и проверок."""
        mw = self.main_window
        try:
            mw.log_message("Загрузка тестовых данных (демо-режим)...")
            mw.status_bar.showMessage("Загрузка тестовых данных...")

            from src.test_data.generator import (
                DEMO_WORKSPACE_ID,
                generate_demo_datasets,
                generate_demo_pbirs_reports,
                generate_demo_workspaces,
            )

            if mw.current_mode == 'server':
                from src.utils.pbirs_data_enricher import enrich_reports_list
                from src.utils.pbirs_formatter import format_datetime
                reports = enrich_reports_list(generate_demo_pbirs_reports())
                mw.pbirs_reports = reports
                # Строим данные источников, чтобы демо-режим заполнял вкладку «Источники»
                sources_data = []
                for report in reports:
                    for ds in report.get('DataSourcesList', []) or []:
                        if ds is None:
                            continue
                        data_model = ds.get('DataModelDataSource', {}) or {}
                        username = data_model.get('Username', '') if isinstance(data_model, dict) else ''
                        kind = data_model.get('Kind', '') if isinstance(data_model, dict) else ''
                        created_raw = ds.get('CreatedDate', '')
                        modified_raw = ds.get('ModifiedDate', '')
                        sources_data.append({
                            'Folder': report.get('FolderDisplay', '/'),
                            'ReportName': report.get('Name', 'Без имени'),
                            'ReportId': report.get('Id', ''),
                            'DataSource': ds.get('Name', 'Без имени'),
                            'ConnectionString': ds.get('ConnectionString', ''),
                            'DataSourceType': ds.get('DataSourceType', 'Unknown'),
                            'Username': username,
                            'Kind': kind,
                            'CreatedDate': created_raw,
                            'CreatedDateFormatted': format_datetime(created_raw) if created_raw else '',
                            'ModifiedDate': modified_raw,
                            'ModifiedDateFormatted': format_datetime(modified_raw) if modified_raw else '',
                            'NextRunDisplay': report.get(
                                'NextRunDisplayDetailed',
                                report.get('NextRunDisplay', 'Не запланировано'),
                            ),
                        })
                mw.pbirs_sources_data = sources_data
                folders = mw.pbirs_operations._extract_folders_from_reports(reports)
                mw.pbirs_folders = folders
                if hasattr(mw, 'update_folders_combo'):
                    mw.update_folders_combo(folders)
                mw.workspace_combo.setEnabled(True)
                mw.apply_filters()
                mw.log_message(
                    f"✓ Тестовые данные PBIRS: отчётов {len(reports)}, "
                    f"папок {len(folders)}"
                )
                mw.status_bar.showMessage("Тестовые данные загружены", 3000)
                return

            workspaces = generate_demo_workspaces()
            datasets = generate_demo_datasets()
            for ds in datasets:
                self._enrich_dataset_refresh_info(ds)

            mw.workspaces = workspaces
            mw.current_workspace = DEMO_WORKSPACE_ID
            if hasattr(mw, 'workspace_combo') and mw.workspace_combo is not None:
                mw.workspace_combo.blockSignals(True)
                try:
                    mw.workspace_combo.clear()
                    for ws in workspaces:
                        mw.workspace_combo.addItem(ws.get('name', 'Без имени'), ws.get('id'))
                    mw.workspace_combo.setCurrentIndex(0)
                finally:
                    mw.workspace_combo.blockSignals(False)
                mw.workspace_combo.setEnabled(True)

            mw.datasets = datasets
            mw.log_message(f"✓ Загружено тестовых датасетов: {len(datasets)}")

            self.update_stats(datasets)
            mw.apply_filters()

            mw.status_bar.showMessage("Тестовые данные загружены", 3000)

        except Exception as e:
            mw.log_message(f"✗ Ошибка загрузки тестовых данных: {e}")
            mw.status_bar.showMessage("Ошибка загрузки тестовых данных", 5000)
    
    def update_dataset_table(self, datasets):
        """Обновляет таблицу датасетов."""
        table = self.main_window.dataset_table
        self.main_window._updating_tables = True
        try:
            self._fill_dataset_table(table, datasets)
        finally:
            self.main_window._updating_tables = False

    def _fill_dataset_table(self, table, datasets):
        from src.utils.report_links import CLOUD_TYPE_LABELS, cloud_object_rows
        type_filter = getattr(self.main_window, 'cloud_type_filter', 'report')
        all_rows = cloud_object_rows(datasets)
        rows = cloud_object_rows(datasets, type_filter=type_filter)
        table.setRowCount(len(rows))
        for row, cloud_row in enumerate(rows):
            ds = cloud_row['dataset']
            name = cloud_row['name']
            row_type = CLOUD_TYPE_LABELS.get(cloud_row['type'], '')
            # Получаем ID рабочей области из разных возможных ключей
            workspace_id = ds.get('workspaceId') or ds.get('workspace_id', '')
            workspace = self.main_window.get_workspace_name(workspace_id)
            dataset_id = ds.get('id', '') or ds.get('datasetId', '')
            status = ds.get('status', 'unknown')
            # Преобразуем статус "unknown" в "в процессе обновления" для отображения
            if status.lower() == 'unknown':
                status = 'в процессе обновления'
            from src.utils.ru_labels import ru_status
            status = ru_status(status)
            last_refresh = ds.get('lastRefreshTime', 'никогда')
            # ========== ИСПРАВЛЕНИЕ: теперь nextRefreshTime уже обогащён ==========
            next_refresh = ds.get('nextRefreshTime', 'не запланировано')
            
            # Определяем статус автоматического обновления
            auto_refresh_status = "Неизвестно"
            refresh_schedule = ds.get('refresh_schedule', {})
            enabled = None
            if isinstance(refresh_schedule, dict):
                enabled = refresh_schedule.get('enabled')
                if enabled is True:
                    auto_refresh_status = "Включено"
                elif enabled is False:
                    auto_refresh_status = "Выключено"
                elif 'days' in refresh_schedule or 'times' in refresh_schedule:
                    auto_refresh_status = "Настроено"
            
            # Колонка 0: отметка строки (галочка)
            from PyQt5.QtCore import Qt as _Qt
            mark_item = QTableWidgetItem("")
            mark_item.setFlags(_Qt.ItemIsUserCheckable | _Qt.ItemIsEnabled | _Qt.ItemIsSelectable)
            mark_item.setCheckState(
                _Qt.Checked if dataset_id in self.main_window.marked_ids else _Qt.Unchecked
            )
            table.setItem(row, 0, mark_item)

            table.setItem(row, 1, QTableWidgetItem(name))
            table.setItem(row, 2, QTableWidgetItem(workspace))
            table.setItem(row, 3, QTableWidgetItem(dataset_id))
            table.setItem(row, 4, QTableWidgetItem(status))
            table.setItem(row, 5, QTableWidgetItem(last_refresh))
            table.setItem(row, 6, QTableWidgetItem(next_refresh))
            table.setItem(row, 7, QTableWidgetItem(auto_refresh_status))

            # Колонка 8: тип объекта (отчёт или датасет)
            type_item = QTableWidgetItem(row_type)
            if cloud_row.get('report') is not None:
                type_item.setToolTip(
                    f"Отчёт: {name} (датасет: {ds.get('name', '')})"
                )
            else:
                type_item.setToolTip(f"Датасет: {name}")
            table.setItem(row, 8, type_item)

            # Колонка 9: прямая ссылка на отчёт или датасет в Power BI
            try:
                url = (cloud_row.get('url')
                       or self.main_window.get_dataset_url(ds) or '')
            except Exception:
                url = ''
            url_item = QTableWidgetItem("Открыть" if url else "")
            if url:
                url_item.setData(_Qt.UserRole, url)
                url_item.setToolTip(url)
                url_item.setForeground(QBrush(ThemeColors.get_link_color(self.main_window.current_theme)))
                font = url_item.font()
                font.setUnderline(True)
                url_item.setFont(font)
            table.setItem(row, 9, url_item)

            # Числа и даты — по правому краю, название — по левому
            for _col in (5, 6):
                date_item = table.item(row, _col)
                if date_item:
                    date_item.setTextAlignment(_Qt.AlignRight | _Qt.AlignVCenter)

            # Статус — «пилюля» (бейдж с закруглением)
            status_item = table.item(row, 4)
            if status_item:
                status_item.setData(PILL_ROLE, ThemeColors.dataset_status_kind(ds))
                from src.utils.refresh_info import (
                    build_status_tooltip, extract_cloud_refresh_info,
                )
                _refresh_error, _refresh_duration = extract_cloud_refresh_info(ds)
                status_item.setToolTip(build_status_tooltip(
                    status, _refresh_error, _refresh_duration))

            # Спокойный статус: без сплошной заливки, цветная полоса 4 px слева
            kind = ThemeColors.dataset_row_kind(ds)
            if kind in ('error', 'disabled', 'no_schedule'):
                name_item = table.item(row, 1)
                if name_item:
                    name_item.setIcon(make_strip_icon(
                        ThemeColors.get_status_color(kind, self.main_window.current_theme)
                    ))
        
        # Счётчик «Показано N из M» и пустое состояние
        total = len(getattr(self.main_window, 'datasets', []) or [])
        count_label = getattr(self.main_window, 'dataset_count_label', None)
        if count_label is not None:
            total_rows = len(cloud_object_rows(
                getattr(self.main_window, 'datasets', []) or []))
            count_label.setText(
                f"Показано объектов: {len(rows)} из {total_rows}"
            )
        stack = getattr(self.main_window, 'dataset_stack', None)
        if stack is not None:
            if rows:
                stack.setCurrentIndex(1)
            else:
                empty = self.main_window.dataset_empty
                if getattr(self.main_window, '_connected', False) or total > 0:
                    empty.set_state('not_found' if total > 0 else 'no_data')
                else:
                    empty.set_state('disconnected')
                stack.setCurrentIndex(0)
        
        # Обновляем комбобокс выбора датасета на вкладке детали
        self.main_window.update_details_dataset_combo(datasets)
    
    def update_stats(self, datasets):
        """Обновляет статистику."""
        from src.utils.stats_calculator import calc_refresh_state, format_duration
        total = len(datasets)
        # Считаем датасеты с включенным автообновлением (refresh_schedule.enabled == True)
        enabled = 0
        for ds in datasets:
            refresh_schedule = ds.get('refresh_schedule', {})
            if isinstance(refresh_schedule, dict) and refresh_schedule.get('enabled') is True:
                enabled += 1
        failed = sum(1 for ds in datasets if ds.get('status', '').lower() == 'failed')
        
        # Время получения данных (текущее время)
        last_update = self._format_datetime_for_display(datetime.now())
        
        # Статистика за текущие сутки и состояние расписаний
        stats = calc_refresh_state(datasets, 'service')
        cards = getattr(self.main_window, 'kpi_cards', {})
        if cards:
            if 'total' in cards:
                cards['total'].set_value(str(total))
                cards['total'].set_tooltip(
                    f"Все датасеты. С обновлением: {enabled}. Обновлено: {last_update}"
                )
            if 'refreshed' in cards:
                cards['refreshed'].set_value(str(stats['refreshed']))
            if 'errors' in cards:
                cards['errors'].set_value(str(failed))
            if 'no_schedule' in cards:
                cards['no_schedule'].set_value(str(stats['no_schedule']))
            if 'today' in cards:
                cards['today'].set_value(f"{stats['today_ok']} / {stats['today_failed']}")
                cards['today'].set_tooltip(
                    f"Сегодня OK: {stats['today_ok']} / ошибок: {stats['today_failed']}"
                )
            if 'duration' in cards:
                cards['duration'].set_value(format_duration(stats['avg_duration_sec']))
        if hasattr(self.main_window, 'notify_operations'):
            try:
                self.main_window.notify_operations.check_errors(datasets)
            except Exception:
                pass

    def update_history_table(self, dataset):
        """Заполняет вкладку «История» историей обновлений выбранного датасета."""
        table = getattr(self.main_window, 'history_table', None)
        if table is None:
            return
        table.setRowCount(0)
        if not dataset:
            label = getattr(self.main_window, 'history_dataset_label', None)
            if label is not None:
                label.setText('—')
            return
        label = getattr(self.main_window, 'history_dataset_label', None)
        if label is not None:
            label.setText(str(dataset.get('name', 'Без имени')))
        history = []
        try:
            integration = getattr(self.main_window, 'integration', None)
            dataset_id = dataset.get('id')
            workspace_id = (dataset.get('workspaceId') or dataset.get('workspace_id')
                            or self.main_window.current_workspace)
            # У тестовых данных история встроена в датасет: к API не обращаемся,
            # иначе приложение само запускает вход в Power BI.
            use_api = not dataset.get('demo') and integration is not None
            if use_api and dataset_id and workspace_id:
                history = integration.get_refresh_history(dataset_id, workspace_id, limit=100) or []
            elif dataset.get('history'):
                history = list(dataset.get('history') or [])
        except Exception as e:
            self.main_window.log_message(f"Не удалось загрузить историю обновлений: {e}")
            history = list(dataset.get('history') or []) if dataset else []
        table.setRowCount(len(history))
        for row, entry in enumerate(history):
            start = entry.get('startTimeLocal') or entry.get('startTime') or '—'
            end = entry.get('endTimeLocal') or entry.get('endTime') or '—'
            status = entry.get('status', '')
            rtype = entry.get('refreshType', '')
            from src.utils.refresh_info import (
                build_status_tooltip, extract_refresh_duration,
                extract_refresh_error_details,
            )
            from src.utils.stats_calculator import format_duration
            from src.utils.ru_labels import format_history_time, ru_status, ru_type
            duration_sec = extract_refresh_duration(entry)
            duration = (format_duration(duration_sec)
                        if duration_sec is not None else '—')
            error_details = extract_refresh_error_details(entry)
            table.setItem(row, 0, QTableWidgetItem(format_history_time(start)))
            table.setItem(row, 1, QTableWidgetItem(format_history_time(end)))
            status_text = ru_status(status)
            status_item = QTableWidgetItem(status_text)
            status_item.setToolTip(build_status_tooltip(
                status_text, error_details, duration_sec))
            table.setItem(row, 2, status_item)
            table.setItem(row, 3, QTableWidgetItem(ru_type(rtype)))
            table.setItem(row, 4, QTableWidgetItem(str(duration)))
    
    def get_workspace_name(self, workspace_id):
        """Возвращает имя рабочей области по ID."""
        for ws in self.main_window.workspaces:
            if ws.get('id') == workspace_id:
                return ws.get('name', 'Без имени')
        return workspace_id
    
    def get_schedule_display_for_dataset(self, dataset):
        """
        Обновляет nextRefreshTime в dataset и возвращает строки для блока расписания.

        Returns:
            Кортеж (schedule_text, auto_refresh_status, next_refresh, enabled).
        """
        self._enrich_dataset_refresh_info(dataset)
        next_refresh = dataset.get('nextRefreshTime', 'не запланировано')

        refresh_schedule = dataset.get('refresh_schedule', {})
        schedule_text = 'не настроено'
        auto_refresh_status = 'Неизвестно'
        enabled = None
        schedule_times_local = []

        if isinstance(refresh_schedule, dict) and refresh_schedule:
            enabled = refresh_schedule.get('enabled')
            if enabled is True:
                auto_refresh_status = 'Включено'
            elif enabled is False:
                auto_refresh_status = 'Выключено'
            else:
                auto_refresh_status = 'Настроено (статус неизвестен)'

            days = refresh_schedule.get('days', [])
            times = refresh_schedule.get('times', [])
            timezone = refresh_schedule.get('localTimeZoneId', '')

            if days and times:
                from src.utils.ru_labels import ru_timezone, ru_weekday
                if isinstance(days, list):
                    days_str = ', '.join(ru_weekday(d) for d in days)
                else:
                    days_str = ru_weekday(days)
                times_str = ', '.join(times) if isinstance(times, list) else str(times)
                schedule_text = f'Дни: {days_str}\nВремя: {times_str}'
                if timezone:
                    schedule_text += f'\nЧасовой пояс: {ru_timezone(timezone)}'
                if enabled is not None:
                    schedule_text += f'\nСтатус: {"Включено" if enabled else "Выключено"}'

                from_offset = _timezone_id_offset(timezone)
                to_offset = _system_offset_hours()
                schedule_times_local = self._convert_schedule_times(
                    times, from_offset, to_offset
                )
                schedule_text += f'\nМестное время: {", ".join(schedule_times_local)}'
            else:
                schedule_text = 'расписание не настроено'
        else:
            auto_refresh_status = 'Не настроено'

        if enabled is False:
            next_refresh = "N/A"
        elif enabled is True and schedule_times_local and next_refresh in ('не запланировано', ''):
            current_time = datetime.now()
            next_refresh_dt = self._calculate_next_refresh(schedule_times_local, current_time)
            if next_refresh_dt:
                next_refresh = self._format_datetime_for_display(next_refresh_dt)

        return schedule_text, auto_refresh_status, next_refresh, enabled

    def update_dataset_details(self, dataset):
        """Обновляет детальную информацию о выбранном датасете."""
        if not dataset:
            return
        
        name = dataset.get('name', 'Без имени')
        dataset_id = dataset.get('id', 'N/A')
        workspace_id = dataset.get('workspaceId') or dataset.get('workspace_id', '')
        workspace_name = self.main_window.get_workspace_name(workspace_id)
        from src.utils.ru_labels import ru_status, ru_type
        status = dataset.get('status', 'unknown')
        # Преобразуем статус "unknown" в "в процессе обновления" для отображения
        if status.lower() == 'unknown':
            status = 'в процессе обновления'
        status = ru_status(status)
        last_refresh = dataset.get('lastRefreshTime', 'никогда')
        schedule_text, auto_refresh_status, next_refresh, enabled = (
            self.get_schedule_display_for_dataset(dataset)
        )
        
        # Получаем информацию о последнем обновлении
        from src.utils.refresh_info import (
            build_status_tooltip, extract_refresh_duration,
            extract_refresh_error_details,
        )
        from src.utils.stats_calculator import format_duration
        last_refresh_info = dataset.get('last_refresh', {})
        last_refresh_details = 'нет данных'
        refresh_error = ''
        refresh_duration = None
        if isinstance(last_refresh_info, dict) and last_refresh_info:
            refresh_error = extract_refresh_error_details(last_refresh_info)
            refresh_duration = extract_refresh_duration(last_refresh_info)
            end_time = last_refresh_info.get('endTime', '')
            refresh_status = last_refresh_info.get('status', '')
            refresh_type = last_refresh_info.get('refreshType', '')
            
            details_parts = []
            if end_time:
                # Переводим endTime в местный часовой пояс системы
                try:
                    from datetime import datetime as dt
                    utc_dt = dt.fromisoformat(end_time.replace('Z', '+00:00'))
                    if utc_dt.tzinfo is None:
                        utc_dt = utc_dt.replace(tzinfo=None).astimezone()
                    else:
                        utc_dt = utc_dt.astimezone()
                    local_dt_rounded = utc_dt.replace(second=0, microsecond=0)
                    formatted = local_dt_rounded.strftime('%d.%m.%Y %H:%M')
                    details_parts.append(f'Время: {formatted} (местное время)')
                    # Обновляем last_refresh для отображения в основном поле
                    last_refresh = formatted
                except Exception:
                    details_parts.append(f'Время: {end_time}')
            if refresh_status:
                details_parts.append(f'Статус: {ru_status(refresh_status)}')
            if refresh_type:
                details_parts.append(f'Тип: {ru_type(refresh_type)}')
            if refresh_duration is not None:
                details_parts.append(f'Время работы: {format_duration(refresh_duration)}')
            base_details = '; '.join(details_parts)
            if refresh_error:
                error_lines = refresh_error.splitlines()
                if len(error_lines) == 1:
                    base_details += f"\nПричина ошибки: {error_lines[0]}"
                else:
                    base_details += (
                        "\nПричина ошибки:\n" + "\n".join(error_lines)
                    )
            base_details = base_details.lstrip('\n')
            if base_details:
                last_refresh_details = base_details
        
        # Обновляем поля деталей
        self.main_window.detail_name.setText(name)
        self.main_window.detail_id.setText(dataset_id)
        self.main_window.detail_workspace.setText(workspace_name)
        self.main_window.detail_refresh_status.setText(status)
        self.main_window.detail_refresh_status.setToolTip(
            build_status_tooltip(status, refresh_error, refresh_duration))
        self.main_window.detail_last_refresh.setText(last_refresh)
        self.main_window.detail_next_refresh.setText(next_refresh)
        self.main_window.detail_schedule.setText(schedule_text)
        
        # Добавляем информацию о статусе автоматического обновления
        # Создаем или используем существующие поля, если они есть
        if hasattr(self.main_window, 'detail_auto_refresh'):
            self.main_window.detail_auto_refresh.setText(auto_refresh_status)
        
        # Добавляем информацию о последнем обновлении (детали)
        if hasattr(self.main_window, 'detail_last_refresh_details'):
            self.main_window.detail_last_refresh_details.setText(last_refresh_details)
        
        # Обновляем статус кнопок в зависимости от состояния автообновления
        # enabled может быть True (включено), False (выключено), None (не настроено)
        if enabled is True:
            # Автообновление включено - кнопка "Включить" неактивна, "Выключить" активна
            self.main_window.enable_btn.setEnabled(False)
            self.main_window.disable_btn.setEnabled(True)
        else:
            # Автообновление выключено или не настроено - кнопка "Включить" активна, "Выключить" неактивна
            self.main_window.enable_btn.setEnabled(True)
            self.main_window.disable_btn.setEnabled(False)
        
        # Кнопка ручного обновления активна, если датасет поддерживает обновление
        is_refreshable = dataset.get('isRefreshable', False)
        self.main_window.manual_refresh_btn.setEnabled(is_refreshable)
        if hasattr(self.main_window, 'edit_schedule_btn'):
            self.main_window.edit_schedule_btn.setEnabled(True)
        
        # Загружаем расписание в UI элементы управления (если они существуют)
        refresh_schedule = dataset.get('refresh_schedule', {})
        if hasattr(self.main_window, 'load_schedule_to_ui'):
            self.main_window.load_schedule_to_ui(refresh_schedule)

        # Обновляем вкладку «История» для выбранного датасета
        self.update_history_table(dataset)