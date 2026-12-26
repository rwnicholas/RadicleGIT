"""Persistent local workspace state for RadicleGIT (~/.config/radiclegit/state.json)."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional


DEFAULT_STATE: Dict[str, Any] = {
    "repositories": [],  # list of {"path": str, "name": str}
    "active_repo": None,
    "theme": "dark",
    "diff_mode": "unified",  # "unified" | "split"
    "external_editor": "",
    "external_terminal": "",
    "announce_default": True,
    "git_identity_mode": "system",  # "system" | "custom_all" | "custom_radicle"
    "git_user_name": "",
    "git_user_email": "",
}


class AppState:
    def __init__(self, config_path: Optional[Path] = None) -> None:
        xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        self.path = config_path or (Path(xdg) / "radiclegit" / "state.json")
        self._lock = threading.Lock()
        self._data: Dict[str, Any] = dict(DEFAULT_STATE)
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                merged = dict(DEFAULT_STATE)
                merged.update(raw)
                # Deduplicate & normalize paths
                seen = set()
                cleaned = []
                for item in merged.get("repositories", []):
                    p = item.get("path") if isinstance(item, dict) else str(item)
                    if not p:
                        continue
                    norm = os.path.abspath(os.path.expanduser(p))
                    if norm not in seen and os.path.isdir(norm):
                        seen.add(norm)
                        cleaned.append({
                            "path": norm,
                            "name": (item.get("name") if isinstance(item, dict) else None)
                            or os.path.basename(norm),
                        })
                merged["repositories"] = cleaned
                self._data = merged
        except Exception:
            self._data = dict(DEFAULT_STATE)

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def get(self) -> Dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._data))

    def update_preferences(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        allowed = {
            "theme",
            "diff_mode",
            "external_editor",
            "external_terminal",
            "announce_default",
            "active_repo",
            "git_identity_mode",
            "git_user_name",
            "git_user_email",
        }
        with self._lock:
            for k, v in updates.items():
                if k in allowed:
                    self._data[k] = v
            self._save()
            return json.loads(json.dumps(self._data))

    def add_repository(self, path: str, name: Optional[str] = None) -> Dict[str, Any]:
        norm = os.path.abspath(os.path.expanduser(path))
        entry = {"path": norm, "name": name or os.path.basename(norm)}
        with self._lock:
            repos: List[Dict[str, Any]] = self._data.get("repositories", [])
            repos = [r for r in repos if r.get("path") != norm]
            repos.insert(0, entry)
            self._data["repositories"] = repos
            self._data["active_repo"] = norm
            self._save()
        return entry

    def remove_repository(self, path: str) -> None:
        norm = os.path.abspath(os.path.expanduser(path))
        with self._lock:
            repos = [r for r in self._data.get("repositories", []) if r.get("path") != norm]
            self._data["repositories"] = repos
            if self._data.get("active_repo") == norm:
                self._data["active_repo"] = repos[0]["path"] if repos else None
            self._save()

    def set_active_repo(self, path: Optional[str]) -> None:
        norm = os.path.abspath(os.path.expanduser(path)) if path else None
        with self._lock:
            self._data["active_repo"] = norm
            self._save()
