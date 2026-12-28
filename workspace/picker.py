"""桌面文件夹选择器。一个宿主复用一个隐藏的 Tk 进程，不占用索引任务。"""

import json
from pathlib import Path
import subprocess
import sys
import threading


class FolderPicker:
    def __init__(self):
        self._lock = threading.Lock()
        self._busy = threading.Lock()
        self._child = None

    def prepare(self):
        # 仅启动进程。Tk 初始化与浏览器绘制表单并行，不在这里等待。
        with self._lock:
            if self._child is None or self._child.poll() is not None:
                self._child = subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-X",
                        "utf8",
                        str(Path(__file__).resolve()),
                    ],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    encoding="utf-8",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            return self._child

    def pick(self):
        if not self._busy.acquire(blocking=False):
            raise ValueError("已有目录窗口打开，请先完成选择。")
        try:
            child = self.prepare()
            child.stdin.write("pick\n")
            child.stdin.flush()
            line = child.stdout.readline()
            if not line:
                raise OSError("picker exited")
            result = json.loads(line)
            if result is None:
                raise OSError("picker unavailable")
            return result
        except (OSError, json.JSONDecodeError):
            self.close()
            raise ValueError(
                "无法打开目录窗口，请粘贴路径或检查 Python 的 Tk 组件。"
            ) from None
        finally:
            self._busy.release()

    def close(self):
        with self._lock:
            child, self._child = self._child, None
        if child is None:
            return
        if child.poll() is None:
            child.terminate()
        child.wait()
        child.stdin.close()
        child.stdout.close()


def serve():
    import tkinter as tk
    from tkinter.filedialog import askdirectory

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)

    def choose():
        try:
            result = askdirectory(parent=root, mustexist=True, title="选择资料目录")
        except tk.TclError:
            result = None
        print(json.dumps(result), flush=True)

    # 读管道不阻塞窗口消息循环。所有窗口操作均留在 Tk 主线程。
    def read_commands():
        for line in sys.stdin:
            if line.strip() == "pick":
                root.after(0, choose)
        root.after(0, root.destroy)

    root.after(0, lambda: threading.Thread(target=read_commands, daemon=True).start())
    root.mainloop()


if __name__ == "__main__":
    serve()
