from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QAction, QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from fluxconverter.core.convert import (
    AUDIO_FORMATS,
    IMAGE_FORMATS,
    VIDEO_FORMATS,
    ConvertOptions,
    Destination,
    codecs_for_format,
    convert_file,
)
from fluxconverter.core.probe import kind_for_path, probe

TAB_KINDS = ("audio", "video", "image")
FILE_FILTERS = {
    "audio": "Audio Files (*.mp3 *.wav *.flac *.m4a *.aac *.ogg *.opus)",
    "video": "Video Files (*.mp4 *.webm *.avi *.mov *.mkv *.m4v)",
    "image": "Image Files (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp)",
}
TABLE_HEADERS = {
    "audio": ["File", "Size", "Bitrate", "Sample rate", "Channels", "Status"],
    "video": ["File", "Size", "Resolution", "Duration", "Codec", "Bitrate", "Status"],
    "image": ["File", "Size", "Dimensions", "Format", "Status"],
}


class ConvertWorker(QThread):
    row_started = Signal(int)
    row_progress = Signal(int, int)
    row_finished = Signal(int, bool, str)
    batch_finished = Signal(int, int)

    def __init__(self, jobs: list[tuple[int, Path, ConvertOptions, Destination]]):
        super().__init__()
        self.jobs = jobs
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        succeeded = 0
        failed = 0
        for row, path, options, destination in self.jobs:
            if self._cancel:
                self.row_finished.emit(row, False, "Cancelled")
                failed += 1
                continue
            self.row_started.emit(row)
            try:
                result = convert_file(
                    path,
                    options,
                    destination,
                    on_progress=lambda percent, current=row: self.row_progress.emit(current, percent),
                )
                succeeded += 1
                self.row_finished.emit(row, True, str(result.output_path))
            except Exception as exc:
                failed += 1
                self.row_finished.emit(row, False, str(exc))
        self.batch_finished.emit(succeeded, failed)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("FluxConverter")
        screen = QApplication.primaryScreen()
        available = screen.availableGeometry() if screen else None
        width = min(980, available.width() - 24) if available else 980
        height = min(640, available.height() - 24) if available else 640
        self.resize(width, height)
        self.setMinimumSize(760, 520)
        self.setAcceptDrops(True)
        self.worker: ConvertWorker | None = None
        self.last_dir = str(Path.home())

        self._build_toolbar()
        self._build_body()
        self._update_status()

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("Main")
        toolbar.setMovable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(Qt.TopToolBarArea, toolbar)

        self.act_add_files = QAction("Add files", self)
        self.act_add_folder = QAction("Add folder", self)
        self.act_remove = QAction("Remove", self)
        self.act_convert = QAction("Convert", self)
        self.act_cancel = QAction("Cancel", self)
        self.act_cancel.setEnabled(False)

        toolbar.addAction(self.act_add_files)
        toolbar.addAction(self.act_add_folder)
        toolbar.addAction(self.act_remove)
        toolbar.addSeparator()
        toolbar.addAction(self.act_convert)
        toolbar.addAction(self.act_cancel)

        self.act_add_files.triggered.connect(self.add_files)
        self.act_add_folder.triggered.connect(self.add_folder)
        self.act_remove.triggered.connect(self.remove_selected)
        self.act_convert.triggered.connect(self.convert_queue)
        self.act_cancel.triggered.connect(self.cancel_conversion)

    def _build_body(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)

        self.tabs = QTabWidget()
        self.tables: dict[str, QTableWidget] = {}
        self.tabs.addTab(self._audio_tab(), "Audio")
        self.tabs.addTab(self._video_tab(), "Video")
        self.tabs.addTab(self._image_tab(), "Image")
        self.tabs.currentChanged.connect(lambda _: self._update_status())
        layout.addWidget(self.tabs)
        layout.addLayout(self._destination_controls())

        status = QStatusBar()
        self.setStatusBar(status)

    def _audio_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self.tables["audio"] = self._make_table("audio")
        layout.addWidget(self.tables["audio"])

        controls = QHBoxLayout()
        format_box = QGroupBox("Output")
        grid = QGridLayout(format_box)
        grid.addWidget(QLabel("Format"), 0, 0)
        self.audio_format = QComboBox()
        self.audio_format.addItems(AUDIO_FORMATS)
        grid.addWidget(self.audio_format, 0, 1)
        grid.addWidget(QLabel("Sample rate"), 1, 0)
        self.audio_sample = QComboBox()
        self.audio_sample.addItems(["Keep original", "44100 Hz", "48000 Hz", "32000 Hz", "22050 Hz"])
        grid.addWidget(self.audio_sample, 1, 1)
        controls.addWidget(format_box)

        bitrate_box = QGroupBox("Bitrate")
        grid = QGridLayout(bitrate_box)
        grid.addWidget(QLabel("Rate (kbps)"), 0, 0)
        self.audio_bitrate = QSpinBox()
        self.audio_bitrate.setRange(32, 320)
        self.audio_bitrate.setValue(192)
        grid.addWidget(self.audio_bitrate, 0, 1)
        controls.addWidget(bitrate_box)
        controls.addStretch()
        layout.addLayout(controls)
        return tab

    def _video_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self.tables["video"] = self._make_table("video")
        layout.addWidget(self.tables["video"])

        controls = QHBoxLayout()
        format_box = QGroupBox("Output")
        grid = QGridLayout(format_box)
        grid.addWidget(QLabel("Format"), 0, 0)
        self.video_format = QComboBox()
        self.video_format.addItems(VIDEO_FORMATS)
        self.video_format.currentTextChanged.connect(self._sync_video_codecs)
        grid.addWidget(self.video_format, 0, 1)
        grid.addWidget(QLabel("Codec"), 1, 0)
        self.video_codec = QComboBox()
        grid.addWidget(self.video_codec, 1, 1)
        controls.addWidget(format_box)

        quality_box = QGroupBox("Quality")
        grid = QGridLayout(quality_box)
        grid.addWidget(QLabel("Resolution"), 0, 0)
        self.video_resolution = QComboBox()
        self.video_resolution.addItems(
            ["Original", "4K (3840x2160)", "1080p (1920x1080)", "720p (1280x720)", "480p (854x480)"]
        )
        grid.addWidget(self.video_resolution, 0, 1)
        grid.addWidget(QLabel("Bitrate"), 1, 0)
        self.video_bitrate = QComboBox()
        self.video_bitrate.addItems(["Auto", "50 Mbps", "25 Mbps", "10 Mbps", "5 Mbps", "2 Mbps"])
        grid.addWidget(self.video_bitrate, 1, 1)
        controls.addWidget(quality_box)
        controls.addStretch()
        layout.addLayout(controls)
        self._sync_video_codecs(self.video_format.currentText())
        return tab

    def _image_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self.tables["image"] = self._make_table("image")
        layout.addWidget(self.tables["image"])

        controls = QHBoxLayout()
        format_box = QGroupBox("Output")
        grid = QGridLayout(format_box)
        grid.addWidget(QLabel("Format"), 0, 0)
        self.image_format = QComboBox()
        self.image_format.addItems(IMAGE_FORMATS)
        grid.addWidget(self.image_format, 0, 1)
        grid.addWidget(QLabel("Quality"), 1, 0)
        self.image_quality = QSpinBox()
        self.image_quality.setRange(1, 100)
        self.image_quality.setValue(80)
        grid.addWidget(self.image_quality, 1, 1)
        controls.addWidget(format_box)

        resize_box = QGroupBox("Resize")
        grid = QGridLayout(resize_box)
        self.image_resize = QCheckBox("Resize images")
        grid.addWidget(self.image_resize, 0, 0, 1, 2)
        grid.addWidget(QLabel("Width"), 1, 0)
        self.image_width = QSpinBox()
        self.image_width.setRange(1, 8192)
        self.image_width.setValue(1920)
        grid.addWidget(self.image_width, 1, 1)
        grid.addWidget(QLabel("Height"), 2, 0)
        self.image_height = QSpinBox()
        self.image_height.setRange(1, 8192)
        self.image_height.setValue(1080)
        grid.addWidget(self.image_height, 2, 1)
        self.image_keep_aspect = QCheckBox("Keep aspect ratio")
        self.image_keep_aspect.setChecked(True)
        grid.addWidget(self.image_keep_aspect, 3, 0, 1, 2)
        controls.addWidget(resize_box)
        controls.addStretch()
        layout.addLayout(controls)
        return tab

    def _destination_controls(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        box = QGroupBox("Destination")
        grid = QGridLayout(box)
        self.rb_custom = QRadioButton("Custom folder")
        self.rb_custom.setChecked(True)
        self.dest_edit = QLineEdit(str(self._default_destination()))
        self.btn_browse = QPushButton("Browse")
        self.rb_output_folder = QRadioButton('Create an "output" folder next to each file')
        self.rb_replace = QRadioButton("Replace original")
        grid.addWidget(self.rb_custom, 0, 0)
        grid.addWidget(self.dest_edit, 0, 1)
        grid.addWidget(self.btn_browse, 0, 2)
        grid.addWidget(self.rb_output_folder, 1, 0, 1, 3)
        grid.addWidget(self.rb_replace, 2, 0, 1, 3)
        self.btn_browse.clicked.connect(self.choose_destination)
        layout.addWidget(box)
        return layout

    def _make_table(self, kind: str) -> QTableWidget:
        headers = TABLE_HEADERS[kind]
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.setSelectionMode(QTableWidget.ExtendedSelection)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setStretchLastSection(True)
        return table

    def current_kind(self) -> str:
        return TAB_KINDS[self.tabs.currentIndex()]

    def current_table(self) -> QTableWidget:
        return self.tables[self.current_kind()]

    def add_files(self) -> None:
        kind = self.current_kind()
        files, _ = QFileDialog.getOpenFileNames(
            self, f"Add {kind} files", self.last_dir, FILE_FILTERS[kind]
        )
        if files:
            self.last_dir = str(Path(files[0]).parent)
            for path in files:
                self._add_path(Path(path), kind)

    def add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Add folder", self.last_dir)
        if not folder:
            return
        self.last_dir = folder
        kind = self.current_kind()
        added = 0
        for path in sorted(Path(folder).iterdir()):
            if path.is_file() and kind_for_path(path) == kind:
                self._add_path(path, kind)
                added += 1
        if added == 0:
            QMessageBox.information(self, "No matching files", f"No {kind} files were found in that folder.")

    def remove_selected(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        table = self.current_table()
        rows = sorted({index.row() for index in table.selectedIndexes()}, reverse=True)
        for row in rows:
            table.removeRow(row)
        self._update_status()

    def choose_destination(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose destination", self.dest_edit.text())
        if folder:
            self.dest_edit.setText(folder)
            self.rb_custom.setChecked(True)

    def convert_queue(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        kind = self.current_kind()
        table = self.current_table()
        if table.rowCount() == 0:
            QMessageBox.information(self, "Nothing to convert", "Add files to the queue first.")
            return

        destination = self._current_destination()
        if destination is None:
            return
        if destination.mode == "replace":
            answer = QMessageBox.question(
                self,
                "Replace original files?",
                "Converted files will replace the originals. Continue?",
            )
            if answer != QMessageBox.Yes:
                return

        options = self._current_options(kind)
        jobs = []
        for row in range(table.rowCount()):
            path = Path(table.item(row, 0).data(Qt.UserRole))
            jobs.append((row, path, options, destination))
            self._set_status(table, row, "Queued")

        self._set_busy(True)
        self.worker = ConvertWorker(jobs)
        self.worker.row_started.connect(lambda row: self._set_status(self.current_table(), row, "Converting..."))
        self.worker.row_progress.connect(self._on_progress)
        self.worker.row_finished.connect(self._on_row_finished)
        self.worker.batch_finished.connect(self._on_batch_finished)
        self.worker.start()
        self.statusBar().showMessage(f"Converting {len(jobs)} file(s)...")

    def cancel_conversion(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.statusBar().showMessage("Cancelling after the current file...")

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.toLocalFile()]
        added = 0
        for path in paths:
            if path.is_dir():
                for child in sorted(path.iterdir()):
                    added += int(self._add_dropped(child))
            else:
                added += int(self._add_dropped(path))
        if added:
            self._update_status()
        event.acceptProposedAction()

    def _add_dropped(self, path: Path) -> bool:
        kind = kind_for_path(path)
        if kind is None:
            return False
        self.tabs.setCurrentIndex(TAB_KINDS.index(kind))
        self._add_path(path, kind)
        return True

    def _add_path(self, path: Path, kind: str) -> None:
        table = self.tables[kind]
        for row in range(table.rowCount()):
            existing = table.item(row, 0)
            if existing and existing.data(Qt.UserRole) == str(path):
                return

        row = table.rowCount()
        table.insertRow(row)
        name_item = QTableWidgetItem(path.name)
        name_item.setData(Qt.UserRole, str(path))
        name_item.setToolTip(str(path))
        table.setItem(row, 0, name_item)

        try:
            info = probe(path)
            values = self._row_values(kind, info)
        except Exception as exc:
            values = ["—"] * (table.columnCount() - 2)
            table.setItem(row, table.columnCount() - 1, QTableWidgetItem(f"Unreadable: {exc}"))
            for column, value in enumerate(values, start=1):
                table.setItem(row, column, QTableWidgetItem(value))
            self._update_status()
            return

        for column, value in enumerate(values, start=1):
            table.setItem(row, column, QTableWidgetItem(value))
        table.setItem(row, table.columnCount() - 1, QTableWidgetItem("Queued"))
        self._update_status()

    def _row_values(self, kind: str, info) -> list[str]:
        size = _format_size(info.size_bytes)
        if kind == "audio":
            return [
                size,
                f"{info.bitrate_kbps} kbps" if info.bitrate_kbps else "—",
                f"{info.sample_rate} Hz" if info.sample_rate else "—",
                str(info.channels) if info.channels else "—",
            ]
        if kind == "video":
            resolution = f"{info.width}x{info.height}" if info.width and info.height else "—"
            return [
                size,
                resolution,
                _format_duration(info.duration_sec),
                info.codec or "—",
                f"{info.bitrate_kbps} kbps" if info.bitrate_kbps else "—",
            ]
        dimensions = f"{info.width}x{info.height}" if info.width and info.height else "—"
        return [size, dimensions, info.format_name or "—"]

    def _current_options(self, kind: str) -> ConvertOptions:
        if kind == "audio":
            sample = self.audio_sample.currentText()
            sample_rate = None if sample == "Keep original" else int(sample.split()[0])
            return ConvertOptions(
                kind="audio",
                output_format=self.audio_format.currentText(),
                audio_bitrate_kbps=self.audio_bitrate.value(),
                sample_rate=sample_rate,
            )
        if kind == "video":
            return ConvertOptions(
                kind="video",
                output_format=self.video_format.currentText(),
                video_codec=self.video_codec.currentText(),
                resolution=self.video_resolution.currentText(),
                video_bitrate=self.video_bitrate.currentText(),
            )
        return ConvertOptions(
            kind="image",
            output_format=self.image_format.currentText(),
            quality=self.image_quality.value(),
            resize=self.image_resize.isChecked(),
            width=self.image_width.value(),
            height=self.image_height.value(),
            keep_aspect=self.image_keep_aspect.isChecked(),
        )

    def _current_destination(self) -> Destination | None:
        if self.rb_replace.isChecked():
            return Destination(mode="replace")
        if self.rb_output_folder.isChecked():
            return Destination(mode="output_folder")
        folder = self.dest_edit.text().strip()
        if not folder:
            QMessageBox.warning(self, "Destination needed", "Choose a destination folder.")
            return None
        return Destination(mode="custom", custom_dir=Path(folder))

    def _sync_video_codecs(self, output_format: str) -> None:
        current = self.video_codec.currentText()
        self.video_codec.blockSignals(True)
        self.video_codec.clear()
        self.video_codec.addItems(codecs_for_format(output_format))
        if current in codecs_for_format(output_format):
            self.video_codec.setCurrentText(current)
        self.video_codec.blockSignals(False)

    def _on_progress(self, row: int, percent: int) -> None:
        self._set_status(self.current_table(), row, f"Converting... {percent}%")

    def _on_row_finished(self, row: int, ok: bool, detail: str) -> None:
        table = self.current_table()
        if ok:
            self._set_status(table, row, "Done")
            item = table.item(row, table.columnCount() - 1)
            if item:
                item.setToolTip(detail)
        else:
            self._set_status(table, row, "Failed")
            item = table.item(row, table.columnCount() - 1)
            if item:
                item.setToolTip(detail)

    def _on_batch_finished(self, succeeded: int, failed: int) -> None:
        self._set_busy(False)
        self.statusBar().showMessage(f"Finished: {succeeded} converted, {failed} failed")
        if failed:
            QMessageBox.warning(
                self,
                "Conversion finished",
                f"{succeeded} file(s) converted, {failed} failed.\nHover a Failed row to see the error.",
            )
        else:
            QMessageBox.information(self, "Conversion finished", f"{succeeded} file(s) converted.")

    def _set_status(self, table: QTableWidget, row: int, text: str) -> None:
        table.setItem(row, table.columnCount() - 1, QTableWidgetItem(text))

    def _set_busy(self, busy: bool) -> None:
        self.act_add_files.setEnabled(not busy)
        self.act_add_folder.setEnabled(not busy)
        self.act_remove.setEnabled(not busy)
        self.act_convert.setEnabled(not busy)
        self.act_cancel.setEnabled(busy)
        self.tabs.setEnabled(not busy)

    def _update_status(self) -> None:
        count = self.current_table().rowCount()
        if count == 0:
            self.statusBar().showMessage("No files loaded")
        else:
            self.statusBar().showMessage(f"{count} file(s) in the {self.current_kind()} queue")

    def _default_destination(self) -> Path:
        desktop = Path.home() / "Desktop"
        return desktop if desktop.exists() else Path.home()


def _format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.2f} MB"


def _format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    total = round(seconds)
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours:d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:d}:{secs:02d}"


def main() -> None:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
