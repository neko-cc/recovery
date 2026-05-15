"""打包脚本 - 将 Python 项目打包为单个 exe。

用法:
    python build.py          # 正式打包
    python build.py --clean  # 清理后重新打包
    python build.py --debug  # 打包 debug 版 (显示控制台)

输出: dist/NTFSRecovery.exe
"""

import subprocess
import sys
import os
import shutil

# 项目根目录
ROOT = os.path.dirname(os.path.abspath(__file__))
DIST_DIR = os.path.join(ROOT, "dist")
BUILD_DIR = os.path.join(ROOT, "build")
SPEC_FILE = os.path.join(ROOT, "NTFSRecovery.spec")

# PyInstaller 参数
APP_NAME = "NTFSRecovery"
ICON = os.path.join(ROOT, "resources", "icon.ico")
ENTRY = os.path.join(ROOT, "main.py")

# 需要显式包含的隐藏导入
HIDDEN_IMPORTS = [
    "win32file",
    "win32con",
    "win32api",
    "winerror",
    "pywintypes",
    "psutil",
    "PIL",
    "PIL.Image",
    "PIL.ImageDraw",
]


def clean():
    """清理构建产物。"""
    for d in [BUILD_DIR, DIST_DIR]:
        if os.path.exists(d):
            shutil.rmtree(d)
            print(f"已清理: {d}")
    if os.path.exists(SPEC_FILE):
        os.remove(SPEC_FILE)
        print(f"已清理: {SPEC_FILE}")


def build(debug=False):
    """执行 PyInstaller 打包。"""
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--name", APP_NAME,
        "--onefile",
        "--noconfirm",
        "--clean",
    ]

    if not debug:
        cmd.append("--windowed")  # 不显示控制台

    if os.path.exists(ICON):
        cmd.extend(["--icon", ICON])
        print(f"图标: {ICON}")
    else:
        print("警告: 未找到图标文件, 跳过")

    for imp in HIDDEN_IMPORTS:
        cmd.extend(["--hidden-import", imp])

    # 只包含实际用到的 PySide6 模块
    pyside6_modules = [
        "PySide6.QtWidgets",
        "PySide6.QtCore",
        "PySide6.QtGui",
    ]
    for mod in pyside6_modules:
        cmd.extend(["--hidden-import", mod])

    cmd.append(ENTRY)

    print(f"\n{'=' * 60}")
    print(f"  打包: {APP_NAME}")
    print(f"  模式: {'Debug (含控制台)' if debug else 'Release (窗口模式)'}")
    print(f"{'=' * 60}\n")

    result = subprocess.run(cmd, cwd=ROOT)

    if result.returncode != 0:
        print(f"\n打包失败! 退出码: {result.returncode}")
        sys.exit(1)

    exe_path = os.path.join(DIST_DIR, f"{APP_NAME}.exe")
    if os.path.exists(exe_path):
        size_mb = os.path.getsize(exe_path) / (1024 * 1024)
        print(f"\n{'=' * 60}")
        print(f"  打包成功!")
        print(f"  输出: {exe_path}")
        print(f"  大小: {size_mb:.1f} MB")
        print(f"{'=' * 60}")
    else:
        print("\n警告: exe 未生成, 检查上方日志")
        sys.exit(1)


def main():
    args = set(sys.argv[1:])

    if "--help" in args or "-h" in args:
        print(__doc__)
        return

    if "--clean" in args:
        clean()

    debug = "--debug" in args
    build(debug=debug)


if __name__ == "__main__":
    main()
