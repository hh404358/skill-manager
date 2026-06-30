"""Agent Manager data models.

Defines the unified data structures for agents, skills, MCP configs, and sessions.
All models are plain dict-compatible — no external dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# ── MCP Server Config ────────────────────────────────────────────


@dataclass
class MCPServer:
    """Unified MCP server configuration, parsed from mcp.json."""
    name: str
    command: str
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    source_file: str = ""          # e.g. /home/user/.cursor/mcp.json
    raw_config: dict[str, Any] = field(default_factory=dict)  # original JSON for write-back

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "command": self.command,
            "args": self.args,
            "env": self.env,
            "source_file": self.source_file,
        }

    def fingerprint(self) -> str:
        """Stable hash for detecting config changes."""
        import hashlib
        import json
        payload = json.dumps({
            "command": self.command,
            "args": self.args,
            "env": dict(sorted(self.env.items())),
        }, sort_keys=True)
        return hashlib.sha256(payload.encode()).hexdigest()[:16]


@dataclass
class MCPManifest:
    """All MCP servers configured for one agent."""
    agent_name: str
    source_file: str
    servers: list[MCPServer] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_name": self.agent_name,
            "source_file": self.source_file,
            "server_count": len(self.servers),
            "servers": [s.to_dict() for s in self.servers],
        }


# ── Session Meta ─────────────────────────────────────────────────


@dataclass
class SessionMeta:
    """Read-only session summary."""
    id: str
    title: str = ""
    created_at: str = ""           # ISO 8601
    updated_at: str = ""
    message_count: int = 0
    size_bytes: int = 0
    agent_name: str = ""
    source_dir: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "message_count": self.message_count,
            "size_bytes": self.size_bytes,
            "agent_name": self.agent_name,
            "source_dir": self.source_dir,
        }


@dataclass
class SessionCollection:
    """All sessions for one agent."""
    agent_name: str
    total_count: int = 0
    total_size_bytes: int = 0
    sessions: list[SessionMeta] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        from skill_manager.core import format_size as fmt
        return {
            "agent_name": self.agent_name,
            "total_count": self.total_count,
            "total_size_bytes": self.total_size_bytes,
            "total_size_human": fmt(self.total_size_bytes),
            "sessions": [s.to_dict() for s in self.sessions],
        }


# ── Agent Manifest ───────────────────────────────────────────────


@dataclass
class AgentManifest:
    """Complete manifest for one agent: skills + MCPs + sessions."""
    name: str                      # directory name, e.g. ".claude"
    display_name: str = ""
    root: str = ""
    capabilities: list[str] = field(default_factory=list)  # ["skills", "mcp", "sessions"]
    skills_dir: str = ""
    skill_count: int = 0
    mcps: MCPManifest | None = None
    session_summary: dict[str, Any] = field(default_factory=dict)  # SessionCollection.to_dict()

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "name": self.name,
            "display_name": self.display_name,
            "root": self.root,
            "capabilities": self.capabilities,
            "skills_dir": self.skills_dir,
            "skill_count": self.skill_count,
        }
        if self.mcps:
            result["mcps"] = self.mcps.to_dict()
        if self.session_summary:
            result["sessions"] = self.session_summary
        return result


# ── MCP Diff ─────────────────────────────────────────────────────


@dataclass
class MCPDiffItem:
    """One MCP server comparison result."""
    name: str
    status: str  # "only_left", "only_right", "different", "identical"
    left_fingerprint: str = ""
    right_fingerprint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "left_fingerprint": self.left_fingerprint,
            "right_fingerprint": self.right_fingerprint,
        }


@dataclass
class MCPDiff:
    """Full MCP diff between two agents."""
    left_agent: str
    right_agent: str
    only_left: list[MCPDiffItem] = field(default_factory=list)
    only_right: list[MCPDiffItem] = field(default_factory=list)
    different: list[MCPDiffItem] = field(default_factory=list)
    identical: list[MCPDiffItem] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "left_agent": self.left_agent,
            "right_agent": self.right_agent,
            "only_left": [i.to_dict() for i in self.only_left],
            "only_right": [i.to_dict() for i in self.only_right],
            "different": [i.to_dict() for i in self.different],
            "identical_count": len(self.identical),
            "identical": not self.only_left and not self.only_right and not self.different,
        }
