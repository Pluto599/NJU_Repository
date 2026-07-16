#!/usr/bin/env python3
"""
game-api-sync MCP Server (M1: refresh_cache / get_snapshot / api_compare).

Env (set on the MCP process, not in Skill prompts):
  API_SYNC_BASE   — ECS base URL (default http://120.27.249.20)
  API_SYNC_TOKEN  — Bearer token
  GAME_REPO_ROOT  — optional default game repo root for api_compare

Run (stdio, Cursor / Claude Desktop):
  python mcp-server/server.py
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

from mcp.server.fastmcp import FastMCP  # noqa: E402

from run_compare import run_compare  # noqa: E402

mcp = FastMCP("game-api-sync")


def _api(method: str, path: str, body: dict | None = None) -> dict[str, Any]:
    base = os.environ.get("API_SYNC_BASE", "http://120.27.249.20").rstrip("/")
    token = os.environ.get("API_SYNC_TOKEN", "")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {path} -> {e.code}: {detail}") from e


def _json_text(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.tool(
    name="refresh_cache",
    annotations={
        "title": "Refresh Feishu snapshot cache",
        "readOnlyHint": False,
        "openWorldHint": True,
    },
)
def refresh_cache(module: str | None = None, force: bool = False) -> str:
    """Refresh ECS Feishu document snapshot cache.

    Compares revision_id by default; set force=true to always full-fetch.
    Omit module to refresh all modules.

    Args:
        module: Module name e.g. 战斗. Null/omit = all modules.
        force: Skip revision check and force full pull.
    """
    body: dict[str, Any] = {}
    if module and module.strip():
        body["module"] = module.strip()
    if force:
        body["force"] = True
    try:
        result = _api("POST", "/jobs/refresh-cache", body or None)
    except RuntimeError as e:
        return _json_text({"ok": False, "error": str(e)})
    return _json_text(result)


@mcp.tool(
    name="get_snapshot",
    annotations={
        "title": "Get module API snapshot",
        "readOnlyHint": True,
        "openWorldHint": True,
    },
)
def get_snapshot(module: str) -> str:
    """Fetch structured Feishu API snapshot for a module from ECS cache.

    Args:
        module: Module name e.g. 战斗.
    """
    name = module.strip()
    if not name:
        return _json_text({"ok": False, "error": "module is required"})
    q = urllib.parse.quote(name)
    try:
        result = _api("GET", f"/api/snapshot?module={q}")
    except RuntimeError as e:
        return _json_text({"ok": False, "error": str(e)})
    return _json_text(result)


@mcp.tool(
    name="api_compare",
    annotations={
        "title": "Compare Feishu docs vs protocol code",
        "readOnlyHint": True,
        "openWorldHint": True,
    },
)
def api_compare(
    module: str,
    repo: str = "client",
    repo_root: str | None = None,
    paths: list[str] | None = None,
    git_since: str | None = None,
    force_refresh: bool = False,
    no_refresh: bool = False,
    scoped: bool = True,
    target: str | None = None,
    snapshot_path: str | None = None,
) -> str:
    """Compare Feishu wiki snapshot with protocol source files.

    Always includes config/message_aliases.yaml when present.
    Default file set is module glob from wiki-registry.yaml unless paths or git_since is set.
    Prefer this tool over hand-written HTTP for IDE compare (用法 2).

    Args:
        module: Module name e.g. 战斗.
        repo: client or server.
        repo_root: Game repo root. Defaults to GAME_REPO_ROOT env or cwd.
        paths: Explicit protocol file paths (overrides glob).
        git_since: Git ref; use changed files vs HEAD instead of glob.
        force_refresh: Force ECS refresh before compare.
        no_refresh: Skip refresh even if cache TTL expired.
        scoped: Only report types found in uploaded files (default true).
        target: Optional api_docs or type_constraints.
        snapshot_path: Local snapshot JSON for offline/fixture compare (skips ECS).
    """
    name = module.strip()
    if not name:
        return _json_text({"ok": False, "error": "module is required"})
    if repo not in ("client", "server"):
        return _json_text({"ok": False, "error": "repo must be client or server"})

    root_str = repo_root or os.environ.get("GAME_REPO_ROOT") or os.getcwd()
    root = Path(root_str).resolve()
    try:
        result = run_compare(
            module=name,
            repo=repo,
            repo_root=root,
            registry_path=root / "config" / "wiki-registry.yaml",
            paths=paths,
            git_since=git_since,
            snapshot_path=Path(snapshot_path) if snapshot_path else None,
            force_refresh=force_refresh,
            no_refresh=no_refresh,
            scoped=scoped,
            target=target,
            check_glob=True,
            use_ecs_compare=True,
        )
    except (ValueError, FileNotFoundError, RuntimeError) as e:
        return _json_text({"ok": False, "error": str(e)})
    return _json_text(result)


if __name__ == "__main__":
    mcp.run()
