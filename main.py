"""数据恢复工具 - 入口。

启动前检测管理员权限, 未提权则通过 UAC 请求。
日志写入 %TEMP%/DataRecovery/recovery.log, 同时输出到控制台。
"""

import sys
import logging

from utils.admin_check import is_admin, run_as_admin
from utils.log_manager import (
    setup_logging, log_startup_info, log_session_summary,
)


def main():
    if not is_admin():
        print("需要管理员权限, 正在请求提权...")
        run_as_admin()
        return

    log_file = setup_logging()
    log_startup_info()
    logger = logging.getLogger(__name__)

    try:
        from gui.app import create_app
        from gui.main_window import MainWindow

        app = create_app()
        window = MainWindow()
        window.show()

        exit_code = app.exec()

    except ImportError as e:
        logger.error("依赖缺失: %s", e)
        print(f"错误: 缺少依赖库 - {e}")
        print("请运行: pip install -r requirements.txt")
        print(f"\n日志文件: {log_file}")
        log_session_summary()
        sys.exit(1)
    except Exception as e:
        logger.exception("启动失败: %s", e)
        print(f"启动失败: {e}")
        print(f"\n日志文件: {log_file}")
        print("请将日志文件发送给开发者以协助诊断。")
        log_session_summary()
        sys.exit(1)

    log_session_summary()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
