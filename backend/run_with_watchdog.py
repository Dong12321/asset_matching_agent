"""
后端服务自动重启脚本
- 监控 uvicorn 进程，崩溃后自动重启
- 最大连续重启次数限制（默认5次），避免死循环
- 每次重启间隔递增（指数退避）
- 连续稳定运行30秒后重置重启计数
"""
import subprocess
import sys
import time
import signal
from pathlib import Path

MAX_RETRIES = 5
BASE_DELAY = 3  # 首次重启等待秒数
STABLE_SECONDS = 30  # 运行多少秒视为稳定，重置计数

retries = 0

def run_server():
    cmd = [
        sys.executable, "-m", "uvicorn",
        "app.main:app",
        "--host", "0.0.0.0",
        "--port", "8080",
        "--reload",
    ]
    return subprocess.Popen(cmd, cwd=Path(__file__).resolve().parent)

def main():
    global retries

    print(f"[watchdog] 后端服务自动重启脚本启动 (最大重试: {MAX_RETRIES})")

    while retries < MAX_RETRIES:
        print(f"[watchdog] 启动服务... (第 {retries + 1} 次)")
        proc = run_server()
        start_time = time.time()

        try:
            proc.wait()
        except KeyboardInterrupt:
            print("[watchdog] 用户中断，停止服务")
            proc.terminate()
            proc.wait(timeout=5)
            break

        exit_code = proc.returncode
        elapsed = time.time() - start_time

        if elapsed >= STABLE_SECONDS:
            # 稳定运行过，重置计数
            print(f"[watchdog] 服务已稳定运行 {elapsed:.0f}s 后退出，重置重启计数")
            retries = 0
        else:
            retries += 1

        if retries >= MAX_RETRIES:
            print(f"[watchdog] 连续重启 {MAX_RETRIES} 次，停止重试。请手动检查错误。")
            break

        delay = BASE_DELAY * (2 ** (retries - 1))  # 3, 6, 12, 24, 48...
        print(f"[watchdog] 服务退出 (code={exit_code})，{delay}s 后重启...")
        time.sleep(delay)

if __name__ == "__main__":
    main()
