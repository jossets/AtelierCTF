"""Client HTTP de l'agent de challenges (platform/agent). Seul chemin du serveur web vers Docker."""
from __future__ import annotations

from typing import Any, Protocol

import httpx


class AgentError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


class Agent(Protocol):
    def create(self, payload: dict) -> dict: ...
    def get(self, instance_id: str) -> dict | None: ...
    def extend(self, instance_id: str, ttl: int) -> dict: ...
    def delete(self, instance_id: str) -> None: ...
    def reconcile(self, instances: list[dict]) -> dict: ...


class HttpAgent:
    def __init__(self, base_url: str, token: str, timeout: float = 120.0) -> None:
        # httpx.Client est utilisable depuis plusieurs threads (routes synchrones de FastAPI).
        self._client = httpx.Client(base_url=base_url, timeout=httpx.Timeout(timeout, connect=5.0),
                                    headers={"Authorization": f"Bearer {token}"})

    def close(self) -> None:
        self._client.close()

    def _call(self, method: str, path: str, json: Any = None, ok404: bool = False) -> Any:
        try:
            r = self._client.request(method, path, json=json)
        except httpx.HTTPError as exc:
            raise AgentError(503, "l'hôte de challenges ne répond pas") from exc
        if r.status_code == 404 and ok404:
            return None
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail")
            except ValueError:
                detail = None
            raise AgentError(r.status_code, detail if isinstance(detail, str) else f"erreur de l'agent ({r.status_code})")
        return r.json() if r.content else None

    def create(self, payload: dict) -> dict:
        return self._call("POST", "/instances", payload)

    def get(self, instance_id: str) -> dict | None:
        return self._call("GET", f"/instances/{instance_id}", ok404=True)

    def extend(self, instance_id: str, ttl: int) -> dict:
        return self._call("POST", f"/instances/{instance_id}/extend", {"ttl": ttl})

    def delete(self, instance_id: str) -> None:
        self._call("DELETE", f"/instances/{instance_id}", ok404=True)

    def reconcile(self, instances: list[dict]) -> dict:
        return self._call("POST", "/reconcile", {"instances": instances})
