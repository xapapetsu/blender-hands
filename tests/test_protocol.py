"""End-to-end test of the add-on server <-> MCP client protocol, no Blender needed.

    python tests/test_protocol.py        (needs: pip install mcp pillow numpy)

Loads the real addon/blender_hands/server.py and mcp_server/blender_hands_mcp.py; only
ops.dispatch is faked. Covers the token check, error replies, that a timed-out command is not
sent twice, the one retry on a stale connection, and malformed requests."""
import importlib.util
import os
import socket
import sys
import threading
import time
import types

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
calls = []


def fake_dispatch(cmd, params):
    calls.append(cmd)
    if cmd == "slow":
        time.sleep(params.get("s", 2))
    if cmd == "boom":
        raise ValueError("boom")
    return {"cmd": cmd, "params": params}


pkg = types.ModuleType("blender_hands"); pkg.__path__ = []
ops = types.ModuleType("blender_hands.ops"); ops.dispatch = fake_dispatch
sys.modules["blender_hands"] = pkg; sys.modules["blender_hands.ops"] = ops
spec = importlib.util.spec_from_file_location("blender_hands.server", os.path.join(REPO, "addon/blender_hands/server.py"))
server = importlib.util.module_from_spec(spec); sys.modules["blender_hands.server"] = server; spec.loader.exec_module(server)


def pump():
    while True:
        if server.process_jobs() == 0:
            time.sleep(0.01)


threading.Thread(target=pump, daemon=True).start()


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


port = free_port()
os.environ.update(BLENDER_HANDS_PORT=str(port), BLENDER_HANDS_TOKEN="s3cret", BLENDER_HANDS_TIMEOUT="1")
sys.path.insert(0, os.path.join(REPO, "mcp_server"))
import blender_hands_mcp as m  # noqa: E402

ok = True


def check(name, cond):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name)


# 0. not running
try:
    m._call("ping"); check("unreachable gives error", False)
except RuntimeError as e:
    check("unreachable gives clear error", "Can't reach Blender" in str(e))

server.start(port=port, token="s3cret")
time.sleep(0.3)

# 1. normal call with token
check("call with right token", m._call("ping", a=1) == {"cmd": "ping", "params": {"a": 1}})

# 2. errors propagate
try:
    m._call("boom"); check("error propagates", False)
except RuntimeError as e:
    check("error propagates", "boom" in str(e))

# 3. wrong token / no token refused, nothing runs
m.TOKEN = "wrong"; m._drop_socket(); n = len(calls)
try:
    m._call("ping"); check("wrong token refused", False)
except RuntimeError as e:
    check("wrong token refused", "unauthorised" in str(e) and len(calls) == n)
m.TOKEN = None; m._drop_socket()
try:
    m._call("ping"); check("missing token refused", False)
except RuntimeError as e:
    check("missing token refused", "unauthorised" in str(e) and len(calls) == n)
m.TOKEN = "s3cret"; m._drop_socket()

# 4. timeout: command must NOT be sent twice
n_slow = calls.count("slow")
try:
    m._call("slow", s=2.5); check("timeout raises", False)
except RuntimeError as e:
    check("timeout raises clear error", "no reply" in str(e) and "not sent again" in str(e))
time.sleep(3)
check("slow command ran exactly once", calls.count("slow") - n_slow == 1)
# the next call still works and gets ITS reply, not the late one
check("next call gets its own reply", m._call("after")["cmd"] == "after")

# 5. stale connection (peer already closed, e.g. Blender restarted) -> one transparent retry
d = socket.socket(); d.bind(("127.0.0.1", 0)); d.listen(1)
m._drop_socket(); m._sock = socket.create_connection(d.getsockname()); m._sock.settimeout(m.REPLY_TIMEOUT)
peer, _ = d.accept(); peer.close(); d.close(); time.sleep(0.1)
n = calls.count("again")
check("stale connection retried transparently", m._call("again")["cmd"] == "again")
check("retried command ran once", calls.count("again") - n == 1)

# 6. non-object JSON doesn't hang the server
c = socket.create_connection(("127.0.0.1", port), timeout=3)
c.sendall(b"[1,2]\n"); r = c.recv(4096)
check("non-object request rejected", b"JSON object" in r)
c.sendall(b"not json\n"); r = c.recv(4096)
check("bad json rejected", b"bad json" in r)
c.close()

# 7. no token configured -> open, as before
server.stop(); time.sleep(0.8)
port2 = free_port(); os.environ.pop("BLENDER_HANDS_TOKEN")
server.start(port=port2); time.sleep(0.3)
m.PORT, m.TOKEN = port2, None; m._drop_socket()
check("no token configured: open", m._call("ping")["cmd"] == "ping")

print("ALL PASS" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)
