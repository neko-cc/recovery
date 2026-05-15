"""QApplication 初始化和全局样式 - 自适应系统深色/浅色模式。"""

import sys
import ctypes
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont, QPalette, QColor
from PySide6.QtCore import Qt


def _is_system_dark_mode() -> bool:
    """检测 Windows 是否启用了深色模式。"""
    try:
        # 读取注册表 AppsUseLightTheme (1=浅色, 0=深色)
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        )
        value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        winreg.CloseKey(key)
        return value == 0
    except (OSError, ImportError):
        return False


# ==================== 浅色主题 ====================
LIGHT_STYLE = """
QMainWindow {
    background-color: #f5f5f5;
}
QToolBar {
    background-color: #ffffff;
    border-bottom: 1px solid #e0e0e0;
    spacing: 8px;
    padding: 4px;
}
QPushButton {
    background-color: #0078d4;
    color: #ffffff;
    border: none;
    border-radius: 4px;
    padding: 8px 16px;
    font-size: 13px;
    min-width: 80px;
}
QPushButton:hover {
    background-color: #106ebe;
}
QPushButton:pressed {
    background-color: #005a9e;
}
QPushButton:disabled {
    background-color: #cccccc;
    color: #666666;
}
QTreeView {
    background-color: #ffffff;
    color: #1a1a1a;
    border: 1px solid #e0e0e0;
    alternate-background-color: #f9f9f9;
    font-size: 13px;
}
QTreeView::item {
    padding: 4px;
    border-bottom: 1px solid #f0f0f0;
}
QTreeView::item:selected {
    background-color: #cce4f7;
    color: #000000;
}
QLineEdit {
    border: 1px solid #e0e0e0;
    border-radius: 4px;
    padding: 6px 10px;
    font-size: 13px;
    background-color: #ffffff;
    color: #1a1a1a;
}
QComboBox {
    border: 1px solid #e0e0e0;
    border-radius: 4px;
    padding: 6px 10px;
    font-size: 13px;
    min-width: 100px;
    background-color: #ffffff;
    color: #1a1a1a;
}
QComboBox QAbstractItemView {
    background-color: #ffffff;
    color: #1a1a1a;
    selection-background-color: #cce4f7;
}
QProgressBar {
    border: 1px solid #e0e0e0;
    border-radius: 4px;
    text-align: center;
    height: 24px;
    font-size: 12px;
    color: #1a1a1a;
}
QProgressBar::chunk {
    background-color: #0078d4;
    border-radius: 3px;
}
QTextEdit {
    border: 1px solid #e0e0e0;
    border-radius: 4px;
    font-family: "Consolas", "Courier New", monospace;
    font-size: 12px;
    background-color: #ffffff;
    color: #1a1a1a;
}
QLabel#safetyLabel {
    color: #107c10;
    font-size: 12px;
    padding: 4px 8px;
}
QSplitter::handle {
    background-color: #e0e0e0;
}
QGroupBox {
    font-weight: bold;
    border: 1px solid #e0e0e0;
    border-radius: 4px;
    margin-top: 8px;
    padding-top: 16px;
    color: #1a1a1a;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
QListWidget {
    background-color: #ffffff;
    color: #1a1a1a;
    border: 1px solid #e0e0e0;
    font-size: 13px;
}
QListWidget::item:selected {
    background-color: #cce4f7;
    color: #000000;
}
QScrollBar:vertical {
    background: #f0f0f0;
    width: 10px;
}
QScrollBar::handle:vertical {
    background: #c0c0c0;
    border-radius: 5px;
    min-height: 20px;
}
"""

# ==================== 深色主题 ====================
DARK_STYLE = """
QMainWindow {
    background-color: #1e1e1e;
}
QToolBar {
    background-color: #2d2d2d;
    border-bottom: 1px solid #3d3d3d;
    spacing: 8px;
    padding: 4px;
}
QPushButton {
    background-color: #0078d4;
    color: #ffffff;
    border: none;
    border-radius: 4px;
    padding: 8px 16px;
    font-size: 13px;
    min-width: 80px;
}
QPushButton:hover {
    background-color: #1a8ae8;
}
QPushButton:pressed {
    background-color: #005a9e;
}
QPushButton:disabled {
    background-color: #4a4a4a;
    color: #7a7a7a;
}
QTreeView {
    background-color: #252526;
    color: #e0e0e0;
    border: 1px solid #3d3d3d;
    alternate-background-color: #2a2a2b;
    font-size: 13px;
}
QTreeView::item {
    padding: 4px;
    border-bottom: 1px solid #333333;
}
QTreeView::item:selected {
    background-color: #094771;
    color: #ffffff;
}
QTreeView::item:hover {
    background-color: #2a2d2e;
}
QLineEdit {
    border: 1px solid #3d3d3d;
    border-radius: 4px;
    padding: 6px 10px;
    font-size: 13px;
    background-color: #2d2d2d;
    color: #e0e0e0;
}
QLineEdit:focus {
    border-color: #0078d4;
}
QComboBox {
    border: 1px solid #3d3d3d;
    border-radius: 4px;
    padding: 6px 10px;
    font-size: 13px;
    min-width: 100px;
    background-color: #2d2d2d;
    color: #e0e0e0;
}
QComboBox QAbstractItemView {
    background-color: #2d2d2d;
    color: #e0e0e0;
    selection-background-color: #094771;
}
QComboBox::drop-down {
    border: none;
}
QProgressBar {
    border: 1px solid #3d3d3d;
    border-radius: 4px;
    text-align: center;
    height: 24px;
    font-size: 12px;
    background-color: #2d2d2d;
    color: #e0e0e0;
}
QProgressBar::chunk {
    background-color: #0078d4;
    border-radius: 3px;
}
QTextEdit {
    border: 1px solid #3d3d3d;
    border-radius: 4px;
    font-family: "Consolas", "Courier New", monospace;
    font-size: 12px;
    background-color: #1e1e1e;
    color: #d4d4d4;
}
QLabel {
    color: #e0e0e0;
}
QLabel#safetyLabel {
    color: #6a9955;
    font-size: 12px;
    padding: 4px 8px;
}
QSplitter::handle {
    background-color: #3d3d3d;
}
QGroupBox {
    font-weight: bold;
    border: 1px solid #3d3d3d;
    border-radius: 4px;
    margin-top: 8px;
    padding-top: 16px;
    color: #e0e0e0;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
QListWidget {
    background-color: #252526;
    color: #e0e0e0;
    border: 1px solid #3d3d3d;
    font-size: 13px;
}
QListWidget::item:selected {
    background-color: #094771;
    color: #ffffff;
}
QListWidget::item:hover {
    background-color: #2a2d2e;
}
QDialog {
    background-color: #1e1e1e;
    color: #e0e0e0;
}
QMessageBox {
    background-color: #2d2d2d;
    color: #e0e0e0;
}
QScrollArea {
    background-color: #1e1e1e;
    border: none;
}
QScrollBar:vertical {
    background: #1e1e1e;
    width: 10px;
}
QScrollBar::handle:vertical {
    background: #555555;
    border-radius: 5px;
    min-height: 20px;
}
QScrollBar::handle:vertical:hover {
    background: #666666;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
"""


def _apply_dark_palette(app: QApplication):
    """为 Fusion 风格应用深色调色板, 确保对话框等原生控件也适配。"""
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#1e1e1e"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#e0e0e0"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#252526"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#2a2a2b"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#2d2d2d"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#e0e0e0"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#e0e0e0"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#2d2d2d"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#e0e0e0"))
    palette.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.Link, QColor("#0078d4"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#094771"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#7a7a7a"))
    app.setPalette(palette)


def create_app() -> QApplication:
    """创建并配置 QApplication 实例, 自动适配系统深色模式。"""
    app = QApplication(sys.argv)
    app.setApplicationName("数据恢复工具")
    app.setApplicationVersion("1.0.0")
    app.setStyle("Fusion")

    dark = _is_system_dark_mode()
    if dark:
        app.setStyleSheet(DARK_STYLE)
        _apply_dark_palette(app)
    else:
        app.setStyleSheet(LIGHT_STYLE)

    font = QFont("Microsoft YaHei", 9)
    app.setFont(font)

    return app
