"""文件雕刻器 - 基于文件签名 (magic bytes) 的原始数据恢复。

当文件系统元数据完全损坏时, 通过搜索文件头尾签名来定位和提取文件。
支持简单签名匹配和结构化签名解析 (MP4/MOV ftyp, RIFF 子类型, ISO 9660 等)。
"""

import logging
import struct
import threading
from typing import Callable

from core.disk_access import ReadOnlyDiskReader
from core.models import RecoverableFile, FileTimestamps, DataRun
from utils.file_signatures import FileSignature, get_signatures

logger = logging.getLogger(__name__)


class FileCarver:
    """基于签名的文件雕刻器。"""

    def __init__(self, reader: ReadOnlyDiskReader):
        self.reader = reader
        self.signatures = get_signatures()

    def carve(
        self,
        start_offset: int,
        end_offset: int,
        progress_callback: Callable[[int, str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[RecoverableFile]:
        """在指定范围内雕刻文件。"""
        results = []
        chunk_size = 1024 * 1024
        total_range = end_offset - start_offset
        offset = start_offset
        file_counter = 0

        while offset < end_offset:
            if cancel_event and cancel_event.is_set():
                break

            if progress_callback and total_range > 0:
                pct = int((offset - start_offset) / total_range * 100)
                progress_callback(pct, f"雕刻文件... {pct}%")

            read_size = min(chunk_size + 1024, end_offset - offset)
            data = self.reader.read_bytes(offset, read_size)

            for sig in self.signatures:
                pos = 0
                while pos <= len(data) - max(len(sig.header) if sig.header else 4, 4):
                    idx = self._find_signature(sig, data, pos)
                    if idx == -1:
                        break

                    file_start = offset + idx

                    file_data = self._extract_file(
                        sig, data[idx:], file_start, end_offset
                    )

                    if file_data and len(file_data) > 0:
                        file_counter += 1
                        results.append(RecoverableFile(
                            record_number=0,
                            filename=f"carved_{file_counter:06d}{sig.extension}",
                            original_path="",
                            file_size=len(file_data),
                            is_directory=False,
                            is_deleted=True,
                            recovery_probability=0.3,
                            timestamps=FileTimestamps(),
                            parent_ref=0,
                            carved=True,
                        ))

                    pos = idx + max(len(sig.header) if sig.header else 4, 4)

            offset += chunk_size

        if progress_callback:
            progress_callback(100, f"雕刻完成, 发现 {len(results)} 个文件")

        return results

    def _find_signature(self, sig: FileSignature, data: bytes, start_pos: int) -> int:
        """在数据中搜索签名。对 header=None 的签名使用结构化检测。"""
        if sig.header is not None:
            return data.find(sig.header, start_pos)

        # 结构化签名 — 根据扩展名做特殊检测
        return self._find_structured(sig, data, start_pos)

    def _find_structured(self, sig: FileSignature, data: bytes, start_pos: int) -> int:
        """检测需要结构化解析的文件签名。"""
        ext = sig.extension

        if ext in (".mp4", ".m4a"):
            return self._find_ftyp(data, start_pos, (b"isom", b"mp41", b"mp42", b"M4V ",
                                                      b"M4A ", b"avc1", b"MSNV", b"NDAS",
                                                      b"dash", b"qt  ", b"M4VP", b"f4v "))

        if ext == ".mov":
            return self._find_ftyp(data, start_pos, (b"qt  ", b"QTime",))

        if ext == ".3gp":
            return self._find_ftyp(data, start_pos, (b"3gp4", b"3gp5", b"3gp6", b"3g2a", b"3g2c"))

        if ext in (".avi", ".wav"):
            # RIFF 容器: 检查偏移 8 处的子类型
            pos = start_pos
            while True:
                idx = data.find(b"RIFF", pos)
                if idx == -1 or idx + 12 > len(data):
                    return -1
                subtype = data[idx + 8:idx + 12]
                if ext == ".avi" and subtype == b"AVI ":
                    return idx
                if ext == ".wav" and subtype == b"WAVE":
                    return idx
                pos = idx + 4

        if ext == ".webm":
            # WebM 也是 EBML/Matroska, 但 ftyp 通常有 "webm" 品牌名
            pos = start_pos
            while True:
                idx = data.find(b"\x1aE\xdf\xa3", pos)
                if idx == -1 or idx + 40 > len(data):
                    return -1
                # 检查后面是否包含 "webm" (DocType)
                chunk = data[idx:idx + 200]
                if b"webm" in chunk.lower():
                    return idx
                pos = idx + 4

        if ext == ".tar":
            # TAR: offset 257 处有 "ustar" 魔数
            pos = start_pos
            while pos + 262 <= len(data):
                # 搜索可能的 TAR 起始 (通常在 512 字节对齐处)
                probe = pos
                while probe + 262 <= len(data):
                    magic = data[probe + 257:probe + 262]
                    if magic == b"ustar":
                        return probe
                    probe += 512
                break
            return -1

        if ext == ".iso":
            # ISO 9660: 在卷的 offset 32768 处有签名
            pos = start_pos
            while pos + 32768 + 8 <= len(data):
                magic = data[pos + 32768:pos + 32768 + 8]
                if magic == b"\x01CD001\x01":
                    return pos
                break
            return -1

        return -1

    def _find_ftyp(self, data: bytes, start_pos: int, brands: tuple[bytes, ...]) -> int:
        """在数据中搜索 MP4 ftyp box。"""
        pos = start_pos
        while pos + 12 <= len(data):
            # ftyp box: [4字节大小][b"ftyp"][品牌名]
            idx = data.find(b"ftyp", pos)
            if idx == -1:
                return -1
            if idx < 4:
                pos = idx + 4
                continue
            brand = data[idx + 4:idx + 8]
            if brand in brands:
                return idx - 4  # box 起始在 ftyp 前 4 字节
            pos = idx + 4
        return -1

    def _extract_file(
        self,
        sig: FileSignature,
        initial_data: bytes,
        file_start: int,
        scan_end: int,
    ) -> bytes | None:
        """从签名位置提取完整文件数据。"""
        # 有尾部签名的格式 (JPEG, PNG, PDF 等)
        if sig.footer is not None:
            footer_idx = initial_data.find(sig.footer)
            if footer_idx != -1:
                return initial_data[:footer_idx + len(sig.footer)]

            search_size = min(sig.max_size, scan_end - file_start)
            search_data = self.reader.read_bytes(file_start, search_size)
            footer_idx = search_data.find(sig.footer)
            if footer_idx != -1:
                return search_data[:footer_idx + len(sig.footer)]

            return None

        # ZIP/PK 格式: 尝试找到中央目录结束标记
        if sig.header == b"PK\x03\x04":
            eocd = self._find_zip_eocd(file_start, scan_end)
            if eocd is not None:
                return self.reader.read_bytes(file_start, eocd - file_start)

        # RIFF 容器 (AVI/WAV): 从 RIFF 头读取大小
        if sig.header == b"RIFF" or (sig.header is None and sig.extension in (".avi", ".wav")):
            if len(initial_data) >= 8:
                riff_size = struct.unpack_from("<I", initial_data, 4)[0]
                if 0 < riff_size < sig.max_size:
                    total = riff_size + 8
                    if file_start + total <= scan_end:
                        return self.reader.read_bytes(file_start, min(total, sig.max_size))

        # EBML/Matroska (MKV/WebM): 尝试读取段大小
        if sig.header == b"\x1aE\xdf\xa3":
            return self._extract_ebml(file_start, scan_end, sig.max_size)

        # MP4/MOV ftyp: 尝试通过 box 链计算总大小
        if sig.header is None and sig.extension in (".mp4", ".mov", ".m4a", ".3gp", ".m4a"):
            return self._extract_mp4(file_start, scan_end, sig.max_size)

        # 默认: 限制到最大大小
        extract_size = min(sig.max_size, scan_end - file_start, 10 * 1024 * 1024)
        return self.reader.read_bytes(file_start, extract_size)

    def _extract_ebml(self, file_start: int, scan_end: int, max_size: int) -> bytes | None:
        """提取 EBML/Matroska 文件 (MKV/WebM)。"""
        try:
            header = self.reader.read_bytes(file_start, 32)
            # EBML Header element: ID=0x1A45DFA3, 后跟变长大小
            # 段元素通常紧跟在 header 之后
            # 简单策略: 找到下一个 EBML 签名作为文件边界
            search_size = min(max_size, scan_end - file_start)
            return self.reader.read_bytes(file_start, min(search_size, 100 * 1024 * 1024))
        except Exception:
            return None

    def _extract_mp4(self, file_start: int, scan_end: int, max_size: int) -> bytes | None:
        """通过遍历 MP4 box 链计算文件大小。"""
        try:
            offset = file_start
            total = 0
            for _ in range(1000):  # 安全上限
                if offset + 8 > scan_end:
                    break
                box_header = self.reader.read_bytes(offset, 8)
                if len(box_header) < 8:
                    break
                box_size = struct.unpack_from(">I", box_header, 0)[0]
                if box_size == 0:
                    # box 延伸到文件末尾
                    total = scan_end - file_start
                    break
                if box_size == 1:
                    # 64-bit 扩展大小
                    if offset + 16 > scan_end:
                        break
                    ext = self.reader.read_bytes(offset + 8, 8)
                    box_size = struct.unpack_from(">Q", ext, 0)[0]
                if box_size < 8:
                    break
                total += box_size
                offset += box_size
                if total >= max_size:
                    break

            if total > 0:
                return self.reader.read_bytes(file_start, min(total, max_size))
        except Exception:
            pass
        return None

    def _find_zip_eocd(self, zip_start: int, scan_end: int) -> int | None:
        """查找 ZIP 文件中央目录结束标记 (EOCD)。"""
        search_size = min(65 * 1024, scan_end - zip_start)
        search_start = max(zip_start, scan_end - search_size)
        data = self.reader.read_bytes(search_start, scan_end - search_start)

        eocd_sig = b"PK\x05\x06"
        idx = data.rfind(eocd_sig)
        if idx != -1:
            return search_start + idx + 22

        return None
