"""NTFS 引导扇区 (BPB) 解析器。"""

import logging
import struct
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# NTFS OEM ID 签名
NTFS_SIGNATURE = b"NTFS    "


@dataclass
class NTFSBootSector:
    """NTFS BPB (BIOS Parameter Block) 解析结果。"""
    bytes_per_sector: int
    sectors_per_cluster: int
    cluster_size: int               # bytes_per_sector * sectors_per_cluster
    total_sectors: int
    mft_cluster: int                # $MFT 起始簇号 (LCN)
    mft_mirror_cluster: int         # $MFTMirr 起始簇号
    mft_record_size: int            # MFT 记录大小 (字节, 通常 1024)
    index_block_size: int           # 索引块大小 (字节, 通常 4096)
    volume_serial: int
    sectors_per_track: int
    num_heads: int
    hidden_sectors: int

    @classmethod
    def from_bytes(cls, data: bytes) -> "NTFSBootSector | None":
        """从 512 字节的引导扇区数据解析 NTFS BPB。

        Args:
            data: 至少 512 字节的引导扇区原始数据

        Returns:
            解析后的 NTFSBootSector, 如果数据无效返回 None
        """
        if len(data) < 512:
            return None

        # 验证 NTFS 签名 (偏移 0x03, 8 字节)
        oem_id = data[0x03:0x0B]
        if oem_id != NTFS_SIGNATURE:
            return None

        try:
            bps = struct.unpack_from("<H", data, 0x0B)[0]
            spc = data[0x0D]
            total_sectors = struct.unpack_from("<Q", data, 0x28)[0]
            mft_cluster = struct.unpack_from("<Q", data, 0x30)[0]
            mft_mirror = struct.unpack_from("<Q", data, 0x38)[0]

            # MFT 记录大小: 有符号 32 位
            # 标准编码: 负值 → 2^|value| 字节 (如 -10 → 1024)
            # 非标准编码: 某些 NTFS 卷高位补 0 而非符号扩展
            #   例如 F6 00 00 00 (正 246) 实际应该是 F6 FF FF FF (负 -10)
            #   检测方式: 低字节 bit7=1 且高位全为 0 → 按有符号字节解读
            mft_record_size_raw = struct.unpack_from("<i", data, 0x40)[0]
            mft_record_size_low_byte = struct.unpack_from("<b", data, 0x40)[0]

            if mft_record_size_raw > 0:
                # 先估算按簇计算的大小
                # cluster_size 还未计算, 但可以用 bps*spc 前置计算
                _pre_cluster_size = bps * spc
                _estimated = mft_record_size_raw * _pre_cluster_size
                if _estimated > 65536:
                    # 不合理 (MFT 记录通常 1024/2048/4096), 尝试低字节符号解读
                    if mft_record_size_low_byte < 0:
                        mft_record_size_clusters = None
                        mft_record_size = 1 << abs(mft_record_size_low_byte)
                    else:
                        mft_record_size_clusters = mft_record_size_raw
                        mft_record_size = _estimated
                else:
                    mft_record_size_clusters = mft_record_size_raw
                    mft_record_size = _estimated
            else:
                mft_record_size_clusters = None
                mft_record_size = 1 << abs(mft_record_size_raw)

            # 索引块大小: 同样的编码逻辑
            index_block_raw = struct.unpack_from("<i", data, 0x44)[0]
            index_block_low_byte = struct.unpack_from("<b", data, 0x44)[0]

            if index_block_raw > 0:
                _pre_cluster_size = bps * spc
                _estimated = index_block_raw * _pre_cluster_size
                if _estimated > 65536 and index_block_low_byte < 0:
                    index_block_clusters = None
                    index_block_size = 1 << abs(index_block_low_byte)
                else:
                    index_block_clusters = index_block_raw
                    index_block_size = _estimated
            else:
                index_block_clusters = None
                index_block_size = 1 << abs(index_block_raw)

            volume_serial = struct.unpack_from("<Q", data, 0x48)[0]
            spt = struct.unpack_from("<H", data, 0x18)[0]
            heads = struct.unpack_from("<H", data, 0x1A)[0]
            hidden = struct.unpack_from("<I", data, 0x1C)[0]

            # 验证字段合理性
            if bps not in (512, 1024, 2048, 4096):
                logger.debug("无效的 bytes_per_sector: %d", bps)
                return None
            if spc == 0 or (spc & (spc - 1)) != 0:
                logger.debug("无效的 sectors_per_cluster: %d", spc)
                return None
            if total_sectors == 0:
                return None

            cluster_size = bps * spc

            # 如果走的是 "簇数" 分支, 需要用真实 cluster_size 重算
            if mft_record_size_clusters is not None:
                mft_record_size = mft_record_size_clusters * cluster_size
            if index_block_clusters is not None:
                index_block_size = index_block_clusters * cluster_size

            logger.info(
                "NTFS BPB: sector=%d cluster=%d total=%d MFT_LCN=%d "
                "mft_record_size=%d index_block_size=%d serial=0x%016X",
                bps, cluster_size, total_sectors, mft_cluster,
                mft_record_size, index_block_size, volume_serial,
            )

            return cls(
                bytes_per_sector=bps,
                sectors_per_cluster=spc,
                cluster_size=cluster_size,
                total_sectors=total_sectors,
                mft_cluster=mft_cluster,
                mft_mirror_cluster=mft_mirror,
                mft_record_size=mft_record_size,
                index_block_size=index_block_size,
                volume_serial=volume_serial,
                sectors_per_track=spt,
                num_heads=heads,
                hidden_sectors=hidden,
            )

        except struct.error as e:
            logger.debug("解析 NTFS 引导扇区失败: %s", e)
            return None

    @classmethod
    def from_partition(cls, reader, partition) -> "NTFSBootSector | None":
        """从分区读取并解析引导扇区。

        Args:
            reader: ReadOnlyDiskReader 实例
            partition: PartitionInfo 实例

        Returns:
            解析后的 NTFSBootSector, 失败返回 None
        """
        from core.disk_access import ReadOnlyDiskReader

        offset = partition.start_lba * 512
        data = reader.read_bytes(offset, 512)
        return cls.from_bytes(data)

    def mft_offset(self) -> int:
        """$MFT 在磁盘上的字节偏移量。"""
        return self.mft_cluster * self.cluster_size

    def volume_size(self) -> int:
        """卷的总大小 (字节)。"""
        return self.total_sectors * self.bytes_per_sector
