"""追踪 GUI 调用链路, 逐步检查每个环节。"""

import logging
import sys

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

from core.disk_access import (
    ReadOnlyDiskReader, enumerate_physical_drives, enumerate_logical_volumes,
    get_physical_disk_number_for_path,
)
from core.recovery_engine import RecoveryEngine
from core.models import ScanMode
from core.partition_scanner import PartitionScanner
from core.ntfs_boot_sector import NTFSBootSector

print("=" * 60)
print("  GUI 调用链路追踪")
print("=" * 60)

# Step 1: 枚举驱动器 (DriveSelectorWidget._refresh_drives)
print("\n[Step 1] enumerate_physical_drives()")
drives = enumerate_physical_drives()
print(f"  物理驱动器: {drives}")

print("\n[Step 1b] enumerate_logical_volumes()")
volumes = enumerate_logical_volumes()
for v in volumes:
    print(f"  {v['letter']} path={v['path']!r} fs={v['fs_type']} size={v['total_size']/(1024**3):.0f}GB")

# Step 2: 模拟 open_drive (选 PhysicalDrive)
print("\n[Step 2] engine.open_drive(PhysicalDrive0)")
engine = RecoveryEngine()
try:
    partitions = engine.open_drive(drives[0])
    print(f"  发现 {len(partitions)} 个分区:")
    for p in partitions:
        print(f"    LBA={p.start_lba} type={p.partition_type} size={p.size_bytes/(1024**3):.1f}GB scheme={p.scheme}")
except Exception as e:
    print(f"  FAIL: {e}")

# Step 3: 模拟 open_volume (直接打开 G:)
print("\n[Step 3] engine.open_volume(G:)")
engine2 = RecoveryEngine()
g_path = None
for v in volumes:
    if v['letter'] == 'G:':
        g_path = v['path']
        break

if not g_path:
    # 手动构造
    g_path = "\\\\.\\G:"
print(f"  G: path = {g_path!r}")

try:
    boot = engine2.open_volume(g_path)
    print(f"  引导扇区解析成功:")
    print(f"    mft_record_size = {boot.mft_record_size}")
    print(f"    cluster_size = {boot.cluster_size}")
except Exception as e:
    print(f"  FAIL: {e}")
    import traceback
    traceback.print_exc()

# Step 4: 检查 DriveSelector 构造的路径
print("\n[Step 4] 检查 DriveSelector 路径构造")
import psutil
for part in psutil.disk_partitions(all=True):
    constructed = f"\\\\.\\{part.device[:2]}"
    print(f"  {part.device} -> constructed path = {constructed!r}")
    # 验证能否打开
    try:
        r = ReadOnlyDiskReader(constructed)
        size = r.get_disk_size()
        r.close()
        print(f"    OK, size={size/(1024**3):.1f}GB")
    except Exception as e:
        print(f"    FAIL: {e}")

# Step 5: 测试扫描 (只扫前 100 条)
print("\n[Step 5] 扫描 G: 前100条 MFT 记录")
engine3 = RecoveryEngine()
try:
    boot = engine3.open_volume("\\\\.\\G:")
    print(f"  mft_record_size={boot.mft_record_size}")

    import threading
    cancel = threading.Event()
    count = [0]

    def progress(pct, msg):
        if count[0] == 0:
            print(f"  {msg}")
            count[0] = 1

    results = engine3.scan(ScanMode.NORMAL, progress, cancel)
    print(f"  结果: {len(results)} 个可恢复文件")
    if results:
        for f in results[:10]:
            print(f"    {f.display_name} ({f.file_size} bytes, {f.recovery_probability:.0%})")
except Exception as e:
    print(f"  FAIL: {e}")
    import traceback
    traceback.print_exc()
finally:
    engine3.close()

print("\n" + "=" * 60)
