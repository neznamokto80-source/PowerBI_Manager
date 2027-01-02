#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Вкладка «Документация»: общая для облака и сервера, работает и без подключения.

Источник: отчёт из загруженного списка текущего режима или локальный файл
.pbit/.pbix. Результат: один HTML-файл FSD.
"""

import os
import re
import shutil
import tempfile
from datetime import datetime

from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox,
    QLabel, QComboBox, QLineEdit, QPushButton, QTextEdit, QProgressBar,
    QFileDialog, QMessageBox,
)

from src.docgen import generate_documentation
from src.utils.background import run_in_background

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def default_docs_dir() -> str:
    """Папка документации по умолчанию."""
    generated = os.path.join(_PROJECT_ROOT, 'docs', 'generated')
    os.makedirs(generated, exist_ok=True)
    return generated


def sanitize_html_filename(name: str) -> str:
    """Приводит имя файла документации к безопасному виду с расширением .html."""
    raw = str(name or '').strip().replace('\\', '/')
    base = raw.rsplit('/', 1)[-1]
    stem = os.path.splitext(base)[0]
    stem = re.sub(r'[<>:"/\\|?*]+', ' ', stem)
    stem = ' '.join(stem.split()).strip(' .')
    if not stem or stem in ('.', '..'):
        stem = 'FSD_report'
    return f"{stem}.html"


def default_html_filename(report_name: str, when=None) -> str:
    """Имя HTML-файла по умолчанию: FSD_<отчёт>_<дата_и_время>.html."""
    raw = str(report_name or 'report').strip().replace('\\', '/')
    base = raw.rsplit('/', 1)[-1]
    stem = os.path.splitext(base)[0]
    stem = re.sub(r'[<>:"/\\|?*]+', ' ', stem)
    stem = ' '.join(stem.split()).strip(' .') or 'report'
    stamp = (when or datetime.now()).strftime('%Y%m%d_%H%M%S')
    return f"FSD_{stem}_{stamp}.html"


class DocumentationTab(QWidget):
    """Вкладка создания HTML-документации по отчёту Power BI."""

    FILE_KIND = 'file'

    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self.main_window = main_window
        self.generated = None
        self.html_path = ''
        self.output_dir = ''
        self._filename_auto = True
        self._busy = False
        self._build_ui()
        self.refresh_sources()

    # ---------- Интерфейс ----------

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        title = QLabel("Документация по отчёту Power BI (FSD)")
        font = title.font()
        font.setBold(True)
        font.setPointSize(font.pointSize() + 2)
        title.setFont(font)
        layout.addWidget(title)

        hint = QLabel(
            "Создаёт один HTML-файл: модель, меры, связи, схема, листы, "
            "фильтры, RLS. Работает и без подключения — выберите файл "
            ".pbit или .pbix."
        )
        hint.setWordWrap(True)
        hint.setObjectName("subtitle")
        layout.addWidget(hint)

        source_group = QGroupBox("Источник")
        source_form = QFormLayout(source_group)
        source_form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        self.source_combo = QComboBox()
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        source_form.addRow("Отчёт:", self.source_combo)

        file_row = QHBoxLayout()
        file_row.setSpacing(6)
        self.file_edit = QLineEdit()
        self.file_edit.setPlaceholderText("Выберите файл .pbit или .pbix")
        self.file_edit.textChanged.connect(self._on_file_changed)
        file_row.addWidget(self.file_edit, 1)
        self.browse_file_btn = QPushButton("Обзор…")
        self.browse_file_btn.setObjectName("secondary")
        self.browse_file_btn.clicked.connect(self._browse_file)
        file_row.addWidget(self.browse_file_btn)
        source_form.addRow("Файл:", file_row)

        self.source_hint = QLabel("")
        self.source_hint.setWordWrap(True)
        self.source_hint.setObjectName("muted")
        source_form.addRow("", self.source_hint)
        layout.addWidget(source_group)

        output_group = QGroupBox("Результат")
        output_form = QFormLayout(output_group)
        output_form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        folder_row = QHBoxLayout()
        folder_row.setSpacing(6)
        self.output_edit = QLineEdit(default_docs_dir())
        self.output_edit.setPlaceholderText("Папка для файла .html")
        folder_row.addWidget(self.output_edit, 1)
        self.browse_output_btn = QPushButton("Обзор…")
        self.browse_output_btn.setObjectName("secondary")
        self.browse_output_btn.clicked.connect(self._browse_output)
        folder_row.addWidget(self.browse_output_btn)
        output_form.addRow("Папка:", folder_row)

        self.filename_edit = QLineEdit()
        self.filename_edit.setPlaceholderText("FSD_отчёт_дата.html")
        self.filename_edit.textEdited.connect(self._on_filename_edited)
        output_form.addRow("Имя файла:", self.filename_edit)
        layout.addWidget(output_group)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.generate_btn = QPushButton("Создать документацию")
        self.generate_btn.setObjectName("primary")
        self.generate_btn.clicked.connect(self._generate)
        buttons.addWidget(self.generate_btn)

        self.open_html_btn = QPushButton("Открыть HTML")
        self.open_html_btn.setObjectName("secondary")
        self.open_html_btn.setEnabled(False)
        self.open_html_btn.clicked.connect(self._open_html)
        buttons.addWidget(self.open_html_btn)

        self.open_folder_btn = QPushButton("Открыть папку")
        self.open_folder_btn.setObjectName("secondary")
        self.open_folder_btn.setEnabled(False)
        self.open_folder_btn.clicked.connect(self._open_folder)
        buttons.addWidget(self.open_folder_btn)

        self.refresh_sources_btn = QPushButton("Обновить список")
        self.refresh_sources_btn.setObjectName("secondary")
        self.refresh_sources_btn.clicked.connect(self.refresh_sources)
        buttons.addWidget(self.refresh_sources_btn)
        buttons.addStretch()
        layout.addLayout(buttons)

        self.log_edit = QTextEdit()
        self.log_edit.setReadOnly(True)
        self.log_edit.setPlaceholderText("Здесь появится результат генерации.")
        layout.addWidget(self.log_edit, 1)

    # ---------- Источники ----------

    def _mode(self) -> str:
        return getattr(self.main_window, 'current_mode', 'service')

    def _is_connected(self) -> bool:
        if not getattr(self.main_window, '_connected', False):
            return False
        client = getattr(self.main_window, 'client', None)
        if client is None:
            return False
        if self._mode() == 'server':
            return hasattr(client, 'download_report_content')
        return hasattr(client, 'export_report_pbix')

    def refresh_sources(self):
        """Заполняет список отчётов текущего режима. Без подключения — только файл."""
        combo = self.source_combo
        previous = combo.currentData() if combo.count() else None
        previous_kind = previous.get('kind') if isinstance(previous, dict) else None
        previous_id = (
            previous.get('id') or previous.get('report_id')
            if isinstance(previous, dict) and previous.get('kind') != self.FILE_KIND
            else None
        )
        combo.blockSignals(True)
        try:
            combo.clear()
            if self._is_connected() and self._mode() == 'server':
                reports = getattr(self.main_window, 'pbirs_reports', None) or []
                for report in reports:
                    report_type = str(report.get('ReportType') or '')
                    if 'powerbi' not in report_type.lower():
                        continue
                    name = report.get('Name') or 'Без имени'
                    folder = report.get('FolderDisplay') or report.get('Path') or '/'
                    combo.addItem(f"{name} — {folder}", {
                        'kind': 'pbirs',
                        'id': report.get('Id', ''),
                        'name': name,
                        'report_type': report_type or 'PowerBIReports',
                    })
            elif self._is_connected() and self._mode() != 'server':
                datasets = getattr(self.main_window, 'datasets', None) or []
                for ds in datasets:
                    if not isinstance(ds, dict):
                        continue
                    report_id = ds.get('report_id') or ds.get('reportId')
                    if not report_id:
                        continue
                    name = ds.get('name') or 'Без имени'
                    ws_id = (ds.get('workspaceId') or ds.get('workspace_id')
                             or getattr(self.main_window, 'current_workspace', '') or '')
                    combo.addItem(f"{name} — облако", {
                        'kind': 'cloud',
                        'id': ds.get('id') or ds.get('datasetId') or '',
                        'report_id': report_id,
                        'workspace_id': ws_id,
                        'name': name,
                    })
            combo.addItem("Файл с диска (.pbit или .pbix)", {'kind': self.FILE_KIND})
            if combo.count() == 0:
                combo.addItem("Файл с диска (.pbit или .pbix)", {'kind': self.FILE_KIND})
            target = 0
            if previous_kind and previous_kind != self.FILE_KIND and previous_id:
                for i in range(combo.count()):
                    data = combo.itemData(i)
                    if (isinstance(data, dict) and data.get('kind') == previous_kind
                            and (data.get('id') or data.get('report_id')) == previous_id):
                        target = i
                        break
            elif previous_kind == self.FILE_KIND:
                target = combo.count() - 1
            combo.setCurrentIndex(target)
        finally:
            combo.blockSignals(False)
        self._on_source_changed()

    def _current_source(self):
        data = self.source_combo.currentData()
        return data if isinstance(data, dict) else {'kind': self.FILE_KIND}

    def _on_source_changed(self, *_args):
        source = self._current_source()
        is_file = source.get('kind') == self.FILE_KIND
        self.file_edit.setEnabled(is_file and not self._busy)
        self.browse_file_btn.setEnabled(is_file and not self._busy)
        if is_file:
            if self._is_connected():
                self.source_hint.setText(
                    "Можно выбрать отчёт из списка выше или файл .pbit/.pbix."
                )
            else:
                self.source_hint.setText(
                    "Нет подключения: выберите локальный файл .pbit или .pbix."
                )
            self._refresh_auto_filename()
        else:
            self.source_hint.setText(
                "Отчёт будет скачан с сервера (или экспортирован из облака) "
                "и преобразован в HTML-документацию."
            )
            self._refresh_auto_filename(source.get('name') or 'report')

    def _refresh_auto_filename(self, name=None):
        if not self._filename_auto:
            return
        if name is None:
            path = self.file_edit.text().strip()
            name = os.path.basename(path) if path else 'report'
        self.filename_edit.setText(default_html_filename(name))

    def _on_file_changed(self, *_args):
        if self._current_source().get('kind') != self.FILE_KIND:
            return
        if self._filename_auto:
            path = self.file_edit.text().strip()
            if path:
                self.filename_edit.setText(default_html_filename(path))

    def _on_filename_edited(self, *_args):
        self._filename_auto = False

    def select_pbirs_report(self, report):
        """Выбирает отчёт PBIRS в списке источников."""
        if not isinstance(report, dict):
            return False
        report_id = report.get('Id')
        for i in range(self.source_combo.count()):
            data = self.source_combo.itemData(i)
            if (isinstance(data, dict) and data.get('kind') == 'pbirs'
                    and data.get('id') == report_id):
                self.source_combo.setCurrentIndex(i)
                return True
        return False

    # ---------- Диалоги выбора ----------

    def _browse_file(self):
        start_dir = ''
        current = self.file_edit.text().strip()
        if current:
            start_dir = os.path.dirname(current) if os.path.isfile(current) else current
        if not start_dir or not os.path.isdir(start_dir):
            start_dir = default_docs_dir()
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите файл Power BI", start_dir,
            "Файлы Power BI (*.pbit *.pbix);;Шаблоны (*.pbit);;"
            "Отчёты (*.pbix);;Все файлы (*)"
        )
        if path:
            self.file_edit.setText(path)

    def _browse_output(self):
        start_dir = self.output_edit.text().strip() or default_docs_dir()
        if not os.path.isdir(start_dir):
            start_dir = default_docs_dir()
        directory = QFileDialog.getExistingDirectory(
            self, "Папка для документации", start_dir
        )
        if directory:
            self.output_edit.setText(directory)

    # ---------- Генерация ----------

    def _set_busy(self, busy: bool):
        self._busy = bool(busy)
        self.progress.setVisible(self._busy)
        self.generate_btn.setEnabled(not self._busy)
        self.source_combo.setEnabled(not self._busy)
        self.refresh_sources_btn.setEnabled(not self._busy)
        is_file = self._current_source().get('kind') == self.FILE_KIND
        self.file_edit.setEnabled(is_file and not self._busy)
        self.browse_file_btn.setEnabled(is_file and not self._busy)
        self.output_edit.setEnabled(not self._busy)
        self.filename_edit.setEnabled(not self._busy)
        self.browse_output_btn.setEnabled(not self._busy)
        if self._busy:
            self.open_html_btn.setEnabled(False)
            self.open_folder_btn.setEnabled(False)

    def _append_log(self, text: str):
        self.log_edit.append(text)
        QApplication.processEvents()

    def _generate(self):
        if self._busy:
            return
        source = self._current_source()
        kind = source.get('kind') or self.FILE_KIND
        report_name = ''
        local_path = ''
        client = getattr(self.main_window, 'client', None)

        if kind == self.FILE_KIND:
            local_path = os.path.expanduser(self.file_edit.text().strip())
            if not local_path:
                QMessageBox.warning(
                    self, "Документация",
                    "Выберите файл .pbit или .pbix."
                )
                return
            if not local_path.lower().endswith(('.pbit', '.pbix')):
                QMessageBox.warning(
                    self, "Документация",
                    "Выберите файл с расширением .pbit или .pbix."
                )
                return
            if not os.path.isfile(local_path):
                QMessageBox.warning(
                    self, "Документация", f"Файл не найден:\n{local_path}"
                )
                return
            report_name = os.path.splitext(os.path.basename(local_path))[0]
        else:
            report_name = source.get('name') or 'report'
            if not self._is_connected() or client is None:
                QMessageBox.warning(
                    self, "Документация",
                    "Нет подключения к источнику данных. Выберите файл "
                    ".pbit или .pbix в поле «Файл»."
                )
                return
            if kind == 'pbirs':
                report_type = str(source.get('report_type') or 'PowerBIReports')
                if 'powerbi' not in report_type.lower():
                    QMessageBox.warning(
                        self, "Документация",
                        "Документация создаётся только для отчётов Power BI "
                        "(.pbix). Paginated-отчёты (.rdl) не поддерживаются."
                    )
                    return
            elif kind == 'cloud' and not source.get('report_id'):
                QMessageBox.warning(
                    self, "Документация", "У выбранного отчёта нет ID."
                )
                return

        output_dir = os.path.expanduser(
            self.output_edit.text().strip() or default_docs_dir()
        )
        raw_filename = self.filename_edit.text().strip() or default_html_filename(report_name)
        filename = sanitize_html_filename(raw_filename)
        target = os.path.join(output_dir, filename)
        if os.path.exists(target):
            answer = QMessageBox.question(
                self, "Файл уже существует",
                f"Файл уже существует:\n{target}\n\nЗаменить его?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return

        self.log_edit.clear()
        self._append_log(f"Источник: {report_name}")
        if kind == self.FILE_KIND:
            self._append_log(f"Файл: {local_path}")
        elif kind == 'pbirs':
            self._append_log(f"Отчёт PBIRS: {report_name} (ID: {source.get('id', '')})")
        else:
            self._append_log(f"Отчёт облака: {report_name}")
        self._append_log(f"Папка: {output_dir}")
        self._append_log(f"Имя файла: {filename}")
        self._append_log("Генерация документации…")
        self._set_busy(True)

        def task():
            tmp_dir = None
            try:
                source_path = local_path
                basename = report_name
                if kind == 'pbirs':
                    content = client.download_report_content(
                        source.get('id', ''),
                        source.get('report_type') or 'PowerBIReports',
                    )
                    tmp_dir = tempfile.mkdtemp(prefix='pbirs_doc_')
                    source_path = os.path.join(tmp_dir, 'report.pbix')
                    with open(source_path, 'wb') as handle:
                        handle.write(content)
                elif kind == 'cloud':
                    ws_id = source.get('workspace_id') or getattr(
                        self.main_window, 'current_workspace', ''
                    )
                    ds_id = source.get('id')
                    reports = client.get_reports_in_workspace(ws_id)
                    bound = [r for r in reports if r.get('datasetId') == ds_id]
                    if not bound:
                        raise RuntimeError(
                            "В рабочей области нет отчёта на этом датасете"
                        )
                    rep_id = bound[0].get('id') or source.get('report_id')
                    content = client.export_report_pbix(ws_id, rep_id)
                    tmp_dir = tempfile.mkdtemp(prefix='cloud_doc_')
                    source_path = os.path.join(tmp_dir, 'report.pbix')
                    with open(source_path, 'wb') as handle:
                        handle.write(content)
                return generate_documentation(
                    source_path,
                    output_dir=output_dir,
                    basename=basename,
                    formats=('html',),
                    output_filename=filename,
                )
            finally:
                if tmp_dir:
                    shutil.rmtree(tmp_dir, ignore_errors=True)

        def done(result):
            self._set_busy(False)
            self.generated = result
            self.output_dir = result.get('output_dir', output_dir)
            self.html_path = result.get('html_path', target)
            self._append_log('')
            self._append_log(result.get('summary', 'Документация создана'))
            for warning in result.get('warnings') or []:
                self._append_log(f"Предупреждение: {warning}")
            for file_path in result.get('files') or []:
                self._append_log(f"Файл: {file_path}")
            self._append_log('')
            self._append_log("Готово.")
            self.open_folder_btn.setEnabled(bool(self.output_dir))
            self.open_html_btn.setEnabled(
                bool(self.html_path and os.path.isfile(self.html_path))
            )
            if hasattr(self.main_window, 'log_message'):
                self.main_window.log_message(
                    f"✓ Документация '{report_name}': {self.html_path}"
                )
            if hasattr(self.main_window, 'show_toast'):
                self.main_window.show_toast("Документация создана", "success")
            if self.html_path and os.path.isfile(self.html_path):
                answer = QMessageBox.question(
                    self, "Документация создана",
                    f"Документация создана:\n{self.html_path}\n\n"
                    "Открыть файл в браузере?",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
                )
                if answer == QMessageBox.Yes:
                    self._open_html()

        def fail(error):
            self._set_busy(False)
            self._append_log(f"Ошибка генерации: {error}")
            if hasattr(self.main_window, 'log_message'):
                self.main_window.log_message(
                    f"✗ Ошибка документации '{report_name}': {error}"
                )
            QMessageBox.warning(
                self, "Документация",
                f"Не удалось создать документацию:\n{error}"
            )

        run_in_background(self, task, done, fail)

    def _open_folder(self):
        if self.output_dir:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.output_dir))

    def _open_html(self):
        if self.html_path and os.path.isfile(self.html_path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.html_path))

    # ---------- События ----------

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_sources()

    def set_file(self, path: str):
        """Выбирает источник «Файл» и подставляет путь (для кнопки на панели)."""
        self.refresh_sources()
        file_row = self.source_combo.count() - 1
        if file_row >= 0:
            self.source_combo.setCurrentIndex(file_row)
        if path and str(path).strip():
            self.file_edit.setText(os.path.abspath(str(path).strip()))


__all__ = [
    "DocumentationTab", "default_docs_dir", "sanitize_html_filename",
    "default_html_filename",
]
