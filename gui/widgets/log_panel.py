"""日志面板 - 实时显示警告/错误日志, 支持导出诊断信息到文件。"""

import os
import logging
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTextEdit, QPushButton,
    QMessageBox, QApplication,
)
from PySide6.QtCore import Qt


class LogPanel(QWidget):
    """日志面板 - 连接 Python logging 系统, 显示 WARNING 及以上日志。"""

    def __init__(self):
        super().__init__()
        self._setup_ui()
        self._register_logging_handler()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 4)

        self._text = QTextEdit()
        self._text.setReadOnly(True)
        self._text.setMaximumHeight(120)
        self._text.setStyleSheet(
            "font-family: Consolas, 'Courier New', monospace; font-size: 11px;"
        )
        layout.addWidget(self._text)

        btn_layout = QHBoxLayout()
        btn_layout.setContentsMargins(0, 0, 0, 0)

        self._export_btn = QPushButton("导出诊断日志")
        self._export_btn.setFixedHeight(22)
        self._export_btn.setStyleSheet(
            "font-size: 11px; padding: 2px 8px; min-width: 0;"
        )
        self._export_btn.clicked.connect(self._export_diagnostic)
        btn_layout.addWidget(self._export_btn)

        self._copy_btn = QPushButton("复制诊断信息")
        self._copy_btn.setFixedHeight(22)
        self._copy_btn.setStyleSheet(
            "font-size: 11px; padding: 2px 8px; min-width: 0;"
        )
        self._copy_btn.clicked.connect(self._copy_diagnostic)
        btn_layout.addWidget(self._copy_btn)

        btn_layout.addStretch()
        layout.addLayout(btn_layout)

    def _register_logging_handler(self):
        """注册 Python logging 的 GUI 回调。"""
        from utils.log_manager import register_gui_handler
        register_gui_handler(self._append_log)

    def log(self, message: str):
        """添加日志条目 (兼容旧接口)。"""
        self._append_log(message)

    def _append_log(self, message: str):
        """线程安全的日志追加。"""
        from datetime import datetime
        timestamp = datetime.now().strftime("%H:%M:%S")

        color = "#e0e0e0"
        if message.startswith("[错误]"):
            color = "#f44747"
        elif message.startswith("[警告]"):
            color = "#ffb800"

        self._text.append(f'<span style="color:{color}">[{timestamp}] {message}</span>')

        scrollbar = self._text.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def clear(self):
        """清空日志。"""
        self._text.clear()

    def _get_diagnostic(self) -> str:
        """获取诊断摘要。"""
        from utils.log_manager import get_diagnostic_summary
        return get_diagnostic_summary()

    def _export_diagnostic(self):
        """导出诊断信息到文件 (默认保存到桌面)。"""
        summary = self._get_diagnostic()

        # 默认保存到桌面
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        if not os.path.isdir(desktop):
            desktop = os.path.expanduser("~")
        default_path = os.path.join(desktop, "recovery_diagnostic.txt")

        try:
            with open(default_path, "w", encoding="utf-8") as f:
                f.write(summary)
            QMessageBox.information(
                self, "导出成功",
                f"诊断日志已保存到:\n{default_path}\n\n"
                f"请将此文件发送给开发者以协助分析问题。",
            )
        except Exception as e:
            # 桌面写入失败, 让用户选择位置
            from PySide6.QtWidgets import QFileDialog
            path, _ = QFileDialog.getSaveFileName(
                self, "保存诊断日志", "recovery_diagnostic.txt",
                "文本文件 (*.txt);;所有文件 (*)",
            )
            if not path:
                return
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(summary)
                QMessageBox.information(self, "导出成功", f"诊断日志已保存到:\n{path}")
            except Exception as e2:
                QMessageBox.critical(self, "导出失败", f"无法写入文件:\n{e2}")

    def _copy_diagnostic(self):
        """复制诊断信息到剪贴板。"""
        summary = self._get_diagnostic()
        clipboard = QApplication.clipboard()
        clipboard.setText(summary)
        self._copy_btn.setText("已复制!")
        self._copy_btn.setEnabled(False)
        from PySide6.QtCore import QTimer
        QTimer.singleShot(2000, lambda: (
            self._copy_btn.setText("复制诊断信息"),
            self._copy_btn.setEnabled(True),
        ))
