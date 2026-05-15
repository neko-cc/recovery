"""文件预览面板 - 支持图片、文本和 Hex 预览。"""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QStackedWidget, QLabel,
    QTextEdit, QScrollArea,
)
from PySide6.QtGui import QPixmap, QImage
from PySide6.QtCore import Qt

from core.models import RecoverableFile

# 图片扩展名
_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tiff", ".ico", ".webp"}
# 文本扩展名
_TEXT_EXTS = {".txt", ".log", ".csv", ".xml", ".html", ".htm", ".json", ".ini", ".cfg", ".py", ".js"}


class FilePreviewWidget(QWidget):
    """文件预览面板。"""

    def __init__(self):
        super().__init__()
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)

        self._stack = QStackedWidget()
        layout.addWidget(self._stack)

        # 占位标签
        self._placeholder = QLabel("选择文件以预览")
        self._placeholder.setAlignment(Qt.AlignCenter)
        self._placeholder.setStyleSheet("color: #999; font-size: 14px;")
        self._stack.addWidget(self._placeholder)

        # 图片预览
        self._image_label = QLabel()
        self._image_label.setAlignment(Qt.AlignCenter)
        self._image_label.setMinimumHeight(100)
        scroll = QScrollArea()
        scroll.setWidget(self._image_label)
        scroll.setWidgetResizable(True)
        self._stack.addWidget(scroll)

        # 文本预览
        self._text_edit = QTextEdit()
        self._text_edit.setReadOnly(True)
        self._text_edit.setMaximumHeight(200)
        self._stack.addWidget(self._text_edit)

        # Hex 预览
        self._hex_edit = QTextEdit()
        self._hex_edit.setReadOnly(True)
        self._hex_edit.setMaximumHeight(200)
        self._stack.addWidget(self._hex_edit)

    def preview_file(self, file: RecoverableFile, reader=None, engine=None):
        """预览文件。"""
        if file.is_directory:
            self._show_placeholder("文件夹")
            return

        # 优先通过 engine 的 scanner 读取 (支持所有文件系统)
        data = None
        if engine and engine.scanner and not file.carved:
            try:
                data = engine.scanner.read_file_data(file)
                if data:
                    data = data[:256 * 1024]
            except Exception:
                data = None

        if data is None:
            data = self._get_preview_data(file, reader)
        if data is None:
            self._show_placeholder("无法读取文件数据")
            return

        ext = file.display_name.rsplit(".", 1)[-1].lower() if "." in file.display_name else ""

        if f".{ext}" in _IMAGE_EXTS:
            self._preview_image(data)
        elif f".{ext}" in _TEXT_EXTS:
            self._preview_text(data)
        else:
            self._preview_hex(data)

    def _get_preview_data(self, file: RecoverableFile, reader) -> bytes | None:
        """获取预览数据 (最多 256KB)。"""
        max_preview = 256 * 1024

        if file.is_resident and file.resident_data:
            return file.resident_data[:max_preview]

        if not reader:
            return None

        # FAT/exFAT: 使用 start_cluster 和 cluster_chain
        if file.start_cluster >= 2 and file.cluster_chain:
            try:
                from core.fs.fat import FATBootSector
                from core.fs.exfat import ExFATBootSector
                from core.fs.detector import create_scanner, detect_fs_type
                # 通过 engine 的 scanner 读取更可靠, 这里做简单读取
                data = bytearray()
                for cluster in file.cluster_chain[:64]:  # 最多 64 个簇
                    if len(data) >= max_preview:
                        break
                    # 需要知道 cluster_size, 但这里没有 boot_sector
                    # 回退到使用 data_runs 或文件大小估算
                    break
                if data:
                    return bytes(data[:max_preview])
            except Exception:
                pass

        # NTFS 或无簇链: 使用 data_runs
        if file.data_runs:
            try:
                run = file.data_runs[0]
                if run.is_sparse or run.lcn is None:
                    return None
                cluster_size = 4096
                read_size = min(run.length * cluster_size, max_preview)
                return reader.read_bytes(run.lcn * cluster_size, read_size)
            except Exception:
                return None

        return None

    def _preview_image(self, data: bytes):
        """图片预览。"""
        image = QImage()
        image.loadFromData(data)
        if image.isNull():
            self._preview_hex(data)
            return

        pixmap = QPixmap.fromImage(image)
        scaled = pixmap.scaled(
            self._image_label.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._image_label.setPixmap(scaled)
        self._stack.setCurrentIndex(1)

    def _preview_text(self, data: bytes):
        """文本预览。"""
        try:
            text = data[:64 * 1024].decode("utf-8", errors="replace")
        except Exception:
            text = data[:64 * 1024].decode("latin-1", errors="replace")
        self._text_edit.setPlainText(text)
        self._stack.setCurrentIndex(2)

    def _preview_hex(self, data: bytes):
        """Hex 预览。"""
        lines = []
        for i in range(0, min(len(data), 4096), 16):
            chunk = data[i:i + 16]
            hex_part = " ".join(f"{b:02X}" for b in chunk)
            ascii_part = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
            lines.append(f"{i:08X}  {hex_part:<48s}  {ascii_part}")

        self._hex_edit.setPlainText("\n".join(lines))
        self._stack.setCurrentIndex(3)

    def _show_placeholder(self, text="选择文件以预览"):
        self._placeholder.setText(text)
        self._stack.setCurrentIndex(0)
