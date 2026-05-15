"""驱动器/分区选择面板。"""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QGroupBox, QListWidget, QListWidgetItem,
    QLabel, QComboBox,
)
from PySide6.QtCore import Signal, Qt

from core.disk_access import enumerate_physical_drives, enumerate_logical_volumes
from core.models import PartitionInfo


class DriveSelectorWidget(QWidget):
    """驱动器和分区选择面板。"""

    drive_selected = Signal(str)              # 物理驱动器路径
    partition_selected = Signal(object)       # PartitionInfo

    def __init__(self):
        super().__init__()
        self._partitions: list[PartitionInfo] = []
        self._setup_ui()
        self._refresh_drives()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        # 物理驱动器选择
        drive_group = QGroupBox("物理驱动器")
        drive_layout = QVBoxLayout(drive_group)

        self.drive_combo = QComboBox()
        self.drive_combo.currentIndexChanged.connect(self._on_drive_changed)
        drive_layout.addWidget(self.drive_combo)

        layout.addWidget(drive_group)

        # 分区列表
        part_group = QGroupBox("分区列表")
        part_layout = QVBoxLayout(part_group)

        self.partition_list = QListWidget()
        self.partition_list.currentRowChanged.connect(self._on_partition_clicked)
        part_layout.addWidget(self.partition_list)

        layout.addWidget(part_group)

        # 分区详情
        self.detail_label = QLabel("选择分区查看详情")
        self.detail_label.setWordWrap(True)
        self.detail_label.setStyleSheet("padding: 8px; font-size: 12px;")
        layout.addWidget(self.detail_label)

        layout.addStretch()

    def _refresh_drives(self):
        """刷新驱动器列表。"""
        self.drive_combo.clear()

        from utils.admin_check import is_admin
        if not is_admin():
            self.drive_combo.addItem("(需要管理员权限 - 请以管理员身份运行)", None)
            self.drive_combo.setEnabled(False)
            return

        try:
            drives = enumerate_physical_drives()
            for drive_path in drives:
                self.drive_combo.addItem(drive_path, drive_path)
        except Exception as e:
            self.detail_label.setText(f"枚举物理驱动器失败: {e}")

        try:
            volumes = enumerate_logical_volumes()
            for vol in volumes:
                label = f"{vol['letter']} ({vol['fs_type']}) - {vol['total_size'] / (1024**3):.0f} GB"
                self.drive_combo.addItem(label, vol["path"])
        except Exception as e:
            self.detail_label.setText(f"枚举逻辑卷失败: {e}")

    def _on_drive_changed(self, index: int):
        """驱动器选择变化。"""
        if index < 0:
            return
        device_path = self.drive_combo.itemData(index)
        if device_path:
            self.drive_selected.emit(device_path)

    def _on_partition_clicked(self, row: int):
        """分区列表点击。"""
        if 0 <= row < len(self._partitions):
            part = self._partitions[row]
            self.detail_label.setText(
                f"类型: {part.partition_type}\n"
                f"起始 LBA: {part.start_lba}\n"
                f"大小: {part.size_bytes / (1024**3):.2f} GB\n"
                f"方案: {part.scheme.value}\n"
                f"{'[丢失分区]' if part.is_lost else ''}"
            )
            self.partition_selected.emit(part)

    def update_partitions(self, partitions: list[PartitionInfo]):
        """更新分区列表。"""
        self._partitions = partitions
        self.partition_list.clear()

        for i, part in enumerate(partitions):
            size_gb = part.size_bytes / (1024 ** 3)
            text = f"{part.partition_type} - {size_gb:.1f} GB (LBA {part.start_lba})"
            item = QListWidgetItem(text)
            if part.is_lost:
                item.setForeground(Qt.GlobalColor.red)
            self.partition_list.addItem(item)

    def add_lost_partitions(self, lost: list[PartitionInfo]):
        """添加丢失分区到列表。"""
        for part in lost:
            self._partitions.append(part)
            size_gb = part.size_bytes / (1024 ** 3)
            text = f"[丢失] {part.partition_type} - {size_gb:.1f} GB"
            item = QListWidgetItem(text)
            item.setForeground(Qt.GlobalColor.red)
            self.partition_list.addItem(item)
