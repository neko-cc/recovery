"""主窗口布局。"""

import threading
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QSplitter, QLabel, QToolBar, QPushButton,
    QMessageBox, QTableView, QHeaderView,
)
from PySide6.QtCore import Qt, Signal, Slot, QObject, QTimer

from core.recovery_engine import RecoveryEngine, SafetyError, UnsupportedFileSystemError
from core.models import PartitionInfo, RecoverableFile, ScanMode
from gui.widgets.drive_selector import DriveSelectorWidget
from gui.widgets.file_tree_model import FileListModel
from gui.widgets.file_preview import FilePreviewWidget
from gui.widgets.filter_bar import FilterBarWidget
from gui.widgets.scan_progress import ScanProgressDialog
from gui.widgets.recovery_dialog import RecoveryDialog
from gui.widgets.log_panel import LogPanel


class _ScanSignals(QObject):
    progress = Signal(int, str)
    done = Signal(list)
    error = Signal(str)
    lost_found = Signal(list)
    recover_done = Signal(object)      # RecoveryResult
    recover_error = Signal(str)


class MainWindow(QMainWindow):
    """主窗口。"""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("数据恢复工具")
        self.setMinimumSize(1100, 700)
        self.resize(1280, 800)

        self.engine = RecoveryEngine()
        self.scan_results: list[RecoverableFile] = []
        self.file_model = FileListModel()
        self._cancel_event = threading.Event()
        self._progress_dialog = None
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(200)
        self._preview_timer.timeout.connect(self._do_preview)
        self._pending_preview_row = -1

        self._signals = _ScanSignals()
        self._signals.progress.connect(self._handle_progress)
        self._signals.done.connect(self._handle_scan_done)
        self._signals.error.connect(self._handle_scan_error)
        self._signals.lost_found.connect(self._handle_lost_found)
        self._signals.recover_done.connect(self._handle_recover_done)
        self._signals.recover_error.connect(self._handle_recover_error)

        self._setup_ui()
        self._setup_toolbar()
        self._setup_connections()

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)

        safety_label = QLabel("本工具仅以只读方式访问源磁盘，不会对您的数据造成二次损坏")
        safety_label.setObjectName("safetyLabel")
        safety_label.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(safety_label)

        splitter = QSplitter(Qt.Horizontal)

        self.drive_selector = DriveSelectorWidget()
        self.drive_selector.setMaximumWidth(320)
        self.drive_selector.setMinimumWidth(250)

        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(4, 4, 4, 4)

        self.filter_bar = FilterBarWidget()
        right_layout.addWidget(self.filter_bar)

        vsplitter = QSplitter(Qt.Vertical)

        self.table_view = self._create_table_view()
        vsplitter.addWidget(self.table_view)

        self.preview = FilePreviewWidget()
        vsplitter.addWidget(self.preview)

        vsplitter.setSizes([500, 200])
        right_layout.addWidget(vsplitter)

        splitter.addWidget(self.drive_selector)
        splitter.addWidget(right_widget)
        splitter.setSizes([280, 800])

        main_layout.addWidget(splitter)

        self.log_panel = LogPanel()
        self.log_panel.setMaximumHeight(120)
        main_layout.addWidget(self.log_panel)

        self.statusBar().showMessage("就绪 - 请选择驱动器或分区开始扫描")

    def _create_table_view(self) -> QTableView:
        table = QTableView()
        table.setModel(self.file_model)
        table.setAlternatingRowColors(True)
        table.setSortingEnabled(False)
        table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        table.setShowGrid(False)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(24)
        table.setWordWrap(False)

        header = table.horizontalHeader()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(0, 300)
        header.resizeSection(1, 100)
        header.resizeSection(2, 80)
        header.resizeSection(3, 80)

        return table

    def _setup_toolbar(self):
        toolbar = QToolBar("主工具栏")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        self.btn_scan = QPushButton("扫描")
        self.btn_scan.setEnabled(False)
        toolbar.addWidget(self.btn_scan)

        self.btn_stop = QPushButton("停止")
        self.btn_stop.setEnabled(False)
        toolbar.addWidget(self.btn_stop)

        toolbar.addSeparator()

        self.btn_recover = QPushButton("恢复选中文件")
        self.btn_recover.setEnabled(False)
        toolbar.addWidget(self.btn_recover)

        toolbar.addSeparator()

        self.btn_lost = QPushButton("扫描丢失分区")
        self.btn_lost.setEnabled(False)
        toolbar.addWidget(self.btn_lost)

    def _setup_connections(self):
        self.btn_scan.clicked.connect(self._on_scan)
        self.btn_stop.clicked.connect(self._on_stop)
        self.btn_recover.clicked.connect(self._on_recover)
        self.btn_lost.clicked.connect(self._on_scan_lost)

        self.drive_selector.partition_selected.connect(self._on_partition_selected)
        self.drive_selector.drive_selected.connect(self._on_drive_selected)

        self.table_view.selectionModel().selectionChanged.connect(self._on_selection_changed)
        self.filter_bar.filter_changed.connect(self._on_filter_changed)

    @Slot(str)
    def _on_drive_selected(self, drive_path: str):
        if not drive_path:
            return
        is_volume = drive_path.endswith(":") and len(drive_path) <= 7
        if is_volume:
            try:
                boot = self.engine.open_volume(drive_path)
                self.drive_selector.update_partitions([])
                self.btn_scan.setEnabled(True)
                self.btn_lost.setEnabled(False)
                self.log_panel.log(
                    f"已打开卷: {drive_path}, "
                    f"文件系统={self.engine.fs_type}, "
                    f"大小={boot.volume_size() / (1024**3):.1f} GB"
                )
            except Exception as e:
                self._show_drive_error(e)
        else:
            try:
                partitions = self.engine.open_drive(drive_path)
                self.drive_selector.update_partitions(partitions)
                self.btn_lost.setEnabled(True)
                self.log_panel.log(f"已打开: {drive_path}, 发现 {len(partitions)} 个分区")
            except Exception as e:
                self._show_drive_error(e)

    def _show_drive_error(self, e: Exception):
        err_str = str(e)
        if "5" in err_str or "拒绝" in err_str or "denied" in err_str.lower():
            QMessageBox.critical(
                self, "权限不足",
                "需要管理员权限才能访问磁盘。\n\n"
                "请右键点击程序，选择「以管理员身份运行」。"
            )
        elif isinstance(e, UnsupportedFileSystemError):
            QMessageBox.warning(self, "不支持的文件系统", str(e))
        else:
            QMessageBox.critical(self, "错误", f"无法打开驱动器:\n{e}")
        self.log_panel.log(f"打开驱动器失败: {e}")

    @Slot(object)
    def _on_partition_selected(self, partition: PartitionInfo):
        try:
            boot_sector = self.engine.select_partition(partition)
            self.btn_scan.setEnabled(True)
            self.log_panel.log(
                f"已选择分区: LBA={partition.start_lba}, "
                f"大小={partition.size_bytes / (1024**3):.1f} GB, "
                f"文件系统={self.engine.fs_type}"
            )
        except Exception as e:
            self.log_panel.log(f"选择分区失败: {e}")
            QMessageBox.critical(self, "错误", f"无法选择分区:\n{e}")

    def _on_scan(self):
        self._start_scan(ScanMode.NORMAL)

    def _on_scan_lost(self):
        self.log_panel.log("开始扫描丢失分区...")
        self.btn_lost.setEnabled(False)

        def worker():
            try:
                lost = self.engine.scan_lost_partitions(
                    lambda p, s: self._signals.progress.emit(p, s)
                )
                self._signals.lost_found.emit(lost)
            except Exception as e:
                self._signals.error.emit(str(e))

        threading.Thread(target=worker, daemon=True).start()

    @Slot(list)
    def _handle_lost_found(self, partitions: list):
        self.btn_lost.setEnabled(True)
        if partitions:
            self.drive_selector.add_lost_partitions(partitions)
            self.log_panel.log(f"发现 {len(partitions)} 个丢失分区!")
            QMessageBox.information(
                self, "扫描结果",
                f"发现 {len(partitions)} 个丢失的分区。\n"
                f"请在左侧列表中选择一个分区进行文件扫描。"
            )
        else:
            self.log_panel.log("未发现丢失分区")
            QMessageBox.information(self, "扫描结果", "未发现丢失的分区。")

    def _start_scan(self, mode: ScanMode):
        self.btn_scan.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.btn_recover.setEnabled(False)
        self.scan_results.clear()
        self.file_model.clear()

        self._cancel_event.clear()
        self._progress_dialog = ScanProgressDialog(self)
        self._progress_dialog.cancelled.connect(self._on_stop)
        self._progress_dialog.show()

        self.log_panel.log(f"开始扫描 (模式: {mode.value})...")

        if self.engine.scanner is None:
            self._handle_scan_error("扫描器未初始化, 请先选择驱动器或分区")
            return

        cancel = self._cancel_event
        signals = self._signals

        def worker():
            try:
                results = self.engine.scan(
                    mode,
                    lambda p, s: signals.progress.emit(p, s),
                    cancel,
                )
                signals.done.emit(results)
            except Exception as e:
                signals.error.emit(str(e))

        threading.Thread(target=worker, daemon=True).start()

    @Slot(int, str)
    def _handle_progress(self, pct: int, status: str):
        if self._progress_dialog:
            self._progress_dialog.update_progress(pct, status)

    @Slot(list)
    def _handle_scan_done(self, results: list):
        self.scan_results = results
        self.file_model.set_files(results)
        self.btn_scan.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.btn_recover.setEnabled(len(results) > 0)

        if self._progress_dialog:
            self._progress_dialog.finish(len(results))

        self.log_panel.log(f"扫描完成, 发现 {len(results)} 个可恢复文件")
        self.statusBar().showMessage(f"发现 {len(results)} 个可恢复文件")

    @Slot(str)
    def _handle_scan_error(self, error: str):
        self.btn_scan.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.log_panel.log(f"扫描失败: {error}")
        if self._progress_dialog:
            self._progress_dialog.close()
        QMessageBox.critical(self, "扫描失败", error)

    def _on_stop(self):
        self._cancel_event.set()
        self.log_panel.log("正在停止扫描...")

    def _on_recover(self):
        selected = self.file_model.get_checked_files()
        if not selected:
            QMessageBox.warning(self, "提示", "请先勾选要恢复的文件")
            return

        dialog = RecoveryDialog(self, len(selected))
        if dialog.exec() != RecoveryDialog.Accepted:
            return

        output_dir = dialog.output_directory
        self.btn_recover.setEnabled(False)
        self.btn_scan.setEnabled(False)
        self.statusBar().showMessage("正在恢复文件...")
        self.log_panel.log(f"开始恢复 {len(selected)} 个文件到 {output_dir}...")

        signals = self._signals
        engine = self.engine

        def worker():
            try:
                result = engine.recover_files(
                    selected, output_dir,
                    lambda p, s: signals.progress.emit(p, s),
                )
                signals.recover_done.emit(result)
            except SafetyError as e:
                signals.recover_error.emit(f"安全校验失败: {e}")
            except Exception as e:
                signals.recover_error.emit(str(e))

        threading.Thread(target=worker, daemon=True).start()

    @Slot(object)
    def _handle_recover_done(self, result):
        self.btn_recover.setEnabled(True)
        self.btn_scan.setEnabled(True)

        msg = (
            f"恢复完成!\n\n"
            f"成功: {result.recovered_files} 个文件\n"
            f"失败: {result.failed_files} 个文件"
        )
        if result.errors:
            msg += f"\n\n部分错误:\n" + "\n".join(result.errors[:5])

        self.log_panel.log(
            f"恢复完成: 成功 {result.recovered_files}, 失败 {result.failed_files}"
        )
        QMessageBox.information(self, "恢复结果", msg)
        self.statusBar().showMessage("恢复完成")

    @Slot(str)
    def _handle_recover_error(self, error: str):
        self.btn_recover.setEnabled(True)
        self.btn_scan.setEnabled(True)
        self.log_panel.log(f"恢复失败: {error}")
        QMessageBox.critical(self, "恢复失败", error)
        self.statusBar().showMessage("恢复失败")

    def _on_selection_changed(self):
        """选中行变化 — 用延迟计时器避免快速点击时卡顿。"""
        indexes = self.table_view.selectionModel().selectedIndexes()
        if not indexes:
            return
        self._pending_preview_row = indexes[0].row()
        self._preview_timer.start()

    def _do_preview(self):
        """延迟执行预览 (停止快速点击后才触发)。"""
        row = self._pending_preview_row
        file = self.file_model.get_file_row(row)
        if file:
            self.preview.preview_file(file, self.engine.reader, self.engine)

    def _on_filter_changed(self, name: str, ext: str):
        self.file_model.set_filter(name, ext)

    def closeEvent(self, event):
        self._cancel_event.set()
        self.engine.close()
        super().closeEvent(event)
