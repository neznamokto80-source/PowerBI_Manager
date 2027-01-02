#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Модуль для операций, специфичных для Power BI Report Server.
Содержит методы для подключения, загрузки отчётов, управления папками и источниками данных.
"""

import logging
import os
import tempfile
import traceback
from typing import List, Dict, Any, Optional

from PyQt5.QtWidgets import QMessageBox, QFileDialog, QInputDialog
from PyQt5.QtCore import Qt

from src.core.powerbi_report_server_client import PowerBIReportServerClient
from src.core.connection_manager import ConnectionManager
from src.operations.base_operations import BaseOperations
from src.utils.pbirs_data_enricher import enrich_reports_list, extract_data_sources_for_table
from src.utils.pbirs_formatter import format_datetime
from src.utils.pbix_to_pbit import PbixToPbitError, convert_pbix_to_pbit
from src.utils.background import run_in_background
from src.utils.http_retry import check_host_available
from src.docgen import PbitParseError, generate_documentation

logger = logging.getLogger(__name__)


def _safe_filename(name: str) -> str:
    """Убирает недопустимые символы из имени файла."""
    name = str(name or 'report').strip() or 'report'
    for ch in '<>:"/\\|?*':
        name = name.replace(ch, '_')
    return name.rstrip(' .') or 'report'


class PBIRSOperations(BaseOperations):
    """Операции для работы с Power BI Report Server."""
    
    def __init__(self, main_window):
        """
        Инициализация операций PBIRS.
        
        Args:
            main_window: Экземпляр главного окна
        """
        super().__init__(main_window)
        self._upload_in_progress = False
    
    def initialize_backend_pbirs(self, server_url: str, username: str = None, password: str = None):
        """
        Инициализация бэкенда для Power BI Report Server.
        
        Args:
            server_url: Базовый URL сервера (например, http://PBIRSServer/Reports)
            username: Имя пользователя для NTLM аутентификации
            password: Пароль для NTLM аутентификации
        """
        try:
            # Создаем клиент PBIRS
            client = PowerBIReportServerClient(
                server_url=server_url,
                username=username,
                password=password,
                use_session=True,
                debug_data_path=self.main_window.debug_data_path if hasattr(self.main_window, 'debug_data_path') else None
            )
            
            # Проверяем подключение
            if not client.test_connection():
                raise ConnectionError("Не удалось подключиться к серверу PBIRS")
            
            # Сохраняем клиент в главном окне
            self.main_window.client = client
            self.main_window.refresh_manager = None  # Для PBIRS менеджер обновлений не используется
            self.main_window.data_provider = None
            
            # Инициализируем менеджер подключений (синглтон)
            self.main_window.connection_manager = ConnectionManager()
            
            # Устанавливаем режим server
            self.main_window.current_mode = 'server'
            
            # Обновляем UI
            self.main_window.update_ui_for_connected_state()
            self.main_window._update_workspace_group_title()
            self.main_window.update_tabs_visibility()
            
            self.main_window.log_message(f"✓ Подключено к Power BI Report Server: {server_url}")
            
            # Автоматически загружаем отчеты после подключения
            self.load_pbirs_reports()
            
            return True
            
        except Exception as e:
            logger.error(f"Ошибка инициализации бэкенда PBIRS: {e}")
            self.main_window.log_message(f"✗ Ошибка подключения к PBIRS: {e}")
            QMessageBox.critical(self.main_window, "Ошибка подключения", 
                                f"Не удалось подключиться к Power BI Report Server:\n{str(e)}")
            return False
    
    def connect_to_powerbi_report_server(self):
        """Подключение к Power BI Report Server с запросом параметров."""
        from PyQt5.QtWidgets import QInputDialog, QLineEdit
        
        # Запрашиваем URL сервера
        server_url, ok = QInputDialog.getText(
            self.main_window,
            "Подключение к Power BI Report Server",
            "Введите URL сервера (например, http://PBIRSServer/Reports):",
            QLineEdit.EchoMode.Normal,
            "http://localhost/Reports"
        )
        
        if not ok or not server_url.strip():
            return
        
        # Запрашиваем тип авторизации через выпадающий список
        auth_options = ["Авторизация Windows", "Ввести данные"]
        auth_choice, ok_auth = QInputDialog.getItem(
            self.main_window,
            "Тип авторизации",
            "Выберите тип авторизации:",
            auth_options,
            0,  # индекс по умолчанию (Авторизация Windows)
            False  # не редактируемый
        )
        
        if not ok_auth:
            return  # пользователь отменил
        
        username = None
        password = None
        
        if auth_choice == "Ввести данные":
            # Запрашиваем учетные данные
            username, ok1 = QInputDialog.getText(
                self.main_window, "Учетные данные", "Имя пользователя (домен\\пользователь):"
            )
            if ok1 and username:
                password, ok2 = QInputDialog.getText(
                    self.main_window, "Учетные данные", "Пароль:", QLineEdit.EchoMode.Password
                )
                if not ok2:
                    password = None
        
        ok, message = check_host_available(server_url.strip())
        if not ok:
            self.main_window.log_message(f"✗ {message}")
            QMessageBox.warning(
                self.main_window, "Ошибка подключения",
                "Не удалось подключиться к серверу PBIRS.\n" + message
            )
            return False
        # Инициализируем бэкенд
        return self.initialize_backend_pbirs(server_url.strip(), username, password)
    
    def load_pbirs_reports(self, reports=None, folder_items=None):
        """Загружает отчеты Power BI Report Server с расширенными данными (источники, расписания)."""
        if not self.main_window.client or not hasattr(self.main_window.client, 'get_extended_reports'):
            return
        
        try:
            # В фоновом режиме готовый список передаётся сюда
            if reports is None:
                reports = self.main_window.client.get_extended_reports(include_ssrs=True)
            self.main_window.log_message(f"✓ Загружено отчетов Power BI Report Server: {len(reports)}")
            
            # Обогащаем данные отчетов (добавляем вычисляемые поля)
            enriched_reports = enrich_reports_list(reports)
            
            # Сохраняем обогащенные отчеты для использования в UI
            self.main_window.pbirs_reports = enriched_reports
            
            # Собираем папки с сервера (включая пустые) и из отчётов
            from src.utils.pbirs_folders import extract_folder_paths
            if folder_items is None:
                folder_items = self._fetch_pbirs_folders()
            folders = extract_folder_paths(folder_items, enriched_reports)
            self.main_window.pbirs_folders = folders
            # Вызываем метод обновления UI (если он существует)
            if hasattr(self.main_window, 'update_folders_combo'):
                self.main_window.update_folders_combo(folders)
            else:
                # Логируем папки
                self.main_window.log_message(f"  Найдено папок: {len(folders)}")
                for folder in folders[:10]:
                    self.main_window.log_message(f"    - {folder}")
            
            # Временно выводим информацию в лог
            for i, report in enumerate(enriched_reports[:5]):  # Первые 5 отчетов
                name = report.get('Name', 'Без имени')
                report_id = report.get('Id', 'N/A')
                sources = report.get('DataSourcesBrief', 'Нет источников')
                self.main_window.log_message(f"  {i+1}. {name} (ID: {report_id[:20]}...) - {sources}")
            
            if len(enriched_reports) > 5:
                self.main_window.log_message(f"  ... и еще {len(enriched_reports) - 5} отчетов")
            
            # Формируем данные для вкладки источников (ДО применения фильтров)
            sources_data = []
            for report in enriched_reports:
                folder = report.get('FolderDisplay', '/')
                report_name = report.get('Name', 'Без имени')
                data_sources = report.get('DataSourcesList', [])
                for ds in data_sources:
                    if ds is None:
                        continue
                    # Извлекаем имя источника данных, гарантируя, что это строка
                    ds_name = ds.get('Name', 'Без имени')
                    if not isinstance(ds_name, str):
                        ds_name = str(ds_name)
                    # Извлекаем Username и Kind из вложенного объекта DataModelDataSource
                    data_model = ds.get('DataModelDataSource', {})
                    if isinstance(data_model, dict):
                        username = data_model.get('Username', '')
                        kind = data_model.get('Kind', '')
                    else:
                        username = ''
                        kind = ''
                    # Извлекаем даты из корня источника данных
                    created_date_raw = ds.get('CreatedDate', '')
                    modified_date_raw = ds.get('ModifiedDate', '')
                    created_date_formatted = format_datetime(created_date_raw) if created_date_raw else ''
                    modified_date_formatted = format_datetime(modified_date_raw) if modified_date_raw else ''
                    source_item = {
                        'Folder': folder,
                        'ReportName': report_name,
                        'ReportId': report.get('Id', ''),
                        'DataSource': ds_name,
                        'ConnectionString': ds.get('ConnectionString', ''),
                        'DataSourceType': ds.get('DataSourceType', 'Unknown'),
                        'Username': username,
                        'Kind': kind,
                        'CreatedDate': created_date_raw,
                        'CreatedDateFormatted': created_date_formatted,
                        'ModifiedDate': modified_date_raw,
                        'ModifiedDateFormatted': modified_date_formatted,
                        'NextRunDisplay': report.get('NextRunDisplayDetailed', report.get('NextRunDisplay', 'Не запланировано'))
                    }
                    sources_data.append(source_item)
            
            # Сохраняем данные источников для использования в UI
            self.main_window.pbirs_sources_data = sources_data
            
            # Применяем фильтры (папка + чекбоксы) ко всем PBIRS-вкладкам
            if hasattr(self.main_window, 'apply_filters'):
                self.main_window.apply_filters()
            else:
                # Резервный вариант: обновляем таблицу отчётов напрямую
                if hasattr(self.main_window, 'update_pbirs_reports_table'):
                    selected_folder = None
                    if hasattr(self.main_window, 'workspace_combo') and self.main_window.workspace_combo.count() > 0:
                        selected_folder = self.main_window.workspace_combo.currentText()
                    name_filter = None
                    if hasattr(self.main_window, 'get_shared_report_name_filter'):
                        name_filter = self.main_window.get_shared_report_name_filter() or None
                    self.main_window.update_pbirs_reports_table(enriched_reports, selected_folder, name_filter)
            
            self.main_window.log_message("✓ Таблицы PBIRS обновлены с применением фильтров")
            self._notify_pbirs_changes(enriched_reports)
            doc_tab = getattr(self.main_window, 'documentation_tab', None)
            if doc_tab is not None:
                doc_tab.refresh_sources()
            
            # Заполняем комбобокс фильтра источников данных уникальными значениями
            if hasattr(self.main_window, 'pbirs_sources_source_filter'):
                combo = self.main_window.pbirs_sources_source_filter
                combo.clear()
                combo.addItem("Все источники")
                # Собираем уникальные ConnectionString
                unique_connections = set()
                for source_item in sources_data:
                    connection_string = source_item.get('ConnectionString', '')
                    if connection_string:
                        # Убедимся, что connection_string - строка (хэшируемый тип)
                        if not isinstance(connection_string, str):
                            try:
                                connection_string = str(connection_string)
                            except Exception:
                                # Если не удается преобразовать, пропускаем
                                self.main_window.log_message(f"⚠ Невозможно преобразовать ConnectionString: {type(connection_string)}")
                                continue
                        unique_connections.add(connection_string)
                for conn_string in sorted(unique_connections):
                    # Обрезаем длинные строки для отображения в комбобоксе
                    display_string = conn_string
                    if len(display_string) > 100:
                        display_string = display_string[:97] + '...'
                    combo.addItem(display_string)
                    # Сохраняем полный ConnectionString в userData
                    combo.setItemData(combo.count() - 1, conn_string, Qt.UserRole)
                self.main_window.log_message(f"  Заполнен фильтр источников данных: {len(unique_connections)} уникальных значений")
            
            # Заполняем комбобокс фильтра пользователей уникальными значениями
            if hasattr(self.main_window, 'pbirs_sources_user_filter'):
                combo = self.main_window.pbirs_sources_user_filter
                combo.clear()
                combo.addItem("Все пользователи")
                # Собираем уникальные Username
                unique_users = set()
                for source_item in sources_data:
                    username = source_item.get('Username', '')
                    if username:
                        if not isinstance(username, str):
                            try:
                                username = str(username)
                            except Exception:
                                continue
                        unique_users.add(username)
                for username in sorted(unique_users):
                    combo.addItem(username)
                self.main_window.log_message(f"  Заполнен фильтр пользователей: {len(unique_users)} уникальных значений")
            
            # Заполняем комбобокс фильтра типов (Kind) уникальными значениями
            if hasattr(self.main_window, 'pbirs_sources_kind_filter'):
                combo = self.main_window.pbirs_sources_kind_filter
                combo.blockSignals(True)
                combo.clear()
                combo.addItem("Все типы")
                # Собираем уникальные Kind
                unique_kinds = set()
                for source_item in sources_data:
                    kind = source_item.get('Kind', '')
                    if kind:
                        if not isinstance(kind, str):
                            try:
                                kind = str(kind)
                            except Exception:
                                continue
                        unique_kinds.add(kind)
                for kind in sorted(unique_kinds):
                    combo.addItem(kind)
                combo.blockSignals(False)
                self.main_window.log_message(f"  Заполнен фильтр типов: {len(unique_kinds)} уникальных значений")
            
            # Обновляем таблицу детальной информации PBIRS
            if hasattr(self.main_window, 'update_pbirs_details_table'):
                # Сохраняем данные для фильтрации
                self.main_window.pbirs_details_data = enriched_reports
                # Общий фильтр по названию отчёта (единый для всех вкладок)
                name_filter = None
                if hasattr(self.main_window, 'get_shared_report_name_filter'):
                    name_filter = self.main_window.get_shared_report_name_filter() or None
                self.main_window.update_pbirs_details_table(enriched_reports, name_filter)
                self.main_window.log_message("✓ Таблица деталей PBIRS обновлена")
            
            # Комбобокс выбора отчёта на вкладке «Детали PBIRS» обновляется
            # в apply_filters с учётом единого фильтра по названию и папки.
            
        except Exception as e:
            self.main_window.log_message(f"✗ Ошибка при загрузке отчетов PBIRS: {e}")
            self.main_window.log_message(f"Детали ошибки: {traceback.format_exc()}")
    
    def _fetch_pbirs_folders(self) -> list:
        """Загружает реальные папки каталога с сервера (включая пустые)."""
        client = getattr(self.main_window, 'client', None)
        if client is None or not hasattr(client, 'get_folders'):
            return []
        try:
            return client.get_folders() or []
        except Exception as e:
            self.main_window.log_message(
                f"⚠ Не удалось загрузить список папок PBIRS: {e}"
            )
            return []

    def _extract_folders_from_reports(self, reports: list) -> list:
        """Извлекает уникальные папки из списка отчетов PBIRS."""
        from src.utils.pbirs_folders import extract_folder_paths
        return extract_folder_paths([], reports)

    def get_report_data_sources_for_table(self, report_id: str) -> str:
        """
        Получает источники данных для отчёта и форматирует их для отображения в таблице.
        
        Args:
            report_id: ID отчета
        
        Returns:
            Строка с перечислением источников данных
        """
        if not hasattr(self.main_window.client, 'get_report_data_sources'):
            return "Нет данных"
        
        try:
            data_sources = self.main_window.client.get_report_data_sources(report_id)
            if not data_sources:
                return "Нет источников"
            
            # Формируем строку с именами источников
            names = []
            for ds in data_sources[:3]:  # Ограничим тремя источниками
                name = ds.get('Name', 'Без имени')
                ds_type = ds.get('DataSourceType', '')
                if ds_type:
                    names.append(f"{name} ({ds_type})")
                else:
                    names.append(name)
            
            result = ", ".join(names)
            if len(data_sources) > 3:
                result += f" ... (+{len(data_sources) - 3})"
            return result
        except Exception:
            return "Ошибка загрузки"
    
    def _update_pbirs_details_report_combo(self, reports):
        """
        Синхронизирует вкладку «Детали PBIRS» со списком отчётов.

        Комбобокса выбора больше нет: показывается текущий отчёт, если он
        прошёл фильтр, иначе первый подходящий; если отчётов нет — поля пустые.
        """
        reports = list(reports or [])
        current = getattr(self.main_window, 'current_pbirs_report', None)
        current_id = current.get('Id') if isinstance(current, dict) else None
        chosen = None
        if current_id:
            for report in reports:
                if report.get('Id') == current_id:
                    chosen = report
                    break
        if chosen is None and reports:
            chosen = reports[0]
        self.main_window.current_pbirs_report = chosen
        ui_ops = getattr(self.main_window, 'ui_operations', None)
        if ui_ops is not None and hasattr(ui_ops, 'show_pbirs_details_for_report'):
            ui_ops.show_pbirs_details_for_report(chosen)

    # ========== Методы управления отчётами (загрузка/удаление/скачивание) ==========

    @staticmethod
    def _save_content_as_pbit(content: bytes, target: str) -> str:
        """Сохраняет PBIX-байты как шаблон .pbit без pbi-tools (вариант 1)."""
        # Самостоятельный конвертер: читаем ZIP PBIX, извлекаем DataModelSchema.json и Layout.json,
        # создаём новый ZIP-архив .pbit без внешних EXE.
        from src.utils.pbix_to_pbit import _build_simple_pbit
        import tempfile
        tmp = tempfile.mktemp(suffix='.pbit')
        _build_simple_pbit(content, tmp)
        import shutil
        shutil.move(tmp, target)
        return target

    @staticmethod
    def _documentation_from_content(content: bytes, report_name: str,
                                    directory: str, basename: str):
        """PBIX-байты -> .pbit -> FSD-документация (HTML).

        Пишем байты во временный .pbix. generate_documentation сначала
        конвертирует его в .pbit (модель + Layout), затем строит документы.
        """
        import shutil
        import tempfile
        tmp_dir = tempfile.mkdtemp(prefix='pbix_doc_')
        pbix_tmp = os.path.join(tmp_dir, f"{basename or 'report'}.pbix")
        try:
            with open(pbix_tmp, 'wb') as f:
                f.write(content)
            return generate_documentation(pbix_tmp, output_dir=directory,
                                          basename=basename, formats=('html',))
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def _docs_initial_dir(self) -> str:
        """Начальная папка для диалога выбора каталога документации."""
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        generated = os.path.join(root, 'docs', 'generated')
        if os.path.isdir(generated):
            return generated
        docs_dir = os.path.join(root, 'docs')
        if os.path.isdir(docs_dir):
            return docs_dir
        return os.path.expanduser('~')

    def _choose_docs_directory(self, title: str) -> str:
        directory = QFileDialog.getExistingDirectory(
            self.main_window, title, self._docs_initial_dir()
        )
        if directory:
            os.makedirs(directory, exist_ok=True)
        return directory

    def _log_documentation_result(self, report_name: str, result: dict) -> None:
        self.main_window.log_message(
            f"✓ Документация '{report_name}': {result.get('summary', '')}"
        )
        for file_path in result.get('files') or []:
            self.main_window.log_message(f"  Файл: {file_path}")
        for warning in result.get('warnings') or []:
            self.main_window.log_message(f"⚠ {report_name}: {warning}")

    def create_pbirs_report_documentation(self, report_id: str, report_name: str,
                                          report_type: str = 'PowerBIReports'):
        """Скачивает отчёт PBIRS, делает .pbit и создаёт документацию."""
        client = self.main_window.client
        if not client or not hasattr(client, 'download_report_content'):
            self.main_window.log_message("✗ Клиент PBIRS не инициализирован")
            return
        report_type = PowerBIReportServerClient.normalize_report_type(report_type)
        if report_type != 'PowerBIReports':
            QMessageBox.warning(
                self.main_window, "Документация из PBIT",
                "Документацию можно создать только для отчёта Power BI (.pbix).\n"
                "Paginated-отчёты (.rdl) не поддерживаются."
            )
            return
        directory = self._choose_docs_directory(
            "Папка для документации (Markdown и HTML)"
        )
        if not directory:
            return
        self.main_window.log_message(
            f"Формирование документации для '{report_name}': скачивание, "
            "конвертация в .pbit и разбор…"
        )
        if hasattr(self.main_window, 'set_busy'):
            self.main_window.set_busy(True)
        try:
            content = client.download_report_content(report_id, report_type)
            safe = _safe_filename(report_name)
            result = self._documentation_from_content(
                content, report_name, directory, safe
            )
            self._log_documentation_result(report_name, result)
            files = result.get('files') or []
            QMessageBox.information(
                self.main_window, "Документация из PBIT",
                f"Документация по отчёту '{report_name}' создана.\n\n"
                + "\n".join(files)
            )
        except (PbixToPbitError, PbitParseError) as e:
            self.main_window.log_message(
                f"✗ Не удалось создать документацию '{report_name}': {e}"
            )
            QMessageBox.warning(self.main_window, "Документация из PBIT", str(e))
        except Exception as e:
            self.main_window.log_message(
                f"✗ Ошибка создания документации '{report_name}': {e}"
            )
            QMessageBox.warning(self.main_window, "Документация из PBIT",
                                f"Не удалось создать документацию:\n{e}")
        finally:
            if hasattr(self.main_window, 'set_busy'):
                self.main_window.set_busy(False)

    def download_pbirs_report(self, report_id: str, report_name: str,
                              report_type: str = "PowerBIReports",
                              as_pbit: bool = False):
        """
        Скачивает отчёт с сервера и сохраняет в файл.

        При as_pbit=True сохраняет шаблон .pbit (через pbi-tools):
        только для отчётов Power BI (.pbix), без данных.
        """
        client = self.main_window.client
        if not client or not hasattr(client, 'download_report_content'):
            self.main_window.log_message("✗ Клиент PBIRS не инициализирован")
            return

        # Нормализуем тип (ReportType может быть 'PowerBIReport' без s)
        report_type = PowerBIReportServerClient.normalize_report_type(report_type)
        if as_pbit and report_type != "PowerBIReports":
            QMessageBox.warning(
                self.main_window, "Шаблон .pbit",
                "Шаблон .pbit можно создать только для отчёта Power BI (.pbix).\n"
                "Paginated-отчёты (.rdl) не поддерживаются."
            )
            return
        # Определяем расширение файла
        if as_pbit:
            extension = ".pbit"
        elif report_type == "PowerBIReports":
            extension = ".pbix"
        else:
            extension = ".rdl"
        default_name = f"{_safe_filename(report_name)}{extension}"

        # Диалог сохранения файла
        title = (f"Сохранить шаблон {report_name}" if as_pbit
                 else f"Скачать отчёт {report_name}")
        file_path, _ = QFileDialog.getSaveFileName(
            self.main_window,
            title,
            default_name,
            f"Файлы отчётов (*{extension});;Все файлы (*)"
        )

        if not file_path:
            return  # Пользователь отменил

        try:
            content = client.download_report_content(report_id, report_type)
            if as_pbit:
                file_path = self._save_content_as_pbit(content, file_path)
                self.main_window.log_message(
                    f"✓ Шаблон '{report_name}' сохранён: {file_path}"
                )
            else:
                with open(file_path, 'wb') as f:
                    f.write(content)
                self.main_window.log_message(f"✓ Отчёт '{report_name}' скачан: {file_path} ({len(content)} байт)")
        except PbixToPbitError as e:
            self.main_window.log_message(f"✗ Не удалось создать шаблон '{report_name}': {e}")
            QMessageBox.warning(self.main_window, "Шаблон .pbit", str(e))
        except Exception as e:
            self.main_window.log_message(f"✗ Ошибка при скачивании отчёта '{report_name}': {e}")

    def delete_pbirs_report(self, report_id: str, report_name: str, report_type: str = "PowerBIReports"):
        """
        Удаляет отчёт с сервера после подтверждения пользователя.
        
        Args:
            report_id: ID отчёта
            report_name: Имя отчёта (для отображения в диалоге)
            report_type: Тип отчёта ("PowerBIReports" или "Reports")
        """
        client = self.main_window.client
        if not client or not hasattr(client, 'delete_report'):
            self.main_window.log_message("✗ Клиент PBIRS не инициализирован")
            return
        
        # Диалог подтверждения
        reply = QMessageBox.question(
            self.main_window,
            "Подтверждение удаления",
            f"Вы уверены, что хотите удалить отчёт '{report_name}'?\n\n"
            f"Это действие нельзя отменить.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        
        if reply != QMessageBox.StandardButton.Yes:
            return
        
        try:
            client.delete_report(report_id, report_type)
            self.main_window.log_message(f"✓ Отчёт '{report_name}' удалён")
            try:
                from src.utils import audit
                audit.log_operation('Удаление отчёта', report_name, 'ok', report_id)
            except Exception:  # noqa: BLE001
                pass
            # Перезагружаем список отчётов в фоне
            if hasattr(self.main_window, 'refresh_pbirs_async'):
                self.main_window.refresh_pbirs_async()
            else:
                self.load_pbirs_reports()
        except Exception as e:
            self.main_window.log_message(f"✗ Ошибка при удалении отчёта '{report_name}': {e}")

    @staticmethod
    def _pbirs_snapshot(reports) -> dict:
        """Снимок отчётов для поиска изменений на сервере."""
        snapshot = {}
        for report in reports or []:
            report_id = str(report.get('Id') or '')
            if not report_id:
                continue
            snapshot[report_id] = {
                'name': str(report.get('Name') or ''),
                'path': str(report.get('Path') or ''),
                'modified': str(
                    report.get('ModifiedDate')
                    or report.get('ModifiedDateFormatted')
                    or report.get('Modified') or ''
                ),
            }
        return snapshot

    def _notify_pbirs_changes(self, reports):
        """Сравнивает список отчётов с прошлой загрузкой и уведомляет об изменениях."""
        if not getattr(self.main_window, '_connected', False):
            return
        if not getattr(self.main_window, 'client', None):
            return
        from src.utils import database
        key = 'pbirs_reports_snapshot'
        new = self._pbirs_snapshot(reports)
        old = database.load_app_state(key)
        database.save_app_state(key, new)
        if not isinstance(old, dict):
            return
        added = [snap for rid, snap in new.items() if rid not in old]
        removed = [snap for rid, snap in old.items() if rid not in new]
        changed = []
        flags = {}
        for rid, snap in new.items():
            before = old.get(rid)
            if not isinstance(before, dict):
                flags[rid] = 'new'
            elif before != snap:
                changed.append(snap)
                flags[rid] = 'changed'
        self.main_window.pbirs_change_flags = flags
        if not (added or removed or changed):
            return
        summary = (
            f"Изменения на сервере: новых {len(added)}, удалено {len(removed)}, "
            f"изменено {len(changed)}"
        )
        self.main_window.log_message("ℹ " + summary)
        for snap in added[:10]:
            self.main_window.log_message(f"  + {snap.get('name')} ({snap.get('path')})")
        for snap in removed[:10]:
            self.main_window.log_message(f"  − {snap.get('name')} ({snap.get('path')})")
        for snap in changed[:10]:
            self.main_window.log_message(f"  ~ {snap.get('name')} ({snap.get('path')})")
        if hasattr(self.main_window, 'show_toast'):
            self.main_window.show_toast(summary, "info")
        status = getattr(self.main_window, 'status_bar', None)
        if status is not None:
            status.showMessage(summary, 6000)

    def _selected_pbirs_folder(self) -> str:
        """Возвращает выбранную в дереве папку PBIRS (корень — «/»)."""
        combo = getattr(self.main_window, 'workspace_combo', None)
        text = combo.currentText() if combo is not None else ''
        text = str(text or '').strip()
        if text.startswith('/'):
            return PowerBIReportServerClient.normalize_folder_path(text)
        return '/'

    @staticmethod
    def _report_folder(report: dict) -> str:
        """Папка отчёта PBIRS по его Path."""
        path = str((report or {}).get('Path') or '/')
        folder = '/'.join(path.split('/')[:-1]) or '/'
        return PowerBIReportServerClient.normalize_folder_path(folder)

    @classmethod
    def _find_existing_report(cls, name: str, folder: str, reports):
        """Ищет отчёт с тем же именем в папке."""
        target = cls._safe_name_lower(name)
        folder = PowerBIReportServerClient.normalize_folder_path(folder)
        for report in reports or []:
            if cls._safe_name_lower(report.get('Name', '')) != target:
                continue
            if cls._report_folder(report) == folder:
                return report
        return None

    @staticmethod
    def _safe_name_lower(name) -> str:
        return str(name or '').strip().lower()

    def _backup_path(self, report_name: str) -> str:
        from src.utils import backups
        return backups.build_backup_path(report_name)

    def _upload_one_report(self, client, file_path, folder, existing_report=None,
                           token=None, progress=None):
        """Загружает один .pbix. При ошибке удаляет пустой отчёт или
        восстанавливает старый отчёт из резервной копии."""
        from src.utils.background import TaskCancelled
        from src.utils import backups
        if token is not None:
            token.raise_if_cancelled()
        report_name = os.path.splitext(os.path.basename(file_path))[0]
        if existing_report is not None:
            report_id = existing_report.get('Id') or ''
            report_type = existing_report.get('ReportType') or 'PowerBIReports'
            backup_path = ''
            if backups.is_backups_enabled():
                # Скачивание старого .pbix идёт в том же фоновом потоке.
                backup_path = backups.download_backup(
                    client, report_id, report_type, report_name,
                    progress=progress,
                )
            try:
                if token is not None:
                    token.raise_if_cancelled()
                if progress is not None:
                    progress("Загрузка: %s" % report_name)
                client.upload_report_content(report_id, file_path)
            except Exception as exc:  # noqa: BLE001
                restored = False
                if backup_path and os.path.isfile(backup_path):
                    try:
                        if progress is not None:
                            progress("Восстановление: %s" % report_name)
                        client.upload_report_content(report_id, backup_path)
                        restored = True
                    except Exception:  # noqa: BLE001
                        restored = False
                tail = ("Старый отчёт восстановлен из резервной копии."
                        if restored else
                        "Не удалось восстановить отчёт из резервной копии.")
                if backup_path:
                    tail += f" Резервная копия: {backup_path}"
                raise RuntimeError(f"{exc}. {tail}") from exc
            return {'ok': True, 'name': report_name, 'path': file_path,
                    'backup': backup_path, 'replaced': True}

        report_path = (f"{folder.rstrip('/')}/{report_name}"
                       if folder != '/' else f"/{report_name}")
        report_id = client.create_report(report_name, report_path)
        try:
            if token is not None:
                token.raise_if_cancelled()
            if progress is not None:
                progress("Загрузка: %s" % report_name)
            client.upload_report_content(report_id, file_path)
        except Exception as exc:  # noqa: BLE001
            deleted = False
            try:
                if report_id and hasattr(client, 'delete_report'):
                    client.delete_report(report_id, 'PowerBIReports')
                    deleted = True
            except Exception:  # noqa: BLE001
                deleted = False
            if isinstance(exc, TaskCancelled):
                raise
            tail = "Пустой отчёт удалён." if deleted else "Не удалось удалить пустой отчёт."
            raise RuntimeError(f"{exc}. {tail}") from exc
        return {'ok': True, 'name': report_name, 'path': file_path,
                'backup': '', 'replaced': False}

    def _start_upload_worker(self, file_paths, folder,
                             replace_report=None):
        """Фоновая загрузка файлов с прогрессом, отменой и повтором."""
        client = self.main_window.client
        files = [p for p in (file_paths or []) if p]
        if not files:
            return
        if self._upload_in_progress:
            self.main_window.log_message("Загрузка уже выполняется")
            return
        self._upload_in_progress = True
        folder = PowerBIReportServerClient.normalize_folder_path(folder or '/')
        existing_reports = list(getattr(self.main_window, 'pbirs_reports', []) or [])
        from src.utils.background import CancelToken, TaskCancelled, run_in_background
        token = CancelToken()
        title = ("Загрузка отчёта на сервер" if replace_report is not None
                 else "Загрузка отчётов на сервер")
        panel = getattr(self.main_window, 'operation_panel', None)
        if panel is not None:
            panel.begin(title, files)
        if hasattr(self.main_window, 'start_task_progress'):
            self.main_window.start_task_progress(title, token)

        def task(tok, report):
            results = []
            folder_now = folder
            try:
                if replace_report is None and hasattr(client, 'ensure_folder_path'):
                    report(5, "Подготовка папки на сервере")
                    folder_now = client.ensure_folder_path(folder)
                total = max(len(files), 1)
                for idx, path in enumerate(files):
                    tok.raise_if_cancelled()
                    name = os.path.splitext(os.path.basename(path))[0]
                    base = 10 + int(80 * idx / total)
                    report(base, f"Загрузка: {name}")
                    existing = (replace_report if replace_report is not None else
                                self._find_existing_report(name, folder_now, existing_reports))
                    def file_progress(text, _base=base):
                        report(min(90, _base + 5), str(text))
                    try:
                        info = self._upload_one_report(
                            client, path, folder_now, existing_report=existing,
                            token=tok, progress=file_progress,
                        )
                        info['error'] = ''
                        results.append(info)
                        report(min(95, base + int(80 / total)), f"Готово: {name}")
                    except TaskCancelled:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        results.append({
                            'ok': False, 'name': name, 'path': path,
                            'error': str(exc), 'backup': '', 'replaced': False,
                        })
                return {'cancelled': False, 'results': results, 'folder': folder_now}
            except TaskCancelled:
                return {'cancelled': True, 'results': results, 'folder': folder_now}

        def on_progress(percent, text):
            if hasattr(self.main_window, 'update_task_progress'):
                self.main_window.update_task_progress(text or title)
            if panel is not None:
                panel.update_progress(percent, text)

        def done(payload):
            if hasattr(self.main_window, 'stop_task_progress'):
                self.main_window.stop_task_progress()
            results = payload.get('results') or []
            cancelled = payload.get('cancelled')
            for item in results:
                if item['ok']:
                    verb = "заменён" if item.get('replaced') else "загружен"
                    self.main_window.log_message(
                        f"✓ Отчёт '{item['name']}' {verb} на сервер"
                    )
                    if item.get('backup'):
                        self.main_window.log_message(
                            f"  Резервная копия: {item['backup']}"
                        )
                else:
                    self.main_window.log_message(
                        f"✗ Ошибка загрузки '{item['name']}': {item['error']}"
                    )
                try:
                    from src.utils import audit
                    if item['ok']:
                        audit.log_operation(
                            'Замена отчёта' if item.get('replaced') else 'Загрузка отчёта',
                            item['name'], 'ok',
                            'Файл: %s; резервная копия: %s' % (
                                item.get('path', ''), item.get('backup', '') or 'нет'),
                        )
                    else:
                        audit.log_operation(
                            'Загрузка отчёта', item['name'], 'ошибка', item.get('error', ''),
                        )
                except Exception:  # noqa: BLE001
                    pass
            ok_count = sum(1 for item in results if item['ok'])
            failed = [item for item in results if not item['ok']]
            folder_now = payload.get('folder') or folder
            if cancelled:
                self.main_window.log_message("Загрузка отменена")
                if hasattr(self.main_window, 'show_toast'):
                    self.main_window.show_toast("Загрузка отменена", "info")
            elif ok_count:
                self.main_window.log_message(
                    f"Загрузка завершена: успешно {ok_count}, ошибок {len(failed)}"
                )
                if hasattr(self.main_window, 'show_toast'):
                    self.main_window.show_toast(
                        f"Загружено отчётов: {ok_count}",
                        "success" if not failed else "warning",
                    )
            if ok_count and getattr(self.main_window, 'current_mode', '') == 'server':
                if hasattr(self.main_window, 'refresh_pbirs_async'):
                    self.main_window.refresh_pbirs_async(select_folder=folder_now)
                elif hasattr(self.main_window, 'load_pbirs_reports'):
                    self.main_window.load_pbirs_reports()
            if panel is not None:
                for item in results:
                    panel.mark_file(item.get('name', ''), item['ok'], item.get('error', ''))
                summary = ("Отменено" if cancelled else
                           f"Загружено: {ok_count}, ошибок: {len(failed)}")
                retry_handler = None
                if failed and not cancelled:
                    retry_paths = [item['path'] for item in failed]
                    retry_handler = lambda: self._start_upload_worker(
                        retry_paths, folder_now, replace_report=replace_report,
                    )
                panel.finish(summary, failed, cancelled=cancelled,
                             retry_handler=retry_handler)
            self._upload_in_progress = False

        def fail(error):
            if hasattr(self.main_window, 'stop_task_progress'):
                self.main_window.stop_task_progress()
            self.main_window.log_message(f"✗ Ошибка загрузки отчёта: {error}")
            try:
                from src.utils import audit
                audit.log_operation('Загрузка отчёта', folder, 'ошибка', str(error))
            except Exception:  # noqa: BLE001
                pass
            if panel is not None:
                panel.show_error(title, str(error))
            self._upload_in_progress = False

        run_in_background(
            self.main_window, task, done, fail, on_progress=on_progress,
            cancellable=True, token=token,
        )

    def upload_pbirs_report(self, folder_path=None):
        """Загружает один или несколько .pbix-отчётов на сервер."""
        client = self.main_window.client
        if not client or not hasattr(client, 'create_report') or not hasattr(client, 'upload_report_content'):
            self.main_window.log_message("✗ Клиент PBIRS не инициализирован")
            return
        file_paths, _ = QFileDialog.getOpenFileNames(
            self.main_window,
            "Выберите .pbix файлы для загрузки",
            "",
            "Power BI файлы (*.pbix);;Все файлы (*)"
        )
        if not file_paths:
            return
        self.upload_pbirs_file_paths(file_paths, folder_path)

    def upload_pbirs_file_paths(self, file_paths, folder_path=None):
        """Загружает список .pbix в папку (папка из дерева или диалог)."""
        client = self.main_window.client
        if not client or not hasattr(client, 'upload_report_content'):
            self.main_window.log_message("✗ Клиент PBIRS не инициализирован")
            return
        files = [p for p in (file_paths or []) if p]
        if not files:
            return
        if self._upload_in_progress:
            if hasattr(self.main_window, 'show_toast'):
                self.main_window.show_toast("Загрузка уже выполняется", "info")
            return
        if folder_path is None:
            default_folder = self._selected_pbirs_folder()
            folder, ok = QInputDialog.getText(
                self.main_window,
                "Папка на сервере",
                "Укажите папку для отчётов. Новую вложенную папку можно дописать "
                "через / — она будет создана автоматически:",
                text=default_folder,
            )
            if not ok:
                return
            folder_path = folder.strip() or '/'
        self._start_upload_worker(files, folder_path)

    def replace_pbirs_report(self, report, file_path=None):
        """Заменяет содержимое существующего отчёта из .pbix с резервной копией."""
        if not isinstance(report, dict):
            return
        client = self.main_window.client
        if not client or not hasattr(client, 'upload_report_content'):
            self.main_window.log_message("✗ Клиент PBIRS не инициализирован")
            return
        report_type = str(report.get('ReportType') or 'PowerBIReports')
        if 'powerbi' not in report_type.lower():
            QMessageBox.warning(
                self.main_window, "Обновление отчёта",
                "Заменять из .pbix можно только отчёты Power BI (.pbix)."
            )
            return
        report_name = report.get('Name') or 'Без имени'
        if not file_path:
            file_path, _ = QFileDialog.getOpenFileName(
                self.main_window,
                f"Выберите .pbix для замены отчёта '{report_name}'",
                "",
                "Power BI файлы (*.pbix);;Все файлы (*)",
            )
            if not file_path:
                return
        answer = QMessageBox.question(
            self.main_window, "Обновить отчёт из .pbix",
            f"Заменить отчёт '{report_name}' содержимым файла\n"
            f"{os.path.basename(file_path)}?\n\n"
            "Старый отчёт будет скачан в резервную копию. При ошибке он "
            "будет восстановлен.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self._start_upload_worker(
            [file_path], self._report_folder(report), replace_report=report
        )

    def rename_pbirs_report(self, report):
        """Переименовывает выбранный отчёт PBIRS."""
        if not isinstance(report, dict):
            return
        client = self.main_window.client
        if not client or not hasattr(client, 'update_report'):
            self.main_window.log_message("✗ Клиент PBIRS не инициализирован")
            return
        report_type = str(report.get('ReportType') or 'PowerBIReports')
        if 'powerbi' not in report_type.lower():
            QMessageBox.warning(self.main_window, "Переименовать отчёт",
                                "Доступно только для отчётов Power BI (.pbix).")
            return
        old_name = report.get('Name') or ''
        new_name, ok = QInputDialog.getText(
            self.main_window, "Переименовать отчёт", "Новое имя отчёта:", text=old_name
        )
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name or '/' in new_name or '\\' in new_name:
            QMessageBox.warning(self.main_window, "Переименовать отчёт",
                                'Имя не должно быть пустым и не должно содержать / или \\.')
            return
        if new_name == old_name:
            return
        folder = self._report_folder(report)
        try:
            if hasattr(client, 'rename_report'):
                client.rename_report(report.get('Id', ''), new_name, folder, report_type)
            else:
                client.update_report(report.get('Id', ''), new_name, folder, report_type)
            self.main_window.log_message(
                f"✓ Отчёт '{old_name}' переименован в '{new_name}'"
            )
            try:
                from src.utils import audit
                audit.log_operation('Переименование отчёта', report.get('Id', ''),
                                    'ok', f'{old_name} -> {new_name}')
            except Exception:  # noqa: BLE001
                pass
            if hasattr(self.main_window, 'refresh_pbirs_async'):
                self.main_window.refresh_pbirs_async(select_folder=folder)
            elif hasattr(self.main_window, 'load_pbirs_reports'):
                self.main_window.load_pbirs_reports()
        except Exception as exc:  # noqa: BLE001
            self.main_window.log_message(f"✗ Ошибка переименования отчёта: {exc}")
            try:
                from src.utils import audit
                audit.log_operation('Переименование отчёта', report.get('Id', ''),
                                    'ошибка', str(exc))
            except Exception:  # noqa: BLE001
                pass
            QMessageBox.warning(self.main_window, "Переименовать отчёт",
                                f"Не удалось переименовать отчёт:\n{exc}")

    def move_pbirs_report(self, report):
        """Переносит выбранный отчёт PBIRS в другую папку."""
        if not isinstance(report, dict):
            return
        client = self.main_window.client
        if not client or not hasattr(client, 'update_report'):
            self.main_window.log_message("✗ Клиент PBIRS не инициализирован")
            return
        report_type = str(report.get('ReportType') or 'PowerBIReports')
        if 'powerbi' not in report_type.lower():
            QMessageBox.warning(self.main_window, "Перенести отчёт",
                                "Доступно только для отчётов Power BI (.pbix).")
            return
        current = self._report_folder(report)
        folders = []
        combo = getattr(self.main_window, 'workspace_combo', None)
        if combo is not None:
            for i in range(combo.count()):
                text = combo.itemText(i)
                if text.startswith('/'):
                    folders.append(text)
        if '/' not in folders:
            folders.insert(0, '/')
        folders = sorted(set(
            PowerBIReportServerClient.normalize_folder_path(f) for f in folders
        ))
        start = folders.index(current) if current in folders else 0
        target, ok = QInputDialog.getItem(
            self.main_window, "Перенести отчёт",
            "Выберите папку на сервере:", folders, start, False
        )
        if not ok:
            return
        target = PowerBIReportServerClient.normalize_folder_path(target)
        if target == current:
            return
        try:
            if hasattr(client, 'move_report'):
                client.move_report(
                    report.get('Id', ''), report.get('Name', 'Без имени'),
                    target, report_type,
                )
            else:
                client.update_report(
                    report.get('Id', ''), report.get('Name', 'Без имени'),
                    target, report_type,
                )
            self.main_window.log_message(
                f"✓ Отчёт '{report.get('Name', '')}' перенесён в '{target}'"
            )
            try:
                from src.utils import audit
                audit.log_operation('Перенос отчёта', report.get('Id', ''), 'ok',
                                    f'{current} -> {target}')
            except Exception:  # noqa: BLE001
                pass
            if hasattr(self.main_window, 'refresh_pbirs_async'):
                self.main_window.refresh_pbirs_async(select_folder=target)
            elif hasattr(self.main_window, 'load_pbirs_reports'):
                self.main_window.load_pbirs_reports()
        except Exception as exc:  # noqa: BLE001
            self.main_window.log_message(f"✗ Ошибка переноса отчёта: {exc}")
            try:
                from src.utils import audit
                audit.log_operation('Перенос отчёта', report.get('Id', ''),
                                    'ошибка', str(exc))
            except Exception:  # noqa: BLE001
                pass
            QMessageBox.warning(self.main_window, "Перенести отчёт",
                                f"Не удалось перенести отчёт:\n{exc}")

    def restore_pbirs_backup(self, entry):
        """Восстанавливает отчёт из резервной копии в фоновом режиме."""
        if not isinstance(entry, dict):
            return
        path = str(entry.get('path') or '')
        if not path or not os.path.isfile(path):
            QMessageBox.warning(self.main_window, "Восстановление из копии",
                                "Файл резервной копии не найден.")
            return
        client = self.main_window.client
        if not client or not hasattr(client, 'upload_report_content'):
            self.main_window.log_message("✗ Клиент PBIRS не инициализирован")
            return
        report_id = str(entry.get('report_id') or '')
        report_name = str(entry.get('report_name') or 'Без имени')
        report_type = str(entry.get('report_type') or 'PowerBIReports')
        if not report_id:
            QMessageBox.warning(self.main_window, "Восстановление из копии",
                                "В записи нет идентификатора отчёта.")
            return
        panel = getattr(self.main_window, 'operation_panel', None)
        title = f"Восстановление: {report_name}"
        if panel is not None:
            panel.begin(title, [path])
        from src.utils.background import CancelToken, run_in_background
        token = CancelToken()
        if hasattr(self.main_window, 'start_task_progress'):
            self.main_window.start_task_progress(title, token)

        def task(tok, report):
            tok.raise_if_cancelled()
            report(20, f"Восстановление: {report_name}")
            client.upload_report_content(report_id, path)
            report(100, f"Готово: {report_name}")
            return {'ok': True}

        def done(_payload):
            if hasattr(self.main_window, 'stop_task_progress'):
                self.main_window.stop_task_progress()
            self.main_window.log_message(
                f"✓ Отчёт '{report_name}' восстановлен из копии"
            )
            try:
                from src.utils import audit
                audit.log_operation('Восстановление из копии', report_name, 'ok', path)
            except Exception:  # noqa: BLE001
                pass
            if panel is not None:
                panel.mark_file(os.path.basename(path), True)
                panel.finish(f"Восстановлено: {report_name}")
            if hasattr(self.main_window, 'show_toast'):
                self.main_window.show_toast(
                    f"Отчёт восстановлен: {report_name}", "success"
                )
            if getattr(self.main_window, 'current_mode', '') == 'server':
                if hasattr(self.main_window, 'refresh_pbirs_async'):
                    self.main_window.refresh_pbirs_async()

        def fail(error):
            if hasattr(self.main_window, 'stop_task_progress'):
                self.main_window.stop_task_progress()
            self.main_window.log_message(
                f"✗ Ошибка восстановления '{report_name}': {error}"
            )
            try:
                from src.utils import audit
                audit.log_operation('Восстановление из копии', report_name,
                                    'ошибка', str(error))
            except Exception:  # noqa: BLE001
                pass
            if panel is not None:
                panel.show_error(title, str(error))

        def on_progress(percent, text):
            if hasattr(self.main_window, 'update_task_progress'):
                self.main_window.update_task_progress(text or title)
            if panel is not None:
                panel.update_progress(percent, text)

        run_in_background(
            self.main_window, task, done, fail, on_progress=on_progress,
            cancellable=True, token=token,
        )

    # ========== Пакетные действия / скачивание отмеченных ==========

    @staticmethod
    def _plan_ids(report):
        ids = []
        for plan in report.get('RefreshPlansList', []) or []:
            pid = plan.get('Id') or plan.get('PlanId')
            if pid:
                ids.append(pid)
        return ids

    def refresh_reports_batch(self, reports):
        """Немедленный запуск обновления для списка отчётов PBIRS."""
        if not reports:
            self.main_window.log_message("Не выбраны отчёты PBIRS для обновления")
            return
        client = self.main_window.client
        if not client or not hasattr(client, 'execute_cache_refresh_plan'):
            self.main_window.log_message("✗ Клиент PBIRS не инициализирован")
            return
        if len(reports) > 1:
            from src.ui.ui_confirm import confirm_batch_action
            if not confirm_batch_action(
                self.main_window, "Обновление отчётов PBIRS",
                f"Запустить обновление для {len(reports)} отчётов?\n"
                "Это может занять время и нагрузить сервер."
            ):
                return

        started = 0
        skipped = []
        errors = []
        watched = []
        for report in reports:
            name = report.get('Name', 'Без имени')
            plan_ids = self._plan_ids(report)
            if not plan_ids:
                skipped.append(name)
                self.main_window.log_message(f"⚠ '{name}': пропущен, нет расписаний")
                continue
            report_started = False
            for pid in plan_ids:
                try:
                    client.execute_cache_refresh_plan(pid)
                    started += 1
                    report_started = True
                    self.main_window.log_message(f"✓ '{name}': обновление запущено (план {pid})")
                except Exception as e:
                    errors.append(f"{name}: {e}")
                    self.main_window.log_message(f"✗ '{name}': ошибка запуска: {e}")
            if report_started:
                watched.append({'id': report.get('Id'), 'name': name})

        summary = f"Запущено планов: {started} для {len(reports)} отчётов."
        if skipped:
            summary += f" Пропущено (нет расписаний): {len(skipped)}."
        if errors:
            summary += f" Ошибок: {len(errors)}."
        self.main_window.log_message(summary)
        if watched:
            self.main_window.start_refresh_watch(watched)
        if errors:
            QMessageBox.warning(self.main_window, "Обновление отмеченных", summary + "\n" + "\n".join(errors))

    def set_reports_enabled_batch(self, reports, enabled: bool):
        """Включает/отключает расписания для списка отчётов PBIRS."""
        if not reports:
            self.main_window.log_message("Не выбраны отчёты PBIRS")
            return
        client = self.main_window.client
        if not client or not hasattr(client, 'update_cache_refresh_plan'):
            self.main_window.log_message("✗ Клиент PBIRS не инициализирован")
            return
        if len(reports) > 1:
            from src.ui.ui_confirm import confirm_batch_action
            action_title = "Включить" if enabled else "Отключить"
            if not confirm_batch_action(
                self.main_window, "Расписания PBIRS",
                f"{action_title} расписания для {len(reports)} отчётов?"
            ):
                return

        action = "включение" if enabled else "отключение"
        done = 0
        skipped = []
        errors = []
        for report in reports:
            name = report.get('Name', 'Без имени')
            plan_ids = self._plan_ids(report)
            if not plan_ids:
                skipped.append(name)
                continue
            for pid in plan_ids:
                try:
                    client.update_cache_refresh_plan(pid, {"Enabled": bool(enabled)})
                    done += 1
                    self.main_window.log_message(f"✓ '{name}': {action} расписания выполнено")
                except Exception as e:
                    errors.append(f"{name}: {e}")
                    self.main_window.log_message(f"✗ '{name}': ошибка ({action}): {e}")

        summary = f"Расписаний обработано: {done} (отчётов: {len(reports)})"
        if skipped:
            summary += f", пропущено без расписаний: {len(skipped)}"
        if errors:
            summary += f", ошибок: {len(errors)}"
        self.main_window.log_message(summary)
        if errors:
            QMessageBox.warning(self.main_window, "Расписания PBIRS", summary + "\n" + "\n".join(errors))

    def download_reports_batch(self, reports, as_pbit: bool = False):
        """Пакетное скачивание отчётов PBIRS в выбранную папку.

        При as_pbit=True сохраняет шаблоны .pbit (только отчёты Power BI).
        """
        if not reports:
            self.main_window.log_message("Не выбраны отчёты PBIRS для скачивания")
            return
        client = self.main_window.client
        if not client or not hasattr(client, 'download_report_content'):
            self.main_window.log_message("✗ Клиент PBIRS не инициализирован")
            return

        dialog_title = ("Папка для сохранения шаблонов PBIT" if as_pbit
                        else "Папка для сохранения отчётов")
        directory = QFileDialog.getExistingDirectory(self.main_window, dialog_title)
        if not directory:
            return

        reports_list = list(reports)

        def task():
            saved = 0
            errors = []
            notes = []
            logs = []
            used_names = set()
            for report in reports_list:
                name = report.get('Name', 'Без имени') or 'report'
                report_type = PowerBIReportServerClient.normalize_report_type(
                    report.get('ReportType', 'PowerBIReports')
                )
                if as_pbit and report_type != 'PowerBIReports':
                    notes.append(f"{name}: шаблон .pbit только для PBIX (.rdl пропущен)")
                    continue
                if as_pbit:
                    extension = '.pbit'
                elif report_type == 'PowerBIReports':
                    extension = '.pbix'
                else:
                    extension = '.rdl'
                safe_name = _safe_filename(name)
                base_name = f"{safe_name}{extension}"
                file_name = base_name
                counter = 1
                while file_name.lower() in used_names or os.path.exists(
                        os.path.join(directory, file_name)):
                    file_name = f"{safe_name}_{counter}{extension}"
                    counter += 1
                used_names.add(file_name.lower())
                target = os.path.join(directory, file_name)
                try:
                    content = client.download_report_content(report.get('Id', ''), report_type)
                    if as_pbit:
                        self._save_content_as_pbit(content, target)
                        saved += 1
                        logs.append(f"✓ Шаблон '{name}' сохранён: {target}")
                    else:
                        with open(target, 'wb') as f:
                            f.write(content)
                        saved += 1
                        logs.append(f"✓ '{name}' скачан: {target} ({len(content)} байт)")
                except Exception as e:
                    errors.append(f"{name}: {e}")
                    logs.append(f"✗ Ошибка скачивания '{name}': {e}")
            return saved, errors, notes, logs

        def done(result):
            saved, errors, notes, logs = result
            if hasattr(self.main_window, 'set_busy'):
                self.main_window.set_busy(False)
            for line in logs:
                self.main_window.log_message(line)
            what = "шаблонов PBIT" if as_pbit else "отчётов"
            summary = f"Скачано {what}: {saved} из {len(reports_list)} в {directory}"
            if errors:
                summary += f". Ошибок: {len(errors)}"
            self.main_window.log_message(summary)
            if hasattr(self.main_window, 'show_toast'):
                self.main_window.show_toast(summary, "success" if not errors else "error")
            details = errors + notes
            title = "Скачивание шаблонов PBIT" if as_pbit else "Скачивание отмеченных"
            if details:
                QMessageBox.warning(self.main_window, title, summary + "\n" + "\n".join(details))
            else:
                QMessageBox.information(self.main_window, title, summary)

        def fail(error):
            if hasattr(self.main_window, 'set_busy'):
                self.main_window.set_busy(False)
            self.main_window.log_message(f"✗ Ошибка скачивания: {error}")
            QMessageBox.warning(self.main_window, "Скачивание",
                                f"Не удалось скачать отчёты:\n{error}")

        if hasattr(self.main_window, 'set_busy'):
            self.main_window.set_busy(True)
        run_in_background(self.main_window, task, done, fail)

    def download_cloud_reports_batch(self, datasets, as_pbit: bool = False):
        """Скачивает .pbix (или шаблон .pbit) для отчётов облака в фоне."""
        if not datasets:
            self.main_window.log_message("Не выбраны датасеты для скачивания PBIX")
            return
        client = self.main_window.client
        if not client or not hasattr(client, 'export_report_pbix'):
            self.main_window.log_message("✗ Клиент Power BI не поддерживает экспорт PBIX")
            return

        title_dir = "Папка для сохранения шаблонов PBIT" if as_pbit else "Папка для сохранения PBIX"
        directory = QFileDialog.getExistingDirectory(self.main_window, title_dir)
        if not directory:
            return

        extension = '.pbit' if as_pbit else '.pbix'
        datasets_list = list(datasets)
        default_workspace = self.main_window.current_workspace

        def task():
            saved = 0
            errors = []
            notes = []
            logs = []
            used_names = set()
            for ds in datasets_list:
                ds_name = ds.get('name', 'Без имени') or 'dataset'
                ws_id = ds.get('workspaceId') or ds.get('workspace_id') or default_workspace
                ds_id = ds.get('id') or ds.get('datasetId')
                if not ws_id or not ds_id:
                    errors.append(f"{ds_name}: нет ID рабочей области или датасета")
                    continue
                try:
                    reports = client.get_reports_in_workspace(ws_id)
                except Exception as e:
                    errors.append(f"{ds_name}: не удалось получить отчёты ({e})")
                    logs.append(f"✗ '{ds_name}': не удалось получить отчёты — {e}")
                    continue
                bound = [r for r in reports if r.get('datasetId') == ds_id]
                if not bound:
                    notes.append(f"{ds_name}: отчёт не найден (только модель данных) — PBIX недоступен")
                    logs.append(
                        f"⚠ '{ds_name}': PBIX не скачан — в рабочей области нет отчёта на этом датасете"
                    )
                    continue
                for rep in bound:
                    rep_id = rep.get('id', '')
                    rep_name = rep.get('name') or ds_name
                    safe_name = _safe_filename(rep_name)
                    file_name = f"{safe_name}{extension}"
                    counter = 1
                    while file_name.lower() in used_names or os.path.exists(
                            os.path.join(directory, file_name)):
                        file_name = f"{safe_name}_{counter}{extension}"
                        counter += 1
                    used_names.add(file_name.lower())
                    target = os.path.join(directory, file_name)
                    try:
                        content = client.export_report_pbix(ws_id, rep_id)
                        if as_pbit:
                            self._save_content_as_pbit(content, target)
                            saved += 1
                            logs.append(f"✓ Шаблон '{rep_name}' сохранён: {target}")
                        else:
                            with open(target, 'wb') as f:
                                f.write(content)
                            saved += 1
                            logs.append(f"✓ '{rep_name}' скачан: {target} ({len(content)} байт)")
                    except Exception as e:
                        errors.append(f"{rep_name}: {e}")
                        logs.append(f"✗ Ошибка скачивания PBIX '{rep_name}': {e}")
            return saved, errors, notes, logs

        def done(result):
            saved, errors, notes, logs = result
            if hasattr(self.main_window, 'set_busy'):
                self.main_window.set_busy(False)
            for line in logs:
                self.main_window.log_message(line)
            what = "шаблонов PBIT" if as_pbit else "PBIX"
            summary = f"Скачано {what}: {saved} в {directory}"
            if errors:
                summary += f". Ошибок: {len(errors)}"
            self.main_window.log_message(summary)
            if hasattr(self.main_window, 'show_toast'):
                self.main_window.show_toast(summary, "success" if saved and not errors else "error")
            details = errors + notes
            title = "Шаблоны PBIT из облака" if as_pbit else "Скачивание PBIX из облака"
            if details:
                QMessageBox.warning(self.main_window, title, summary + "\n" + "\n".join(details))
            else:
                QMessageBox.information(self.main_window, title, summary)

        def fail(error):
            if hasattr(self.main_window, 'set_busy'):
                self.main_window.set_busy(False)
            self.main_window.log_message(f"✗ Ошибка скачивания PBIX: {error}")
            QMessageBox.warning(self.main_window, "Скачивание PBIX",
                                f"Не удалось скачать PBIX:\n{error}")

        if hasattr(self.main_window, 'set_busy'):
            self.main_window.set_busy(True)
        run_in_background(self.main_window, task, done, fail)

    def create_reports_documentation_batch(self, reports):
        """Пакетно создаёт документацию для отмеченных отчётов PBIRS."""
        if not reports:
            self.main_window.log_message("Не выбраны отчёты PBIRS для документации")
            return
        client = self.main_window.client
        if not client or not hasattr(client, 'download_report_content'):
            self.main_window.log_message("✗ Клиент PBIRS не инициализирован")
            return
        directory = self._choose_docs_directory(
            "Папка для документации (MD и HTML)"
        )
        if not directory:
            return
        saved = 0
        errors = []
        notes = []
        used_names = set()
        if hasattr(self.main_window, 'set_busy'):
            self.main_window.set_busy(True)
        try:
            for report in reports:
                name = report.get('Name', 'Без имени') or 'report'
                report_type = PowerBIReportServerClient.normalize_report_type(
                    report.get('ReportType', 'PowerBIReports')
                )
                if report_type != 'PowerBIReports':
                    notes.append(f"{name}: документация только для PBIX (.rdl пропущен)")
                    continue
                base = _safe_filename(name)
                basename = base
                counter = 1
                while basename.lower() in used_names:
                    basename = f"{base}_{counter}"
                    counter += 1
                used_names.add(basename.lower())
                try:
                    content = client.download_report_content(report.get('Id', ''), report_type)
                    result = self._documentation_from_content(
                        content, name, directory, basename
                    )
                    saved += 1
                    self._log_documentation_result(name, result)
                except Exception as e:
                    errors.append(f"{name}: {e}")
                    self.main_window.log_message(
                        f"✗ Ошибка документации '{name}': {e}"
                    )
        finally:
            if hasattr(self.main_window, 'set_busy'):
                self.main_window.set_busy(False)
        summary = f"Документация создана: {saved} из {len(reports)} в {directory}"
        if errors:
            summary += f". Ошибок: {len(errors)}"
        self.main_window.log_message(summary)
        if hasattr(self.main_window, 'show_toast'):
            self.main_window.show_toast(summary, "success" if saved and not errors else "error")
        details = errors + notes
        if details:
            QMessageBox.warning(self.main_window, "Документация PBIRS",
                                summary + "\n" + "\n".join(details))
        else:
            QMessageBox.information(self.main_window, "Документация PBIRS", summary)

    def create_cloud_reports_documentation(self, datasets):
        """Создаёт документацию по отчётам облака выбранных датасетов."""
        if not datasets:
            self.main_window.log_message("Не выбраны датасеты для документации")
            return
        client = self.main_window.client
        if not client or not hasattr(client, 'export_report_pbix'):
            self.main_window.log_message("✗ Клиент Power BI не поддерживает экспорт PBIX")
            return
        directory = self._choose_docs_directory(
            "Папка для документации из облака (MD и HTML)"
        )
        if not directory:
            return
        saved = 0
        errors = []
        notes = []
        used_names = set()
        if hasattr(self.main_window, 'set_busy'):
            self.main_window.set_busy(True)
        try:
            for ds in datasets:
                ds_name = ds.get('name', 'Без имени') or 'dataset'
                ws_id = ds.get('workspaceId') or ds.get('workspace_id') or self.main_window.current_workspace
                ds_id = ds.get('id') or ds.get('datasetId')
                if not ws_id or not ds_id:
                    errors.append(f"{ds_name}: нет ID рабочей области или датасета")
                    continue
                try:
                    reports = client.get_reports_in_workspace(ws_id)
                except Exception as e:
                    errors.append(f"{ds_name}: не удалось получить отчёты ({e})")
                    continue
                bound = [r for r in reports if r.get('datasetId') == ds_id]
                if not bound:
                    notes.append(f"{ds_name}: отчёт не найден (только модель данных)")
                    self.main_window.log_message(
                        f"⚠ '{ds_name}': документация не создана — в рабочей области "
                        "нет отчёта на этом датасете"
                    )
                    continue
                for rep in bound:
                    rep_id = rep.get('id', '')
                    rep_name = rep.get('name') or ds_name
                    base = _safe_filename(rep_name)
                    basename = base
                    counter = 1
                    while basename.lower() in used_names:
                        basename = f"{base}_{counter}"
                        counter += 1
                    used_names.add(basename.lower())
                    try:
                        content = client.export_report_pbix(ws_id, rep_id)
                        result = self._documentation_from_content(
                            content, rep_name, directory, basename
                        )
                        saved += 1
                        self._log_documentation_result(rep_name, result)
                    except Exception as e:
                        errors.append(f"{rep_name}: {e}")
                        self.main_window.log_message(
                            f"✗ Ошибка документации '{rep_name}': {e}"
                        )
        finally:
            if hasattr(self.main_window, 'set_busy'):
                self.main_window.set_busy(False)
        summary = f"Документация из облака создана: {saved} в {directory}"
        if errors:
            summary += f". Ошибок: {len(errors)}"
        self.main_window.log_message(summary)
        if hasattr(self.main_window, 'show_toast'):
            self.main_window.show_toast(summary, "success" if saved and not errors else "error")
        details = errors + notes
        if details:
            QMessageBox.warning(self.main_window, "Документация из облака",
                                summary + "\n" + "\n".join(details))
        else:
            QMessageBox.information(self.main_window, "Документация из облака", summary)

    def check_pbirs_report_permissions(self, report_id: str) -> bool:
        """
        Проверяет права доступа к отчёту.
        
        Args:
            report_id: ID отчёта
        
        Returns:
            True если есть права на управление, False если нет
        """
        client = self.main_window.client
        if not client or not hasattr(client, 'check_report_permissions'):
            return False
        
        try:
            return client.check_report_permissions(report_id)
        except Exception as e:
            self.main_window.log_message(f"⚠ Не удалось проверить права для отчёта: {e}")
            return False


if __name__ == "__main__":
    # Тестирование модуля
    logging.basicConfig(level=logging.INFO)
    print("Тестирование модуля PBIRS Operations...")
    print("Модуль готов к использованию.")