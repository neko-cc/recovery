"""筛选栏控件。"""

from PySide6.QtWidgets import QWidget, QHBoxLayout, QLabel, QLineEdit, QComboBox
from PySide6.QtCore import Signal


class FilterBarWidget(QWidget):
    """文件筛选栏。"""

    filter_changed = Signal(str, str)  # (name_filter, ext_filter)

    def __init__(self):
        super().__init__()
        self._setup_ui()

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)

        layout.addWidget(QLabel("搜索:"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("输入文件名关键词...")
        self.name_edit.setMaximumWidth(300)
        self.name_edit.textChanged.connect(self._on_filter_changed)
        layout.addWidget(self.name_edit)

        layout.addWidget(QLabel("类型:"))
        self.ext_combo = QComboBox()
        self.ext_combo.addItem("全部", "")
        self.ext_combo.addItem("图片", ".jpg")
        self.ext_combo.addItem("图片 (.png)", ".png")
        self.ext_combo.addItem("文档 (.pdf)", ".pdf")
        self.ext_combo.addItem("文档 (.docx)", ".docx")
        self.ext_combo.addItem("压缩包 (.zip)", ".zip")
        self.ext_combo.addItem("视频 (.mp4)", ".mp4")
        self.ext_combo.currentIndexChanged.connect(self._on_filter_changed)
        layout.addWidget(self.ext_combo)

        self.count_label = QLabel("")
        layout.addWidget(self.count_label)

        layout.addStretch()

    def _on_filter_changed(self):
        """筛选条件变化。"""
        name = self.name_edit.text().strip()
        ext = self.ext_combo.currentData() or ""
        self.filter_changed.emit(name, ext)

    def update_count(self, visible: int, total: int):
        """更新显示计数。"""
        self.count_label.setText(f"显示 {visible} / {total} 个文件")
