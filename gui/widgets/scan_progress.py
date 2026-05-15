"""扫描进度对话框。"""

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QProgressBar,
    QLabel, QPushButton, QFrame,
)
from PySide6.QtCore import Signal, Qt


class ScanProgressDialog(QDialog):
    """扫描进度对话框, 支持取消。"""

    cancelled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("正在扫描...")
        self.setMinimumWidth(400)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        self.setModal(False)

        layout = QVBoxLayout(self)

        self.status_label = QLabel("准备扫描...")
        layout.addWidget(self.status_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)

        self.stats_label = QLabel("")
        layout.addWidget(self.stats_label)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        self.cancel_btn = QPushButton("取消扫描")
        self.cancel_btn.clicked.connect(self._on_cancel)
        btn_layout.addWidget(self.cancel_btn)

        layout.addLayout(btn_layout)

    def update_progress(self, pct: int, status: str):
        """更新扫描进度。"""
        self.progress_bar.setValue(pct)
        self.status_label.setText(status)

    def finish(self, file_count: int):
        """扫描完成。"""
        self.progress_bar.setValue(100)
        self.status_label.setText(f"扫描完成 - 发现 {file_count} 个可恢复文件")
        self.cancel_btn.setText("关闭")
        self.cancel_btn.clicked.disconnect()

        from PySide6.QtCore import QTimer
        QTimer.singleShot(2000, self.close)

    def _on_cancel(self):
        """取消扫描。"""
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setText("正在停止...")
        self.status_label.setText("正在取消扫描...")
        self.cancelled.emit()
