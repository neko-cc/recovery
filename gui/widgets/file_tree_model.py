"""文件列表模型 - 使用 QAbstractTableModel 替代树模型。

88000+ 个文件用树模型开销大且无层级结构，改用扁平表格模型更高效。
支持勾选、排序、筛选。
"""

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor

from core.models import RecoverableFile


class FileListModel(QAbstractTableModel):
    """文件列表表格模型 - 高效处理大量文件。"""

    COLUMNS = ["文件名", "大小", "类型", "恢复概率", "路径"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._all_files: list[RecoverableFile] = []
        self._files: list[RecoverableFile] = []
        self._checked: set[int] = set()
        self._name_filter = ""
        self._ext_filter = ""

    def set_files(self, files: list[RecoverableFile]):
        """设置文件列表。"""
        self.beginResetModel()
        self._all_files = list(files)
        self._files = self._all_files
        self._checked.clear()
        self.endResetModel()

    def clear(self):
        """清空模型。"""
        self.beginResetModel()
        self._all_files.clear()
        self._files.clear()
        self._checked.clear()
        self.endResetModel()

    def set_filter(self, name: str, ext: str):
        """设置筛选条件, 基于原始数据过滤。"""
        self._name_filter = name.lower()
        self._ext_filter = ext.lower()
        self.beginResetModel()
        self._checked.clear()
        filtered = self._all_files
        if self._name_filter:
            filtered = [f for f in filtered if self._name_filter in f.display_name.lower()]
        if self._ext_filter:
            filtered = [f for f in filtered if f.display_name.lower().endswith(self._ext_filter)]
        self._files = filtered
        self.endResetModel()

    def get_checked_files(self) -> list[RecoverableFile]:
        """获取所有勾选的文件。"""
        return [self._files[i] for i in sorted(self._checked) if i < len(self._files)]

    def get_file_at(self, index: QModelIndex) -> RecoverableFile | None:
        """获取索引位置的文件。"""
        row = index.row()
        if 0 <= row < len(self._files):
            return self._files[row]
        return None

    def get_file_row(self, row: int) -> RecoverableFile | None:
        """按行号获取文件。"""
        if 0 <= row < len(self._files):
            return self._files[row]
        return None

    # ---- QAbstractTableModel 接口 ----

    def rowCount(self, parent=QModelIndex()):
        return len(self._files) if not parent.isValid() else 0

    def columnCount(self, parent=QModelIndex()):
        return len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.COLUMNS[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = index.row()
        if row < 0 or row >= len(self._files):
            return None

        file = self._files[row]
        col = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return file.display_name
            elif col == 1:
                return _format_size(file.file_size)
            elif col == 2:
                if file.is_directory:
                    return "文件夹"
                ext = file.display_name.rsplit(".", 1)[-1].upper() if "." in file.display_name else ""
                return ext or "文件"
            elif col == 3:
                return f"{file.recovery_probability * 100:.0f}%"
            elif col == 4:
                return file.original_path
            return None

        if role == Qt.ItemDataRole.CheckStateRole and col == 0:
            return Qt.CheckState.Checked if row in self._checked else Qt.CheckState.Unchecked

        if role == Qt.ItemDataRole.ForegroundRole and col == 3:
            prob = file.recovery_probability
            if prob >= 0.8:
                return QColor(0x6a, 0x99, 0x55)
            elif prob >= 0.5:
                return QColor(0xff, 0xb8, 0x00)
            else:
                return QColor(0xf4, 0x47, 0x47)

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col == 1:
                return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            if col == 3:
                return Qt.AlignmentFlag.AlignCenter

        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if role == Qt.ItemDataRole.CheckStateRole and index.column() == 0:
            row = index.row()
            if 0 <= row < len(self._files):
                checked = value == Qt.CheckState.Checked or value == 2
                if checked:
                    self._checked.add(row)
                else:
                    self._checked.discard(row)
                self.dataChanged.emit(index, index)
                return True
        return False

    def flags(self, index):
        flags = super().flags(index)
        if index.column() == 0:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags


def _format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    elif size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    elif size < 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    else:
        return f"{size / (1024 * 1024 * 1024):.2f} GB"
