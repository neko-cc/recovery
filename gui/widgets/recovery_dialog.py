"""恢复目标选择对话框。"""

import os
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QFileDialog, QDialogButtonBox,
    QGroupBox, QMessageBox,
)
from PySide6.QtCore import Qt


class RecoveryDialog(QDialog):
    """恢复目标选择对话框。

    包含安全提示: 输出目录必须在不同磁盘上。
    """

    def __init__(self, parent=None, file_count: int = 0):
        super().__init__(parent)
        self.setWindowTitle("恢复文件")
        self.setMinimumWidth(500)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        self.output_directory = ""

        layout = QVBoxLayout(self)

        # 安全提示
        safety = QLabel(
            "安全提示: 恢复目标必须位于与源磁盘不同的物理驱动器上。\n"
            "本工具仅读取源磁盘数据, 不会对源磁盘进行任何写入操作。"
        )
        safety.setStyleSheet("color: #d13438; padding: 8px; background: #fff4f4; border-radius: 4px;")
        safety.setWordWrap(True)
        layout.addWidget(safety)

        # 文件数量
        info = QLabel(f"已选择恢复 {file_count} 个文件")
        layout.addWidget(info)

        # 输出目录
        dir_group = QGroupBox("输出目录")
        dir_layout = QHBoxLayout(dir_group)

        self.dir_edit = QLineEdit()
        self.dir_edit.setPlaceholderText("选择恢复文件的保存位置...")
        dir_layout.addWidget(self.dir_edit)

        browse_btn = QPushButton("浏览...")
        browse_btn.clicked.connect(self._browse)
        dir_layout.addWidget(browse_btn)

        layout.addWidget(dir_group)

        # 按钮
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _browse(self):
        """浏览选择目录。"""
        dir_path = QFileDialog.getExistingDirectory(
            self, "选择恢复文件保存位置"
        )
        if dir_path:
            self.dir_edit.setText(dir_path)

    def _validate_and_accept(self):
        """校验并接受。"""
        path = self.dir_edit.text().strip()
        if not path:
            QMessageBox.warning(self, "提示", "请选择输出目录")
            return

        if not os.path.isdir(path):
            try:
                os.makedirs(path, exist_ok=True)
            except OSError as e:
                QMessageBox.critical(self, "错误", f"无法创建目录:\n{e}")
                return

        # 检查写入权限
        if not os.access(path, os.W_OK):
            QMessageBox.critical(self, "错误", "输出目录没有写入权限")
            return

        self.output_directory = path
        self.accept()
