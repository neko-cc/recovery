"""核心数据模型定义。"""

from dataclasses import dataclass, field
from enum import Enum, IntEnum
from datetime import datetime


class ScanMode(Enum):
    NORMAL = "normal"           # 误删除文件恢复
    FORMATTED = "formatted"     # 格式化恢复
    RAW = "raw"                 # 原始雕刻（文件系统完全损坏）


class PartitionScheme(Enum):
    MBR = "mbr"
    GPT = "gpt"
    UNKNOWN = "unknown"


@dataclass
class DataRun:
    """NTFS 数据运行 - 描述文件数据在磁盘上的簇分配。"""
    lcn: int | None     # 逻辑簇号 (None = 稀疏/未分配)
    length: int         # 连续簇数
    is_sparse: bool


@dataclass
class DiskGeometry:
    cylinders: int
    tracks_per_cylinder: int
    sectors_per_track: int
    bytes_per_sector: int


@dataclass
class PartitionInfo:
    partition_type: str              # "NTFS", "FAT32", "exFAT", "raw" 等
    start_lba: int
    size_sectors: int
    size_bytes: int
    scheme: PartitionScheme
    partition_name: str = ""
    type_guid: str = ""
    is_lost: bool = False            # 是否为扫描发现的丢失分区
    fs_type: str = ""                # 自动检测的文件系统类型 (FileSystemType 常量)


@dataclass
class FileTimestamps:
    creation: datetime | None = None
    modification: datetime | None = None
    mft_change: datetime | None = None
    access: datetime | None = None


@dataclass
class RecoverableFile:
    record_number: int
    filename: str
    original_path: str
    file_size: int
    is_directory: bool
    is_deleted: bool
    recovery_probability: float      # 0.0 ~ 1.0
    timestamps: FileTimestamps
    parent_ref: int                  # 父目录的 MFT 记录号
    data_runs: list[DataRun] = field(default_factory=list)
    is_resident: bool = False
    resident_data: bytes | None = None
    carved: bool = False             # 是否为雕刻发现（无文件名）
    start_cluster: int = 0           # 起始簇号 (FAT/exFAT)
    cluster_chain: list[int] = field(default_factory=list)  # FAT 簇链
    no_fat_chain: bool = False       # exFAT NoFatChain 标志
    fs_type: str = ""                # 来源文件系统类型

    @property
    def display_name(self) -> str:
        if self.carved and self.filename.startswith("carved_"):
            return self.filename
        return self.filename or f"<未命名_#{self.record_number}>"


@dataclass
class RecoveryResult:
    total_files: int
    recovered_files: int
    failed_files: int
    errors: list[str] = field(default_factory=list)
