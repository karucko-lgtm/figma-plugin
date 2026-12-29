"""Local dataset I/O for an existing Figma desktop session. No application entry point."""
from pathlib import Path
import select
import socket
import sys
import threading

ROOT = Path(__file__).resolve().parent

def serve_session(pid):
    import ctypes
    import win32api, win32con, win32event
    rights = win32con.SYNCHRONIZE | 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
    process = win32api.OpenProcess(rights, False, pid)
    try:
        path = ctypes.create_unicode_buffer(32768)
        length = ctypes.c_ulong(len(path))
        if not ctypes.windll.kernel32.QueryFullProcessImageNameW(
                ctypes.c_void_p(int(process)), 0, path, ctypes.byref(length)):
            raise ctypes.WinError()
        if Path(path.value).name.lower() != 'figma.exe':
            return
        def ended(ms):
            return win32event.WaitForSingleObject(process, ms) != win32event.WAIT_TIMEOUT

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                listener.bind(('127.0.0.1', 17653))
            except OSError as error:
                if error.winerror in (10013, 10048):
                    return  # This Figma session already has a listener.
                raise
            listener.listen(64)
            # Do not import the image libraries or open the dataset on Figma launch.
            while not select.select([listener], [], [], 1)[0]:
                if ended(0):
                    return
            if ended(0):
                return
            sys.path.insert(0, str(ROOT))
            import server
            server.prepare()
            runtime = server.uvicorn.Server(server.uvicorn.Config(
                server.app, host='127.0.0.1', port=17653, proxy_headers=False,
                access_log=False, log_config=None, timeout_keep_alive=2, timeout_graceful_shutdown=10))
            def monitor():
                while not runtime.should_exit:
                    if ended(500):
                        runtime.should_exit = True
            watcher = threading.Thread(target=monitor, daemon=True)
            watcher.start()
            try:
                runtime.run(sockets=[listener])
            finally:
                runtime.should_exit = True
                watcher.join()
    finally:
        process.Close()
