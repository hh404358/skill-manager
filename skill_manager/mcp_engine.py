"""MCP engine: discover, parse, diff, and sync MCP configurations.

All agents store MCP configs under ~/.<agent>/mcp.json in the standard format:
{ "mcpServers": { "name": { "command", "args", "env" } } }

This module parses each agent's mcp.json into a unified MCPManifest,
provides diff/merge operations, and handles safe write-back.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from skill_manager.models import MCPDiff, MCPDiffItem, MCPManifest, MCPServer

MCP_CONFIG_FILES = ["mcp.json", ".mcp.json"]


def _find_mcp_file(agent_root: Path) -> Path | None:
    """Find the first existing MCP config file in agent_root."""
    for name in MCP_CONFIG_FILES:
        candidate = agent_root / name
        if candidate.is_file():
            return candidate
    return None


def parse_mcp(file_path: Path) -> MCPManifest | None:
    """Parse an mcp.json file into a MCPManifest."""
    try:
        raw = json.loads(file_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    servers_dict = raw.get("mcpServers", {})
    if not isinstance(servers_dict, dict):
        return None
    agent_name = file_path.parent.name
    servers = []
    for name, cfg in servers_dict.items():
        if not isinstance(cfg, dict):
            continue
        server = MCPServer(
            name=name,
            command=cfg.get("command", ""),
            args=cfg.get("args", []),
            env=cfg.get("env", {}),
            source_file=str(file_path),
            raw_config=cfg,
        )
        servers.append(server)
    return MCPManifest(
        agent_name=agent_name,
        source_file=str(file_path),
        servers=servers,
    )


def discover_agent_mcps(agent_root: Path) -> MCPManifest | None:
    """Discover and parse MCP config for one agent. Returns None if no mcp.json exists."""
    mcp_file = _find_mcp_file(agent_root)
    if not mcp_file:
        return None
    return parse_mcp(mcp_file)


def diff_mcps(left: MCPManifest, right: MCPManifest) -> MCPDiff:
    """Compare MCP configs between two agents."""
    left_map = {s.name: s for s in left.servers}
    right_map = {s.name: s for s in right.servers}

    only_left_names = set(left_map) - set(right_map)
    only_right_names = set(right_map) - set(left_map)
    common = set(left_map) & set(right_map)

    only_left = []
    only_right = []
    different = []
    identical = []

    for name in sorted(only_left_names):
        only_left.append(MCPDiffItem(
            name=name,
            status="only_left",
            left_fingerprint=left_map[name].fingerprint(),
        ))

    for name in sorted(only_right_names):
        only_right.append(MCPDiffItem(
            name=name,
            status="only_right",
            right_fingerprint=right_map[name].fingerprint(),
        ))

    for name in sorted(common):
        lfp = left_map[name].fingerprint()
        rfp = right_map[name].fingerprint()
        item = MCPDiffItem(
            name=name,
            status="different" if lfp != rfp else "identical",
            left_fingerprint=lfp,
            right_fingerprint=rfp,
        )
        if lfp != rfp:
            different.append(item)
        else:
            identical.append(item)

    return MCPDiff(
        left_agent=left.agent_name,
        right_agent=right.agent_name,
        only_left=only_left,
        only_right=only_right,
        different=different,
        identical=identical,
    )


def sync_mcp_to_target(
    source: MCPManifest,
    target_root: Path,
    server_names: list[str],
    dry_run: bool = False,
) -> dict[str, Any]:
    """Copy specified MCP servers from source agent to target agent.

    Args:
        source: Source MCP manifest.
        target_root: Target agent root directory (e.g. ~/.cursor).
        server_names: List of MCP server names to sync.
        dry_run: If True, preview without writing.

    Returns:
        Operation result dict with added/updated/skipped/failed lists.
    """
    added: list[str] = []
    updated: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []

    # Read or create target mcp.json
    target_file = _find_mcp_file(target_root)
    if target_file is None:
        target_file = target_root / "mcp.json"

    if target_file.exists():
        try:
            target_raw = json.loads(target_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            target_raw = {}
    else:
        target_raw = {}

    # Preserve non-mcpServers keys in target
    target_servers = target_raw.get("mcpServers", {})
    if not isinstance(target_servers, dict):
        target_servers = {}

    source_map = {s.name: s for s in source.servers}

    for name in server_names:
        if name not in source_map:
            skipped.append(f"{name}: not found in source")
            continue
        src_server = source_map[name]
        new_entry = src_server.raw_config.copy()

        if name in target_servers:
            old_fp = hashlib.sha256(
                json.dumps(target_servers[name], sort_keys=True).encode()
            ).hexdigest()[:16]
            new_fp = src_server.fingerprint()
            if old_fp == new_fp:
                skipped.append(f"{name}: already identical")
                continue
            updated.append(name)
        else:
            added.append(name)

        if not dry_run:
            target_servers[name] = new_entry

    if not dry_run and (added or updated):
        target_raw["mcpServers"] = target_servers
        # Atomic write: temp file + rename
        tmp_file = target_file.with_suffix(".tmp.json")
        tmp_file.write_text(json.dumps(target_raw, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp_file.replace(target_file)

    return {
        "dry_run": dry_run,
        "source_agent": source.agent_name,
        "target_agent": target_root.name,
        "target_file": str(target_file),
        "added": added,
        "updated": updated,
        "skipped": skipped,
        "failed": failed,
    }


def unify_mcp(
    source: MCPManifest,
    targets: list[tuple[Path, MCPManifest]],
    server_names: list[str],
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    """Sync selected MCP servers from one source to multiple targets at once.

    Returns list of per-target results.
    """
    results = []
    for target_root, target_manifest in targets:
        result = sync_mcp_to_target(source, target_root, server_names, dry_run=dry_run)
        results.append(result)
    return results


def delete_mcp_from_target(
    target_root: Path,
    server_names: list[str],
    dry_run: bool = False,
) -> dict[str, Any]:
    """Remove specified MCP servers from target agent's mcp.json."""
    deleted: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []

    target_file = _find_mcp_file(target_root)
    if not target_file:
        return {
            "dry_run": dry_run,
            "target_agent": target_root.name,
            "target_file": str(target_root / "mcp.json"),
            "deleted": [],
            "skipped": server_names,
            "failed": [],
        }

    try:
        target_raw = json.loads(target_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        return {
            "dry_run": dry_run,
            "target_agent": target_root.name,
            "target_file": str(target_file),
            "deleted": [],
            "skipped": [],
            "failed": [f"failed to read: {e}"],
        }

    target_servers = target_raw.get("mcpServers", {})

    for name in server_names:
        if name not in target_servers:
            skipped.append(name)
            continue
        deleted.append(name)
        if not dry_run:
            del target_servers[name]

    if not dry_run and deleted:
        target_raw["mcpServers"] = target_servers
        tmp_file = target_file.with_suffix(".tmp.json")
        tmp_file.write_text(json.dumps(target_raw, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp_file.replace(target_file)

    return {
        "dry_run": dry_run,
        "target_agent": target_root.name,
        "target_file": str(target_file),
        "deleted": deleted,
        "skipped": skipped,
        "failed": failed,
    }
