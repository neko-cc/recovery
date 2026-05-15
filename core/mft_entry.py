"""MFT FILE 记录解析器。

MFT (Master File Table) 是 NTFS 的核心数据结构。
每个文件/目录对应一个 MFT 记录 (通常 1024 字节)。
记录以 "FILE" 签名开头, 包含一系列属性。

安全设计: 本模块仅解析数据, 不修改任何内容。
"""

import logging
import struct
from dataclasses import dataclass, field

from core.attributes import (
    parse_all_attributes, parse_standard_information, parse_file_name,
    Attribute, ResidentAttribute, NonResidentAttribute,
    StandardInformation, FileName,
    ATTR_TYPE_STANDARD_INFO, ATTR_TYPE_FILE_NAME, ATTR_TYPE_DATA,
)
from core.data_runs import DataRun
from core.models import FileTimestamps

logger = logging.getLogger(__name__)

# MFT 记录签名
MFT_RECORD_MAGIC = b"FILE"
MFT_RECORD_BAAD = b"BAAD"

# MFT 记录标志
MFT_FLAG_IN_USE = 0x0001
MFT_FLAG_IS_DIRECTORY = 0x0002


@dataclass
class MFTEntry:
    """解析后的 MFT FILE 记录。"""
    magic: str                      # "FILE" 或 "BAAD"
    sequence_number: int
    hard_link_count: int
    flags: int
    is_deleted: bool
    is_directory: bool
    used_size: int
    base_record_ref: int
    record_number: int
    attributes: list[Attribute] = field(default_factory=list)
    raw_data: bytes = b""          # fixup 修复后的数据

    # 缓存的解析结果
    _standard_info: StandardInformation | None = field(default=None, repr=False)
    _file_names: list[FileName] = field(default_factory=list, repr=False)
    _data_attrs: list[Attribute] = field(default_factory=list, repr=False)

    @classmethod
    def from_bytes(cls, data: bytes, bytes_per_sector: int = 512) -> "MFTEntry | None":
        """从原始字节解析 MFT 记录。

        包含 fixup 修复步骤: NTFS 在写入时将每扇区末尾 2 字节替换为
        Update Sequence Number, 原始值保存在 Update Sequence Array 中。
        读取时必须还原这些值才能得到正确数据。

        Args:
            data: 原始 MFT 记录字节
            bytes_per_sector: 扇区大小 (通常 512)

        Returns:
            解析后的 MFTEntry, 如果数据无效返回 None
        """
        if len(data) < 48:
            return None

        magic = data[0:4]
        if magic == MFT_RECORD_BAAD:
            return cls._create_bad_entry(data)
        if magic != MFT_RECORD_MAGIC:
            return None

        # 解析 FILE 记录头
        update_offset = struct.unpack_from("<H", data, 0x04)[0]
        update_size = struct.unpack_from("<H", data, 0x06)[0]   # S (含 USN 本身)
        sequence_number = struct.unpack_from("<H", data, 0x10)[0]
        hard_link_count = struct.unpack_from("<H", data, 0x12)[0]
        first_attr_offset = struct.unpack_from("<H", data, 0x14)[0]
        flags = struct.unpack_from("<H", data, 0x16)[0]
        used_size = struct.unpack_from("<I", data, 0x18)[0]
        allocated_size = struct.unpack_from("<I", data, 0x1C)[0]
        base_record_ref = struct.unpack_from("<Q", data, 0x20)[0] & 0x00FFFFFFFFFF
        record_number = struct.unpack_from("<I", data, 0x2C)[0]

        # 应用 fixup
        fixed_data = _apply_fixup(data, update_offset, update_size, bytes_per_sector)
        if fixed_data is None:
            logger.debug("fixup 修复失败, record=%d", record_number)
            # fixup 失败仍尝试使用原始数据
            fixed_data = data

        # 解析属性
        attributes = parse_all_attributes(fixed_data, first_attr_offset)

        entry = cls(
            magic="FILE",
            sequence_number=sequence_number,
            hard_link_count=hard_link_count,
            flags=flags,
            is_deleted=(flags & MFT_FLAG_IN_USE) == 0,
            is_directory=(flags & MFT_FLAG_IS_DIRECTORY) != 0,
            used_size=used_size,
            base_record_ref=base_record_ref,
            record_number=record_number,
            attributes=attributes,
            raw_data=fixed_data,
        )

        # 预解析常用属性
        entry._parse_common_attributes()

        return entry

    @classmethod
    def _create_bad_entry(cls, data: bytes) -> "MFTEntry":
        """创建损坏记录的标记。"""
        return cls(
            magic="BAAD",
            sequence_number=0,
            hard_link_count=0,
            flags=0,
            is_deleted=True,
            is_directory=False,
            used_size=0,
            base_record_ref=0,
            record_number=0,
            raw_data=data,
        )

    def _parse_common_attributes(self):
        """预解析常用属性 ($STANDARD_INFORMATION, $FILE_NAME, $DATA)。"""
        for attr in self.attributes:
            if attr.type_id == ATTR_TYPE_STANDARD_INFO and isinstance(attr, ResidentAttribute):
                self._standard_info = parse_standard_information(attr, self.raw_data)
            elif attr.type_id == ATTR_TYPE_FILE_NAME and isinstance(attr, ResidentAttribute):
                fn = parse_file_name(attr, self.raw_data)
                if fn is not None:
                    self._file_names.append(fn)
            elif attr.type_id == ATTR_TYPE_DATA:
                self._data_attrs.append(attr)

    def get_file_name(self) -> str | None:
        """获取最佳文件名 (优先 Win32 命名空间)。"""
        if not self._file_names:
            return None

        # 优先 Win32 (namespace 1 或 3)
        for fn in self._file_names:
            if fn.namespace in (1, 3) and fn.filename:
                return fn.filename

        # 退回第一个非空名称
        for fn in self._file_names:
            if fn.filename:
                return fn.filename

        return None

    def get_parent_ref(self) -> int:
        """获取父目录的 MFT 记录号。"""
        if self._file_names:
            return self._file_names[0].parent_record_number
        return 5  # 默认根目录

    def get_file_size(self) -> int:
        """获取文件大小。"""
        # 优先从 $FILE_NAME 获取
        for fn in self._file_names:
            if fn.real_size > 0:
                return fn.real_size

        # 从非驻留 $DATA 属性获取
        for attr in self._data_attrs:
            if isinstance(attr, NonResidentAttribute):
                return attr.real_size

        # 从驻留 $DATA 属性获取
        for attr in self._data_attrs:
            if isinstance(attr, ResidentAttribute):
                return attr.data_length

        return 0

    def get_timestamps(self) -> FileTimestamps:
        """获取时间戳。"""
        # 优先使用 $STANDARD_INFORMATION 的时间
        if self._standard_info:
            return FileTimestamps(
                creation=self._standard_info.creation_time,
                modification=self._standard_info.modification_time,
                mft_change=self._standard_info.mft_change_time,
                access=self._standard_info.access_time,
            )

        # 退回到 $FILE_NAME 的时间
        if self._file_names:
            fn = self._file_names[0]
            return FileTimestamps(
                creation=fn.creation_time,
                modification=fn.modification_time,
                mft_change=fn.mft_change_time,
                access=fn.access_time,
            )

        return FileTimestamps()

    def get_data_runs(self) -> list[DataRun]:
        """获取未命名 $DATA 属性的数据运行列表。"""
        # 优先选未命名属性 (name == ""), 退回第一个
        for attr in self._data_attrs:
            if attr.name == "" and isinstance(attr, NonResidentAttribute):
                return attr.data_runs
        for attr in self._data_attrs:
            if isinstance(attr, NonResidentAttribute):
                return attr.data_runs
        return []

    def get_resident_data(self) -> bytes | None:
        """获取未命名驻留 $DATA 属性的数据。"""
        for attr in self._data_attrs:
            if attr.name == "" and isinstance(attr, ResidentAttribute):
                return attr.get_data(self.raw_data)
        for attr in self._data_attrs:
            if isinstance(attr, ResidentAttribute):
                return attr.get_data(self.raw_data)
        return None

    def is_resident(self) -> bool:
        """判断未命名 $DATA 属性是否驻留。"""
        for attr in self._data_attrs:
            if attr.name == "":
                return isinstance(attr, ResidentAttribute)
        # 没有未命名属性, 看第一个
        if self._data_attrs:
            return isinstance(self._data_attrs[0], ResidentAttribute)
        return False

    def has_data(self) -> bool:
        """判断是否有数据属性。"""
        return len(self._data_attrs) > 0


def _apply_fixup(data: bytes, update_offset: int, update_size: int,
                 bytes_per_sector: int) -> bytes | None:
    """应用 NTFS Update Sequence (fixup) 修复。

    NTFS 在写入时将每扇区最后 2 字节替换为 USN, 原始值保存在
    Update Sequence Array 中。此函数还原原始值。

    Args:
        data: 原始 MFT 记录字节
        update_offset: Update Sequence 的偏移
        update_size: Update Sequence Array 大小 (字数, 含 USN)
        bytes_per_sector: 扇区大小

    Returns:
        修复后的数据, 失败返回 None
    """
    record_size = len(data)
    sectors_per_record = record_size // bytes_per_sector

    # update_size = 1 (USN) + sectors_per_record (每个扇区一个替换值)
    if update_size < 2 or update_size > sectors_per_record + 1:
        return None

    # 读取 USN (2 字节)
    usn_offset = update_offset
    if usn_offset + 2 > record_size:
        return None

    usn = data[usn_offset:usn_offset + 2]

    # 验证并修复每个扇区
    fixed = bytearray(data)
    for i in range(sectors_per_record):
        # 每个扇区末尾 2 字节应该等于 USN
        sector_end = (i + 1) * bytes_per_sector
        if sector_end > record_size:
            break

        check_offset = sector_end - 2
        check_bytes = fixed[check_offset:sector_end]

        if check_bytes != usn:
            # USN 不匹配, 数据可能已损坏
            logger.debug("fixup USN 不匹配: sector=%d, expected=%s, got=%s",
                         i, usn.hex(), check_bytes.hex())
            # 继续尝试修复而不是直接放弃

        # 用 Update Sequence Array 中的原始值替换
        array_entry_offset = usn_offset + 2 + i * 2
        if array_entry_offset + 2 > record_size:
            break

        original_bytes = data[array_entry_offset:array_entry_offset + 2]
        fixed[check_offset] = original_bytes[0]
        fixed[check_offset + 1] = original_bytes[1]

    return bytes(fixed)
