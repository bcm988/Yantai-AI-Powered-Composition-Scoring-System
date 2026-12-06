import argparse
import ctypes
import json
import logging
import os
import re
import secrets
import socket
import sys
import tempfile
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

import httpx
import uvicorn
from dotenv import load_dotenv
from filelock import FileLock, Timeout

from backend.app.runtime import APP_ROOT, ASSET_ROOT


TITLE = "砚台 · AI 作文评阅 V1.1 · 小二"
APP_USER_MODEL_ID = "Yantai.EssayStudio.V1.1"
LOG_NAME = "desktop.log"
LOG_FILE: Path | None = None

DATA_DIR_HELP = (
    "程序需要在该文件夹里保存作文、分数和日志。请任选一种方式处理：\n"
    "1. 把整个程序文件夹（Yantai.exe、Yantai.exe.config 与 _internal）复制到你有写权限的位置，例如桌面或「文档」，再双击启动；\n"
    "2. 如果必须放在受保护的目录，右键 Yantai.exe，选择「以管理员身份运行」；\n"
    "3. 在文件夹属性 → 安全 中，为当前 Windows 账户添加「修改」权限。\n\n"
    "自查方法：在该文件夹里新建一个文本文档；如果系统提示拒绝访问，就是文件夹权限问题。"
)


class DataDirectoryError(RuntimeError):
    """数据目录不可用，需要给用户可执行的处置建议。"""


def _is_writable(directory: Path) -> bool:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / f".write-probe-{secrets.token_hex(4)}"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def resolve_data_root(explicit: Path | None) -> Path:
    configured = explicit or (Path(os.environ["APP_DATA_DIR"]) if os.getenv("APP_DATA_DIR") else None)
    root = (APP_ROOT / configured).resolve() if configured is not None and not configured.is_absolute() else (configured or APP_ROOT / "data").resolve()
    if not _is_writable(root):
        raise DataDirectoryError(f"无法写入数据目录：{root}\n\n{DATA_DIR_HELP}")
    return root


def configure_logging(root: Path) -> Path:
    """日志只用于排错：首选数据目录，写不进去就退到用户目录和临时目录，绝不阻止程序启动。"""
    global LOG_FILE
    candidates = [root / LOG_NAME]
    if os.getenv("LOCALAPPDATA"):
        candidates.append(Path(os.environ["LOCALAPPDATA"]) / "Yantai" / LOG_NAME)
    candidates.append(Path(tempfile.gettempdir()) / "Yantai" / LOG_NAME)
    format_string = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    for candidate in candidates:
        try:
            candidate.parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(candidate, maxBytes=2_000_000, backupCount=2, encoding="utf-8")
        except OSError:
            continue
        logging.basicConfig(level=logging.INFO, handlers=[handler], format=format_string, force=True)
        LOG_FILE = candidate
        if candidate.parent != root:
            logging.warning("数据目录无法写入日志，已改写到 %s", candidate)
        return candidate
    logging.basicConfig(level=logging.INFO, format=format_string, force=True)
    LOG_FILE = None
    return root / LOG_NAME


def log_location(suffix: str = "") -> str:
    return f"\n详细日志：{LOG_FILE}" if LOG_FILE else suffix


def set_app_user_model_id() -> None:
    """让任务栏、固定到任务栏和开始菜单按本应用的图标与名称归组。"""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        logging.debug("无法设置 AppUserModelID", exc_info=True)


def describe_failure(error: Exception) -> str:
    if isinstance(error, DataDirectoryError):
        return str(error)
    if isinstance(error, PermissionError) or getattr(error, "errno", None) in (1, 13):
        return f"{error}\n\n{DATA_DIR_HELP}"
    text = str(error).lower()
    if any(word in text for word in ("webview", "edgechromium", "pythonnet", "clr_loader")):
        return f"{error}\n\n未能启动 WebView2 界面。请安装 Microsoft Edge WebView2 Runtime（x64）后重试；如果已安装，请确认程序包中的 _internal 文件夹完整。"
    return f"{error}\n\n请查看日志了解详细信息。"


def show_error(message: str) -> None:
    ctypes.windll.user32.MessageBoxW(None, message, TITLE, 0x10)


class DesktopBridge:
    def __init__(self, url: str, token: str):
        self._url = url
        self._token = token
        self._window = None

    def _check_origin(self):
        if self._window is None or self._window.get_current_url().rstrip("/") != self._url:
            raise PermissionError("只允许应用主窗口使用桌面功能")

    def get_session(self):
        self._check_origin()
        return {"token": self._token}

    def download(self, path: str, filename: str):
        self._check_origin()
        if not re.fullmatch(r"/exams/[a-f0-9]{32}/(export\.xlsx|archive\.zip)", path):
            return {"error": "不支持的下载地址"}
        suffix = ".xlsx" if path.endswith(".xlsx") else ".zip"
        clean_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", filename).strip(" .")[:100]
        if not clean_name.endswith(suffix):
            clean_name += suffix
        import webview
        chosen = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename=clean_name, file_types=(f"{'Excel 成绩表' if suffix == '.xlsx' else 'ZIP 归档'} (*{suffix})",))
        if not chosen:
            return {"cancelled": True}
        destination = Path(chosen if isinstance(chosen, str) else chosen[0])
        if destination.suffix.lower() != suffix:
            destination = destination.with_name(destination.name + suffix)
        temporary = None
        try:
            with httpx.stream("GET", self._url + "/api" + path, headers={"Authorization": f"Bearer {self._token}"}, timeout=120, trust_env=False) as response:
                if response.status_code != 200:
                    body = json.loads(response.read())
                    return {"error": body.get("detail", "导出失败，请稍后重试")}
                descriptor, temporary = tempfile.mkstemp(dir=destination.parent, suffix=".download")
                with os.fdopen(descriptor, "wb") as stream:
                    for chunk in response.iter_bytes():
                        stream.write(chunk)
                os.replace(temporary, destination)
            return {"saved": True}
        except (OSError, httpx.HTTPError, ValueError):
            return {"error": "保存失败，请检查目标文件是否被占用、目录权限及磁盘空间"}
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)


class LocalServer:
    def __init__(self, root: Path, token: str):
        from backend.app.main import create_app
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.socket.bind(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.socket.getsockname()[1]}"
        self.server = uvicorn.Server(uvicorn.Config(create_app(root, access_token=token), host="127.0.0.1", log_config=None, access_log=False, loop="asyncio", http="h11", ws="none", timeout_graceful_shutdown=5))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [self.socket]}, daemon=True, name="yantai-local-api")

    def start(self):
        self.thread.start()
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            if self.server.started:
                return
            if not self.thread.is_alive():
                raise RuntimeError(f"本地服务启动失败。请先关闭使用同一数据目录的网页服务。{log_location()}")
            time.sleep(0.1)
        raise RuntimeError(f"本地服务启动超时。{log_location()}")

    def stop(self):
        self.server.should_exit = True
        if self.thread.is_alive():
            self.thread.join(timeout=10)
        self.socket.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path)
    arguments = parser.parse_args()
    load_dotenv(APP_ROOT / ".env")
    set_app_user_model_id()
    desktop_lock = None
    server = None
    root: Path | None = None
    try:
        root = resolve_data_root(arguments.data_dir)
        configure_logging(root)
        logging.info("Data directory: %s", root)
        if sys.stdout is None:
            sys.stdout = open(os.devnull, "w")
        if sys.stderr is None:
            sys.stderr = open(os.devnull, "w")
        desktop_lock = FileLock(str(root / "desktop.lock"))
        try:
            desktop_lock.acquire(timeout=0)
        except Timeout:
            handle = ctypes.windll.user32.FindWindowW(None, TITLE)
            if handle:
                ctypes.windll.user32.ShowWindow(handle, 9)
                ctypes.windll.user32.SetForegroundWindow(handle)
            else:
                show_error("应用正在启动，请稍候。请勿重复启动同一个数据目录。")
            return
        try:
            with FileLock(str(root / "server.lock"), timeout=0):
                pass
        except Timeout:
            raise RuntimeError("该数据目录的网页服务仍在运行。请先在原服务窗口按 Ctrl+C 关闭，再双击本应用。已有作文和分数不会丢失。") from None
        if not (ASSET_ROOT / "frontend" / "dist" / "index.html").exists():
            raise RuntimeError("未找到应用界面，请先构建前端或重新下载完整桌面版。")
        token = secrets.token_urlsafe(40)
        server = LocalServer(root, token)
        server.start()
        import webview
        bridge = DesktopBridge(server.url, token)
        window = webview.create_window(TITLE, server.url, js_api=bridge, width=1440, height=960, min_size=(900, 650), background_color="#f6f7f9")
        bridge._window = window
        webview.settings["ALLOW_FILE_URLS"] = False
        webview.settings["ALLOW_DOWNLOADS"] = False
        def closing():
            if server.server.started:
                active = server.server.config.app.state.manager.busy()
                if active and not window.create_confirmation_dialog("退出砚台", "仍有作文正在评阅。退出将取消未完成任务，已生成的分数会保留并锁定。确定退出吗？"):
                    return False
            return True
        window.events.closing += closing
        options = {"gui": "edgechromium", "user_agent": "Mozilla/5.0 YantaiDesktop/1.1", "private_mode": True, "storage_path": str(root / "webview"), "localization": {"global.quitConfirmation": "确定退出砚台？", "global.ok": "确定", "global.cancel": "取消", "global.saveFile": "保存文件"}}
        webview.start(**options)
    except Exception as error:
        logging.exception("Desktop startup failed")
        fallback = (APP_ROOT / "data" if root is None else root) / LOG_NAME
        show_error(f"{describe_failure(error)}\n\n详细日志：{LOG_FILE or fallback}")
    finally:
        if server:
            server.stop()
        if desktop_lock and desktop_lock.is_locked:
            desktop_lock.release()


if __name__ == "__main__":
    main()
