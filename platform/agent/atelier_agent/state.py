"""Expirations des instances, persistées sur disque.

Les labels d'un conteneur Docker ne sont pas modifiables : l'expiration initiale est dans le label ``atelier.expires``,
les prolongations sont ici. Après un redémarrage de l'agent, le fichier est relu ; à défaut, on reprend le label.
La base du serveur web reste la référence (POST /reconcile).
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path


class ExpiryStore:
    def __init__(self, path: Path | None) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._data: dict[str, float] = {}
        if path is not None and path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                self._data = {str(k): float(v) for k, v in raw.items()}
            except (ValueError, OSError):
                self._data = {}  # fichier corrompu : on retombe sur les labels

    def get(self, instance_id: str) -> float | None:
        with self._lock:
            return self._data.get(instance_id)

    def set(self, instance_id: str, expires: float) -> None:
        with self._lock:
            self._data[instance_id] = expires
            self._save()

    def drop(self, instance_id: str) -> None:
        with self._lock:
            if self._data.pop(instance_id, None) is not None:
                self._save()

    def keep_only(self, ids: set[str]) -> None:
        with self._lock:
            before = len(self._data)
            self._data = {k: v for k, v in self._data.items() if k in ids}
            if len(self._data) != before:
                self._save()

    def _save(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data), encoding="utf-8")
        os.replace(tmp, self._path)  # écriture atomique
