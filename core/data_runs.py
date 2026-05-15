"""NTFS 数据运行 (Data Run) 解码器。

数据运行列表描述了非驻留属性数据在磁盘上的物理位置。
每个运行由一个头字节编码:
  - 低 4 位: 长度字段占用的字节数
  - 高 4 位: 偏移字段占用的字节数 (0 = 稀疏运行)
偏移是有符号小端序, 相对于前一运行累加得到绝对 LCN。
"""

import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class DataRun:
    """单个数据运行。"""
    lcn: int | None     # 绝对逻辑簇号 (None = 稀疏)
    length: int         # 连续簇数
    is_sparse: bool


def decode_data_runs(run_list_bytes: bytes) -> list[DataRun]:
    """解码 NTFS 数据运行列表。

    Args:
        run_list_bytes: 从非驻留属性中提取的原始运行列表字节

    Returns:
        解码后的 DataRun 列表。
    """
    runs: list[DataRun] = []
    offset = 0
    current_lcn = 0

    while offset < len(run_list_bytes):
        header = run_list_bytes[offset]
        if header == 0x00:
            break  # 运行列表结束

        length_size = header & 0x0F
        offset_size = (header >> 4) & 0x0F

        if length_size == 0:
            break

        # 边界检查
        if offset + 1 + length_size + offset_size > len(run_list_bytes):
            logger.warning("数据运行越界: offset=%d, len_size=%d, off_size=%d",
                           offset, length_size, offset_size)
            break

        offset += 1

        # 读取运行长度 (无符号小端序)
        length_bytes = run_list_bytes[offset:offset + length_size]
        run_length = int.from_bytes(length_bytes, byteorder="little", signed=False)
        offset += length_size

        # 读取运行偏移 (有符号小端序, 相对于前一运行)
        if offset_size == 0:
            # 稀疏运行
            runs.append(DataRun(lcn=None, length=run_length, is_sparse=True))
        else:
            offset_bytes = run_list_bytes[offset:offset + offset_size]
            relative_offset = int.from_bytes(offset_bytes, byteorder="little", signed=True)
            current_lcn += relative_offset

            if current_lcn < 0:
                logger.warning("数据运行 LCN 为负: %d, 跳过", current_lcn)
                offset += offset_size
                continue

            runs.append(DataRun(lcn=current_lcn, length=run_length, is_sparse=False))
            offset += offset_size

    return runs


def runs_to_vcn_range(runs: list[DataRun]) -> list[tuple[int, int, DataRun]]:
    """将运行列表转换为 (起始 VCN, 结束 VCN, DataRun) 列表。

    Returns:
        列表, 每项为 (起始 VCN, 结束 VCN (含), DataRun)
    """
    result = []
    vcn = 0
    for run in runs:
        end_vcn = vcn + run.length - 1
        result.append((vcn, end_vcn, run))
        vcn = end_vcn + 1
    return result
