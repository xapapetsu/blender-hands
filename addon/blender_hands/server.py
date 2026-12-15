"""TCP command server that runs inside Blender.

Socket I/O happens on a background thread; every command is executed on
Blender's main thread (bpy is not thread-safe). In the GUI a bpy.app.timers
callback drains the queue; in headless mode headless.py drains it in a loop.

Protocol: newline-delimited JSON.
  request:  {"id": 1, "cmd": "extrude", "params": {...}}
  response: {"id": 1, "ok": true, "result": {...}}  |  {"id": 1, "ok": false, "error": "..."}
"""
import json
import queue
import socket
import threading
import traceback

_jobs = queue.Queue()
_server_thread = None
_stop = threading.Event()
HOST = "127.0.0.1"
PORT = 9876


def _handle_client(conn):
    buf = b""
    with conn:
        while not _stop.is_set():
            try:
                chunk = conn.recv(65536)
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                if not line.strip():
                    continue
                try:
                    req = json.loads(line)
                except Exception as e:  # noqa: BLE001
                    conn.sendall((json.dumps({"ok": False, "error": f"bad json: {e}"}) + "\n").encode())
                    continue
                done = threading.Event()
                box = {}
                _jobs.put((req, done, box))
                done.wait()
                conn.sendall((json.dumps(box["resp"]) + "\n").encode())


def _serve(host, port):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(4)
    srv.settimeout(0.5)
    print(f"[blender-hands] listening on {host}:{port}")
    while not _stop.is_set():
        try:
            conn, _ = srv.accept()
        except socket.timeout:
            continue
        threading.Thread(target=_handle_client, args=(conn,), daemon=True).start()
    srv.close()


def start(host=HOST, port=PORT):
    global _server_thread
    if _server_thread and _server_thread.is_alive():
        return
    _stop.clear()
    _server_thread = threading.Thread(target=_serve, args=(host, port), daemon=True)
    _server_thread.start()


def stop():
    _stop.set()


def process_jobs(max_jobs=8):
    """Run queued commands. Must be called on Blender's main thread."""
    from . import ops  # late import so bpy is ready

    n = 0
    while n < max_jobs:
        try:
            req, done, box = _jobs.get_nowait()
        except queue.Empty:
            break
        n += 1
        try:
            result = ops.dispatch(req.get("cmd"), req.get("params") or {})
            box["resp"] = {"id": req.get("id"), "ok": True, "result": result}
        except Exception as e:  # noqa: BLE001
            box["resp"] = {
                "id": req.get("id"),
                "ok": False,
                "error": f"{type(e).__name__}: {e}",
                "trace": traceback.format_exc(limit=4),
            }
        done.set()
    return n


def timer_tick():
    process_jobs()
    return 0.05  # keep ticking every 50 ms
