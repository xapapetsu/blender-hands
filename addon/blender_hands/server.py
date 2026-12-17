"""TCP command server that runs inside Blender.

Socket I/O happens on a background thread; every command is executed on
Blender's main thread (bpy is not thread-safe). In the GUI a bpy.app.timers
callback drains the queue; in headless mode headless.py drains it in a loop.

Protocol: newline-delimited JSON.
  request:  {"id": 1, "cmd": "extrude", "params": {...}, "token": "..."}
  response: {"id": 1, "ok": true, "result": {...}}  |  {"id": 1, "ok": false, "error": "..."}

Authentication: when the server is started with a token (the add-on preference, headless.py
--token, or the BLENDER_HANDS_TOKEN environment variable), every request must carry the same
token or it is refused before anything runs. Without a token any local process can send
commands, including run_python, so set one on shared machines.
"""
import hmac
import json
import os
import queue
import socket
import threading
import traceback

_jobs = queue.Queue()
_server_thread = None
_stop = threading.Event()
_token = None
HOST = "127.0.0.1"
PORT = 9876


def _send(conn, obj):
    try:
        conn.sendall((json.dumps(obj) + "\n").encode())
        return True
    except OSError:  # client went away (e.g. it timed out); nothing to report to
        return False


def _authorised(req):
    if not _token:
        return True
    got = req.get("token")
    return isinstance(got, str) and hmac.compare_digest(got.encode(), _token.encode())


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
                    if not _send(conn, {"ok": False, "error": f"bad json: {e}"}):
                        return
                    continue
                if not isinstance(req, dict):
                    if not _send(conn, {"ok": False, "error": "request must be a JSON object"}):
                        return
                    continue
                if not _authorised(req):
                    _send(conn, {"id": req.get("id"), "ok": False,
                                 "error": "unauthorised: missing or wrong token (set BLENDER_HANDS_TOKEN "
                                          "for the MCP server to the token Blender's server uses)"})
                    return
                done = threading.Event()
                box = {}
                _jobs.put((req, done, box))
                done.wait()
                if not _send(conn, box["resp"]):
                    return


def _serve(host, port):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(4)
    srv.settimeout(0.5)
    print(f"[blender-hands] listening on {host}:{port}"
          + (" (token required)" if _token else " (no token: any local process can send commands)"))
    while not _stop.is_set():
        try:
            conn, _ = srv.accept()
        except socket.timeout:
            continue
        threading.Thread(target=_handle_client, args=(conn,), daemon=True).start()
    srv.close()


def start(host=HOST, port=PORT, token=None):
    """Start listening. token: shared secret required on every request; None falls back to the
    BLENDER_HANDS_TOKEN environment variable, and an empty value means no authentication."""
    global _server_thread, _token
    _token = token if token is not None else (os.environ.get("BLENDER_HANDS_TOKEN") or None)
    _token = _token or None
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
