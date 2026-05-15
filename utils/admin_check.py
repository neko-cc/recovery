"""管理员权限检测与 UAC 提权。"""

import ctypes
import sys
import os


def is_admin() -> bool:
    """检测当前进程是否以管理员权限运行。"""
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except (AttributeError, OSError):
        return False


def run_as_admin():
    """通过 UAC 提权重新启动当前脚本。"""
    if is_admin():
        return
    script = os.path.abspath(sys.argv[0])
    params = " ".join([f'"{arg}"' for arg in sys.argv[1:]])
    try:
        ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, f'"{script}" {params}', None, 1
        )
    except (AttributeError, OSError) as e:
        print(f"无法请求管理员权限: {e}")
        sys.exit(1)
    sys.exit(0)
