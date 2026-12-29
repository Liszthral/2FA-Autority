"""LAN peer discovery over UDP and encrypted vault sync over TCP."""

from __future__ import annotations

import hashlib
import json
import select
import socket
import struct
import threading
import time
import uuid

from PySide6.QtCore import QThread, Signal

import crypto
import vault

UDP_PORT = 47891
BEACON_INTERVAL = 2.5
PEER_TTL = 30.0
DIRTY_INTERVAL = 4.0
TCP_TIMEOUT = 3.0
SYNC_AAD = b"2FA Authority LAN Sync v1"
APP_TAG = "2FAAuthority"


def user_digest(username: str) -> str:
    return hashlib.sha256(username.strip().casefold().encode("utf-8")).hexdigest()[:16]


def local_broadcasts() -> list[str]:
    addresses = {"255.255.255.255"}
    # Default outbound IP via UDP connect
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("8.8.8.8", 80))
        ip = probe.getsockname()[0]
        probe.close()
        if not ip.startswith("127."):
            parts = ip.split(".")
            if len(parts) == 4:
                addresses.add(f"{parts[0]}.{parts[1]}.{parts[2]}.255")
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                parts = ip.split(".")
                if len(parts) == 4:
                    addresses.add(f"{parts[0]}.{parts[1]}.{parts[2]}.255")
    except OSError:
        pass
    return sorted(addresses)


def _send_frame(sock: socket.socket, obj: dict) -> None:
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    sock.sendall(struct.pack(">I", len(data)) + data)


def _recv_frame(sock: socket.socket) -> dict | None:
    header = b""
    while len(header) < 4:
        chunk = sock.recv(4 - len(header))
        if not chunk:
            return None
        header += chunk
    size = struct.unpack(">I", header)[0]
    if size <= 0 or size > 16 * 1024 * 1024:
        return None
    body = b""
    while len(body) < size:
        chunk = sock.recv(size - len(body))
        if not chunk:
            return None
        body += chunk
    return json.loads(body.decode("utf-8"))


def _snapshot(password: str, digest: str, device_id: str) -> dict:
    doc = vault.load_doc()
    plain = json.dumps(
        {"accounts": doc["accounts"], "tombstones": doc["tombstones"]},
        ensure_ascii=False,
    ).encode("utf-8")
    return {
        "type": "sync",
        "app": APP_TAG,
        "u": digest,
        "d": device_id,
        "payload": crypto.seal(
            plain, password, aad=SYNC_AAD, iterations=crypto.SYNC_ITERATIONS
        ),
    }


def _apply_payload(msg: dict, password: str, digest: str) -> list[dict]:
    if msg.get("app") != APP_TAG or msg.get("u") != digest:
        raise ValueError("同步节点身份不匹配")
    plain = crypto.unseal(msg.get("payload"), password, aad=SYNC_AAD)
    data = json.loads(plain.decode("utf-8"))
    return vault.merge(data.get("accounts") or [], data.get("tombstones") or [])


class SyncWorker(QThread):
    """Background thread for UDP discovery and TCP sync."""

    status_changed = Signal(str)
    synced = Signal(int)
    peers_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._stop = threading.Event()
        self._dirty = True
        self._device_id = uuid.uuid4().hex
        self._peers: dict[str, dict] = {}
        self._password = ""
        self._digest = ""
        self._enabled = False

    def configure(self) -> bool:
        cfg = vault.sync_settings()
        self._enabled = bool(
            cfg.get("enabled")
            and (cfg.get("username") or "").strip()
            and cfg.get("password")
        )
        if self._enabled:
            self._password = cfg["password"]
            self._digest = user_digest(cfg["username"])
            self._device_id = cfg.get("device_id") or uuid.uuid4().hex
            if not cfg.get("device_id"):
                vault.save_sync_settings(device_id=self._device_id)
        return self._enabled

    def mark_dirty(self) -> None:
        self._dirty = True

    def stop(self) -> None:
        self._stop.set()
        if self.isRunning():
            self.wait(2000)

    # -- worker loop --
    def run(self) -> None:
        if not self.configure():
            self.status_changed.emit("同步未启用")
            return
        udp = None
        tcp = None
        try:
            udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            udp.bind(("0.0.0.0", UDP_PORT))
            tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            tcp.bind(("0.0.0.0", 0))
            tcp.listen(4)
            tcp.settimeout(TCP_TIMEOUT)
            port = tcp.getsockname()[1]
        except OSError as exc:
            self.status_changed.emit(f"监听失败：{exc}")
            if udp:
                udp.close()
            if tcp:
                tcp.close()
            return

        self.status_changed.emit("局域网同步已开启")
        last_beacon = 0.0
        last_dirty_sync = 0.0
        broadcast_addrs = local_broadcasts()
        while not self._stop.is_set():
            now = time.monotonic()
            if now - last_beacon >= BEACON_INTERVAL:
                last_beacon = now
                beacon = json.dumps({
                    "app": APP_TAG, "v": 1, "u": self._digest,
                    "d": self._device_id, "p": port,
                }).encode("utf-8")
                for addr in broadcast_addrs:
                    try:
                        udp.sendto(beacon, (addr, UDP_PORT))
                    except OSError:
                        pass
                self._expire_peers()
                self.peers_changed.emit(len(self._peers))

            try:
                readable, _, _ = select.select([udp, tcp], [], [], 0.35)
            except (OSError, ValueError):
                break
            for sock in readable:
                if sock is udp:
                    try:
                        data, addr = udp.recvfrom(4096)
                        self._on_beacon(data, addr)
                    except OSError:
                        pass
                elif sock is tcp:
                    try:
                        conn, _ = tcp.accept()
                        self._serve(conn)
                    except OSError:
                        pass

            now = time.monotonic()
            if self._dirty and now - last_dirty_sync >= DIRTY_INTERVAL:
                last_dirty_sync = now
                if self._sync_with_peers():
                    self._dirty = False

        udp.close()
        tcp.close()
        self.status_changed.emit("同步已停止")

    def _expire_peers(self) -> None:
        now = time.monotonic()
        self._peers = {k: v for k, v in self._peers.items() if now - v["seen"] < PEER_TTL}

    def _on_beacon(self, data: bytes, addr: tuple[str, int]) -> None:
        try:
            msg = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return
        if msg.get("app") != APP_TAG or msg.get("u") != self._digest:
            return
        device = str(msg.get("d") or "")
        port = int(msg.get("p") or 0)
        if not device or device == self._device_id or not (1 <= port <= 65535):
            return
        is_new = device not in self._peers
        self._peers[device] = {"ip": addr[0], "port": port, "seen": time.monotonic()}
        if is_new:
            self._dirty = True

    def _serve(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(TCP_TIMEOUT)
            msg = _recv_frame(conn)
            if not msg or msg.get("d") == self._device_id:
                return
            accounts = _apply_payload(msg, self._password, self._digest)
            self._dirty = False
            self.synced.emit(len(accounts))
            self.status_changed.emit("已与设备同步")
            reply = _snapshot(self._password, self._digest, self._device_id)
            reply["type"] = "sync_result"
            reply["ok"] = True
            _send_frame(conn, reply)
        except ValueError as exc:
            try:
                _send_frame(conn, {"type": "sync_result", "ok": False, "error": "口令不一致或数据无效"})
            except OSError:
                pass
            self.status_changed.emit(f"同步失败：{exc}")
        except (OSError, KeyError, UnicodeDecodeError):
            pass  # Peer closed or timed out; ignore transient errors
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _sync_with_peers(self) -> bool:
        ok_any = False
        for device, peer in list(self._peers.items()):
            sock = None
            try:
                sock = socket.create_connection((peer["ip"], peer["port"]), timeout=TCP_TIMEOUT)
                sock.settimeout(TCP_TIMEOUT)
                _send_frame(sock, _snapshot(self._password, self._digest, self._device_id))
                reply = _recv_frame(sock)
                if reply and reply.get("ok"):
                    accounts = _apply_payload(reply, self._password, self._digest)
                    self.synced.emit(len(accounts))
                    self.status_changed.emit("已与设备同步")
                    ok_any = True
                else:
                    self.status_changed.emit("同步失败：口令不一致或对方拒绝")
            except ValueError as exc:
                self.status_changed.emit(f"同步失败：{exc}")
            except (OSError, KeyError, UnicodeDecodeError):
                pass  # Peer offline; wait for the next broadcast
            finally:
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
        return ok_any
