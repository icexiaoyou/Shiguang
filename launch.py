# Copyright (C) 2026 Yu Junzhan | SPDX-License-Identifier: AGPL-3.0-only
# Additional attribution term under AGPL-3.0 section 7(b): see NOTICE.
"""Python 与 Windows 发行版共用入口。"""
import os, sys, time, socket, threading, webbrowser, http.client
from pathlib import Path

def main():
    if getattr(sys, 'frozen', False):
        os.environ.setdefault("WORKBENCH_HOME", str(Path(sys.executable).resolve().parent.parent / "私有成果库"))
    port = int(os.getenv("WORKBENCH_PORT", "18404"))
    if not 18400 <= port <= 18499:
        raise ValueError("请选择 18400 至 18499 的端口")
    url = f"http://127.0.0.1:{port}/"
    def ready():
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        try:
            conn.request("GET", "/")
            r = conn.getresponse()
            return r.status == 200 and "拾光：师生证书管理系统".encode() in r.read(4096)
        except (OSError, http.client.HTTPException):
            return False
        finally:
            conn.close()
    def show():
        if not os.environ.get("SHIGUANG_NO_BROWSER"):
            webbrowser.open(url)
    with socket.socket() as sock:
        sock.settimeout(1)
        if sock.connect_ex(("127.0.0.1", port)) == 0:
            if not ready():
                raise RuntimeError(f"端口 {port} 被其他程序占用，请先关闭占用程序。")
            print("拾光已经运行", url)
            show()
            return
    import app
    print("拾光：师生证书管理系统 | Yu Junzhan")
    print("资料库", app.root)
    print("使用时请保留本窗口，关闭窗口即可停止服务。")
    def wait_for_app():
        for _ in range(150):
            if ready():
                show()
                return
            time.sleep(.2)
    threading.Thread(target=wait_for_app, daemon=True).start()
    app.run()

if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        if getattr(sys, "frozen", False) and sys.stdin.isatty():
            input("启动失败，按回车退出。")
        sys.exit(1)
