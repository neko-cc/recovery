"""NTFS 属性解析器。

解析 MFT 记录中的各类属性:
  - 0x10 $STANDARD_INFORMATION: 时间戳和权限
  - 0x30 $FILE_NAME: 文件名和父目录引用
  - 0x80 $DATA: 文件内容 (驻留或非驻留)
  - 0x90 $INDEX_ROOT: 目录索引根
  - 0xA0 $INDEX_ALLOCATION: 目录索引分配
  - 0xB0 $BITMAP: 位图
"""

import logging
import struct
from dataclasses import dataclass
from datetime import datetime

from utils.win64_time import filetime_to_datetime
from core.data_runs import decode_data_runs, DataRun

logger = logging.getLogger(__name__)


# 属性类型 ID
ATTR_TYPE_STANDARD_INFO = 0x10
ATTR_TYPE_ATTRIBUTE_LIST = 0x20
ATTR_TYPE_FILE_NAME = 0x30
ATTR_TYPE_OBJECT_ID = 0x40
ATTR_TYPE_SECURITY_DESCRIPTOR = 0x50
ATTR_TYPE_VOLUME_NAME = 0x60
ATTR_TYPE_VOLUME_INFO = 0x70
ATTR_TYPE_DATA = 0x80
ATTR_TYPE_INDEX_ROOT = 0x90
ATTR_TYPE_INDEX_ALLOCATION = 0xA0
ATTR_TYPE_BITMAP = 0xB0
ATTR_TYPE_REPARSE_POINT = 0xC0
ATTR_TYPE_EA_INFO = 0xD0
ATTR_TYPE_EA = 0xE0
ATTR_TYPE_END = 0xFFFFFFFF

# 属性标志
ATTR_FLAG_COMPRESSED = 0x0001
ATTR_FLAG_ENCRYPTED = 0x4000
ATTR_FLAG_SPARSE = 0x8000


@dataclass
class Attribute:
    """属性基类。"""
    type_id: int
    total_length: int
    is_nonresident: bool
    name: str
    flags: int
    attribute_id: int


@dataclass
class ResidentAttribute(Attribute):
    """驻留属性 - 数据直接存储在 MFT 记录中。"""
    data_length: int
    data_offset: int

    def get_data(self, raw_record: bytes) -> bytes:
        """从原始 MFT 记录中提取属性数据。"""
        end = self.data_offset + self.data_length
        if end > len(raw_record):
            return raw_record[self.data_offset:]
        return raw_record[self.data_offset:end]


@dataclass
class NonResidentAttribute(Attribute):
    """非驻留属性 - 数据存储在磁盘上的簇中。"""
    starting_vcn: int
    last_vcn: int
    data_runs_offset: int
    allocated_size: int
    real_size: int
    initialized_size: int
    data_runs: list[DataRun]

    def get_data_runs_raw(self, raw_record: bytes) -> bytes:
        """从原始 MFT 记录中提取数据运行字节。"""
        end = min(self.data_runs_offset + 256, len(raw_record))
        return raw_record[self.data_runs_offset:end]


@dataclass
class StandardInformation:
    """$STANDARD_INFORMATION (0x10) 属性内容。"""
    creation_time: datetime | None
    modification_time: datetime | None
    mft_change_time: datetime | None
    access_time: datetime | None
    file_attributes: int


@dataclass
class FileName:
    """$FILE_NAME (0x30) 属性内容。"""
    parent_record_number: int
    parent_sequence: int
    creation_time: datetime | None
    modification_time: datetime | None
    mft_change_time: datetime | None
    access_time: datetime | None
    allocated_size: int
    real_size: int
    file_flags: int
    filename: str
    namespace: int  # 0=POSIX, 1=Win32, 2=DOS, 3=Win32&DOS


def parse_attribute_header(data: bytes, offset: int) -> tuple[Attribute, int] | None:
    """解析属性头并返回属性对象和下一属性偏移。

    Args:
        data: MFT 记录原始字节 (fixup 已修复)
        offset: 属性起始偏移

    Returns:
        (Attribute, next_offset) 或 None
    """
    if offset + 24 > len(data):
        return None

    type_id = struct.unpack_from("<I", data, offset)[0]
    if type_id == ATTR_TYPE_END:
        return None

    total_length = struct.unpack_from("<I", data, offset + 4)[0]
    if total_length < 24 or total_length > 4096:
        return None

    is_nonresident = data[offset + 8] != 0
    name_length = data[offset + 9]
    name_offset = struct.unpack_from("<H", data, offset + 0x0A)[0]
    flags = struct.unpack_from("<H", data, offset + 0x0C)[0]
    attr_id = struct.unpack_from("<H", data, offset + 0x0E)[0]

    # 读取属性名
    attr_name = ""
    if name_length > 0 and name_offset > 0:
        try:
            name_end = name_offset + name_length * 2
            if name_end <= len(data):
                attr_name = data[name_offset:name_end].decode("utf-16-le", errors="replace")
        except (UnicodeDecodeError, ValueError):
            pass

    if is_nonresident:
        if offset + 0x40 > len(data):
            return None
        starting_vcn = struct.unpack_from("<Q", data, offset + 0x10)[0]
        last_vcn = struct.unpack_from("<Q", data, offset + 0x18)[0]
        runs_offset = struct.unpack_from("<H", data, offset + 0x20)[0]
        alloc_size = struct.unpack_from("<Q", data, offset + 0x28)[0]
        real_size = struct.unpack_from("<Q", data, offset + 0x30)[0]
        init_size = struct.unpack_from("<Q", data, offset + 0x38)[0]

        # 解码数据运行
        runs_bytes_start = offset + runs_offset
        runs_bytes_end = offset + total_length
        runs_bytes = data[runs_bytes_start:runs_bytes_end]
        data_runs = decode_data_runs(runs_bytes)

        attr = NonResidentAttribute(
            type_id=type_id,
            total_length=total_length,
            is_nonresident=True,
            name=attr_name,
            flags=flags,
            attribute_id=attr_id,
            starting_vcn=starting_vcn,
            last_vcn=last_vcn,
            data_runs_offset=runs_offset,
            allocated_size=alloc_size,
            real_size=real_size,
            initialized_size=init_size,
            data_runs=data_runs,
        )
    else:
        data_length = struct.unpack_from("<I", data, offset + 0x10)[0]
        data_offset = struct.unpack_from("<H", data, offset + 0x14)[0]
        # data_offset 是相对于属性头起始的偏移, 转换为相对于记录起始的绝对偏移
        data_offset += offset

        attr = ResidentAttribute(
            type_id=type_id,
            total_length=total_length,
            is_nonresident=False,
            name=attr_name,
            flags=flags,
            attribute_id=attr_id,
            data_length=data_length,
            data_offset=data_offset,
        )

    next_offset = offset + total_length
    return attr, next_offset


def parse_all_attributes(data: bytes, first_attr_offset: int) -> list[Attribute]:
    """解析 MFT 记录中的所有属性。

    Args:
        data: MFT 记录原始字节 (fixup 已修复)
        first_attr_offset: 第一个属性的偏移

    Returns:
        属性列表。
    """
    attributes = []
    offset = first_attr_offset

    for _ in range(256):
        result = parse_attribute_header(data, offset)
        if result is None:
            break
        attr, next_offset = result
        attributes.append(attr)
        # 仅在属性异常时记录 (避免每个 MFT 记录打 3-5 行 DEBUG, 扫描 10 万条时日志爆炸)
        if attr.total_length < 24 or attr.total_length > 4096:
            logger.warning(
                "属性异常: type=0x%02X len=%d at offset=%d",
                attr.type_id, attr.total_length, offset,
            )
        if next_offset <= offset:
            break
        offset = next_offset

    return attributes


def parse_standard_information(attr: ResidentAttribute, raw_record: bytes) -> StandardInformation | None:
    """解析 $STANDARD_INFORMATION 属性内容。"""
    data = attr.get_data(raw_record)
    if len(data) < 32:
        return None

    return StandardInformation(
        creation_time=filetime_to_datetime(struct.unpack_from("<Q", data, 0x00)[0]),
        modification_time=filetime_to_datetime(struct.unpack_from("<Q", data, 0x08)[0]),
        mft_change_time=filetime_to_datetime(struct.unpack_from("<Q", data, 0x10)[0]),
        access_time=filetime_to_datetime(struct.unpack_from("<Q", data, 0x18)[0]),
        file_attributes=struct.unpack_from("<I", data, 0x20)[0] if len(data) >= 0x24 else 0,
    )


def parse_file_name(attr: ResidentAttribute, raw_record: bytes) -> FileName | None:
    """解析 $FILE_NAME 属性内容。"""
    data = attr.get_data(raw_record)
    if len(data) < 0x42:
        return None

    parent_ref = struct.unpack_from("<Q", data, 0x00)[0]
    parent_record = parent_ref & 0x00FFFFFFFFFF
    parent_seq = (parent_ref >> 48) & 0xFFFF

    name_length = data[0x40]
    namespace = data[0x41]

    if name_length == 0 or 0x42 + name_length * 2 > len(data):
        return None

    try:
        filename = data[0x42:0x42 + name_length * 2].decode("utf-16-le", errors="replace")
    except (UnicodeDecodeError, ValueError):
        filename = ""

    return FileName(
        parent_record_number=parent_record,
        parent_sequence=parent_seq,
        creation_time=filetime_to_datetime(struct.unpack_from("<Q", data, 0x08)[0]),
        modification_time=filetime_to_datetime(struct.unpack_from("<Q", data, 0x10)[0]),
        mft_change_time=filetime_to_datetime(struct.unpack_from("<Q", data, 0x18)[0]),
        access_time=filetime_to_datetime(struct.unpack_from("<Q", data, 0x20)[0]),
        allocated_size=struct.unpack_from("<Q", data, 0x28)[0],
        real_size=struct.unpack_from("<Q", data, 0x30)[0],
        file_flags=struct.unpack_from("<I", data, 0x38)[0],
        filename=filename,
        namespace=namespace,
    )
