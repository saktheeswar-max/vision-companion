from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List

from fastapi import WebSocket


@dataclass
class ConnectedNode:
    device_id: str
    websocket: WebSocket
    capabilities: List[str] = field(default_factory=list)
    connected_at: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    meta: Dict[str, Any] = field(default_factory=dict)


class NodeBridge:
    """Manages persistent WebSocket connections to remote device nodes (laptop, phone)."""

    def __init__(self) -> None:
        self._nodes: Dict[str, ConnectedNode] = {}
        self._pending: Dict[str, asyncio.Future[Dict[str, Any]]] = {}

    async def register(
        self,
        device_id: str,
        websocket: WebSocket,
        capabilities: Optional[List[str]] = None,
        meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        self._nodes[device_id] = ConnectedNode(
            device_id=device_id,
            websocket=websocket,
            capabilities=list(capabilities or []),
            meta=dict(meta or {}),
        )

    def unregister(self, device_id: str) -> None:
        self._nodes.pop(device_id, None)
        # Fail any pending futures targeting this node cleanly
        stale = [
            req_id
            for req_id, fut in self._pending.items()
            if not fut.done() and getattr(fut, "_device_id", None) == device_id
        ]
        for req_id in stale:
            fut = self._pending.pop(req_id, None)
            if fut and not fut.done():
                fut.set_result({
                    "ok": False,
                    "offline": True,
                    "message": f"{device_id.capitalize()} disconnected before completing the command.",
                })

    def touch(self, device_id: str, meta: Optional[Dict[str, Any]] = None) -> None:
        node = self._nodes.get(device_id)
        if node:
            node.last_seen = time.time()
            if meta:
                node.meta.update(meta)

    def is_online(self, device_id: str) -> bool:
        return device_id in self._nodes

    def list_nodes(self) -> List[Dict[str, Any]]:
        now = time.time()
        return [
            {
                "device_id": n.device_id,
                "online": True,
                "capabilities": n.capabilities,
                "connected_seconds": round(now - n.connected_at, 1),
                "last_seen_seconds_ago": round(now - n.last_seen, 1),
                "meta": n.meta,
            }
            for n in self._nodes.values()
        ]

    def resolve_response(self, request_id: str, payload: Dict[str, Any]) -> None:
        fut = self._pending.pop(request_id, None)
        if fut and not fut.done():
            fut.set_result(payload)

    async def send_command(
        self,
        device_id: str,
        action: str,
        params: Optional[Dict[str, Any]] = None,
        timeout: float = 15.0,
    ) -> Dict[str, Any]:
        node = self._nodes.get(device_id)
        if node is None:
            return {
                "ok": False,
                "offline": True,
                "message": (
                    f"{device_id.capitalize()} is currently offline. "
                    "I can still search your synced Google Drive vault and long-term memory."
                ),
            }

        req_id = str(uuid.uuid4())
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Dict[str, Any]] = loop.create_future()
        setattr(fut, "_device_id", device_id)
        self._pending[req_id] = fut

        try:
            await node.websocket.send_json({
                "type": "command",
                "request_id": req_id,
                "action": action,
                "params": params or {},
            })
            result = await asyncio.wait_for(fut, timeout=timeout)
            return result
        except asyncio.TimeoutError:
            self._pending.pop(req_id, None)
            return {
                "ok": False,
                "timeout": True,
                "message": f"{device_id.capitalize()} did not respond within {timeout:.0f}s.",
            }
        except Exception as exc:
            self._pending.pop(req_id, None)
            return {"ok": False, "message": f"Failed to reach {device_id}: {exc}"}
