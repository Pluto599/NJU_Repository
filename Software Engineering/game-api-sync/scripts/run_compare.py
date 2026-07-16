#!/usr/bin/env python3
"""
Unified compare CLI for IDE / MCP / local fixtures.

Usage (from game repo root):
  python <central>/scripts/run_compare.py \\
    --module 战斗 --repo client \\
    [--paths Assets/Scripts/Battle/Foo.cs ...] \\
    [--git-since origin/main] \\
    [--snapshot tests/fixtures/battle_snapshot.json] \\
    [--force-refresh] [--no-refresh] [--check-glob]

Default file set = module glob (+ always embeds config/message_aliases.yaml).
Without --snapshot, refresh (TTL) then POST /jobs/api-compare (or GET snapshot + local compare).
With --snapshot, compare locally (no ECS).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from compare_targets import scope_type_names_from_code  # noqa: E402
from diff_api import compare_module_all_targets  # noqa: E402
from extract_code import extract_from_sources  # noqa: E402
from glob_coverage import check_paths_for_align  # noqa: E402
from message_aliases import ALIASES_REL  # noqa: E402
from registry_globs import collect_module_files, load_registry  # noqa: E402


def _norm(path: str) -> str:
    return path.replace("\\", "/").lstrip("./")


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


def needs_refresh(module: str, ttl_hours: float) -> bool:
    try:
        status = _api("GET", "/api/status")
    except RuntimeError:
        return True
    for item in status.get("modules") or []:
        if item.get("module") != module:
            continue
        cached = item.get("cached_at") or 0
        return (time.time() - cached) / 3600 > ttl_hours
    return True


def refresh_module(module: str, *, force: bool = False) -> dict[str, Any]:
    body: dict[str, Any] = {"module": module}
    if force:
        body["force"] = True
    return _api("POST", "/jobs/refresh-cache", body)


def fetch_snapshot(module: str) -> dict[str, Any]:
    q = urllib.parse.quote(module)
    r = _api("GET", f"/api/snapshot?module={q}")
    return r.get("snapshot") or r


def git_paths_since(ref: str, repo_root: Path) -> list[str]:
    r = subprocess.run(
        ["git", "diff", "--name-only", f"{ref}...HEAD"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if r.returncode != 0:
        raise RuntimeError(f"git diff failed: {r.stderr.strip() or r.stdout.strip()}")
    return [_norm(p) for p in r.stdout.splitlines() if p.strip()]


def ensure_aliases(repo_root: Path, files: dict[str, str]) -> dict[str, str]:
    """Always embed config/message_aliases.yaml when present (ECS compare requires it)."""
    out = dict(files)
    if ALIASES_REL in out:
        return out
    aliases = repo_root / ALIASES_REL
    if aliases.is_file():
        out[ALIASES_REL] = aliases.read_text(encoding="utf-8", errors="replace")
        return out
    # Fallback: central-repo aliases next to scripts/
    central = SCRIPT_DIR.parent / ALIASES_REL
    if central.is_file():
        out[ALIASES_REL] = central.read_text(encoding="utf-8", errors="replace")
    return out


def resolve_compare_files(
    *,
    repo_root: Path,
    registry: dict[str, Any],
    module: str,
    repo: str,
    paths: list[str] | None = None,
    git_since: str | None = None,
) -> tuple[dict[str, str], list[str], str]:
    """
    Resolve protocol file set.
    Returns (files, path_list, source) where source is glob|paths|git_since.
    """
    if paths:
        source = "paths"
        path_list = sorted({_norm(p) for p in paths})
        files: dict[str, str] = {}
        for p in path_list:
            full = repo_root / p
            if full.is_file():
                files[p] = full.read_text(encoding="utf-8", errors="replace")
    elif git_since:
        source = "git_since"
        path_list = sorted(set(git_paths_since(git_since, repo_root)))
        files = {}
        for p in path_list:
            full = repo_root / p
            if full.is_file():
                files[p] = full.read_text(encoding="utf-8", errors="replace")
    else:
        source = "glob"
        files = collect_module_files(repo_root, registry, module, repo)
        path_list = sorted(files.keys())

    files = ensure_aliases(repo_root, files)
    return files, path_list, source


def run_compare(
    *,
    module: str,
    repo: str = "client",
    repo_root: Path | None = None,
    registry_path: Path | None = None,
    paths: list[str] | None = None,
    git_since: str | None = None,
    snapshot_path: Path | None = None,
    force_refresh: bool = False,
    no_refresh: bool = False,
    ttl_hours: float = 6.0,
    target: str | None = None,
    scoped: bool = True,
    check_glob: bool = True,
    use_ecs_compare: bool = True,
) -> dict[str, Any]:
    """
    Run module compare. Local when snapshot_path set; otherwise ECS refresh + compare.
    """
    root = (repo_root or Path.cwd()).resolve()
    reg_path = registry_path or (root / "config" / "wiki-registry.yaml")
    if not reg_path.is_file():
        # Allow running from central repo tests with --registry pointing at fixture root
        raise FileNotFoundError(f"registry not found: {reg_path}")

    registry = load_registry(reg_path)
    if module not in (registry.get("module_map") or {}):
        raise ValueError(f"unknown module in module_map: {module}")

    files, path_list, file_source = resolve_compare_files(
        repo_root=root,
        registry=registry,
        module=module,
        repo=repo,
        paths=paths,
        git_since=git_since,
    )
    protocol_paths = [p for p in path_list if p != ALIASES_REL]
    if not protocol_paths and ALIASES_REL in files and len(files) == 1:
        raise ValueError(
            f"no protocol files resolved for module={module} repo={repo} "
            f"(source={file_source}); check glob / --paths / --git-since"
        )
    if not any(p != ALIASES_REL for p in files):
        raise ValueError(
            f"no readable protocol files for module={module} repo={repo} "
            f"(source={file_source})"
        )

    glob_report: dict[str, Any] | None = None
    if check_glob and protocol_paths:
        glob_report = check_paths_for_align(
            root,
            registry,
            module,
            repo,
            protocol_paths,
            user_explicit=set(protocol_paths) if paths or git_since else set(),
        )

    refresh_info: dict[str, Any] | None = None
    snapshot: dict[str, Any] | None = None
    compare_mode = "local_snapshot"

    if snapshot_path is not None:
        snap_file = Path(snapshot_path)
        if not snap_file.is_file():
            raise FileNotFoundError(f"snapshot not found: {snap_file}")
        snapshot = json.loads(snap_file.read_text(encoding="utf-8"))
        compare_result = compare_module_all_targets(
            snapshot,
            files,
            module=module,
            repo=repo,
            registry_modules=registry.get("modules"),
            explicit_target=target,
            scope_type_names=(
                scope_type_names_from_code(extract_from_sources(files, repo=repo))
                if scoped
                else None
            ),
            repo_root=root,
        )
    else:
        if force_refresh or (not no_refresh and needs_refresh(module, ttl_hours)):
            refresh_info = refresh_module(module, force=force_refresh)

        if use_ecs_compare:
            compare_mode = "ecs_api_compare"
            body: dict[str, Any] = {
                "module": module,
                "repo": repo,
                "files": files,
                "scoped": scoped,
            }
            if target:
                body["target"] = target
            compare_result = _api("POST", "/jobs/api-compare", body)
        else:
            compare_mode = "ecs_snapshot_local"
            snapshot = fetch_snapshot(module)
            compare_result = compare_module_all_targets(
                snapshot,
                files,
                module=module,
                repo=repo,
                registry_modules=registry.get("modules"),
                explicit_target=target,
                scope_type_names=(
                    scope_type_names_from_code(extract_from_sources(files, repo=repo))
                    if scoped
                    else None
                ),
                repo_root=root,
            )

    return {
        "ok": bool(compare_result.get("ok", True)),
        "module": module,
        "repo": repo,
        "file_source": file_source,
        "files": sorted(files.keys()),
        "protocol_paths": protocol_paths,
        "aliases_included": ALIASES_REL in files,
        "scoped": scoped,
        "target": target,
        "compare_mode": compare_mode,
        "refresh": refresh_info,
        "glob_report": glob_report,
        "compare": compare_result,
        "report_md": compare_result.get("report_md", ""),
        "defects": compare_result.get("defects") or [],
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Unified api-compare: glob + aliases + optional refresh"
    )
    parser.add_argument("--module", required=True, help="module name e.g. 战斗")
    parser.add_argument("--repo", choices=("client", "server"), default="client")
    parser.add_argument("--repo-root", default=".", help="game repo root")
    parser.add_argument("--registry", default="config/wiki-registry.yaml")
    parser.add_argument(
        "--paths",
        nargs="*",
        default=None,
        help="explicit protocol paths (overrides glob)",
    )
    parser.add_argument(
        "--git-since",
        default=None,
        help="use git diff --name-only <ref>...HEAD instead of glob",
    )
    parser.add_argument(
        "--snapshot",
        default=None,
        help="local snapshot JSON (skip ECS; for fixtures / offline)",
    )
    parser.add_argument("--force-refresh", action="store_true")
    parser.add_argument("--no-refresh", action="store_true")
    parser.add_argument("--ttl-hours", type=float, default=6.0)
    parser.add_argument("--target", choices=("api_docs", "type_constraints"), default=None)
    parser.add_argument(
        "--scoped",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="scope compare to types found in uploaded files (default: true)",
    )
    parser.add_argument(
        "--check-glob",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="run glob coverage check before compare (default: true)",
    )
    parser.add_argument(
        "--local-after-fetch",
        action="store_true",
        help="GET snapshot then compare locally instead of POST /jobs/api-compare",
    )
    args = parser.parse_args()

    root = Path(args.repo_root).resolve()
    reg = root / args.registry
    try:
        result = run_compare(
            module=args.module.strip(),
            repo=args.repo,
            repo_root=root,
            registry_path=reg,
            paths=args.paths,
            git_since=args.git_since,
            snapshot_path=Path(args.snapshot) if args.snapshot else None,
            force_refresh=args.force_refresh,
            no_refresh=args.no_refresh,
            ttl_hours=args.ttl_hours,
            target=args.target,
            scoped=args.scoped,
            check_glob=args.check_glob,
            use_ecs_compare=not args.local_after_fetch,
        )
    except (ValueError, FileNotFoundError, RuntimeError) as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False, indent=2))
        sys.exit(1)

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
