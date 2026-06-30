"""Session engine: discover and browse agent session histories (read-only).

Supported agent session layouts:
  - .claude/projects/     — project directories with JSONL files
  - .codex/sessions/      — {year}/{month}/{day}/{session_id}/ tree
  - .cursor/projects/     — similar to Claude
  - .hermes/sessions/     — similar to Codex
  - .teamo/projects/      — similar to Claude

All operations are read-only. We never modify session data.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from skill_manager.models import SessionCollection, SessionMeta


def _format_timestamp(ts: float) -> str:
    """Unix timestamp -> ISO 8601 string."""
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _fast_tree_size(dir_path: Path) -> int:
    total = 0
    try:
        for root, _, files in os.walk(dir_path):
            for name in files:
                try:
                    total += (Path(root) / name).stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _count_jsonl_messages(path: Path) -> int:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


def _extract_title_from_jsonl(path: Path) -> str:
    """Extract first user message as session title.

    Handles:
      - Claude:  {"type":"user","message":{"role":"user","content":[...]}}
      - Codex CLI (old):  {"type":"message","payload":{"role":"user","content":[...]}}
      - Codex IDE:  {"type":"turn_context","payload":{"context":{"messages":[...]}}}
      - Codex IDE:  {"type":"session_meta","payload":{"cwd":"..."}} fallback
    """
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(entry, dict):
                    continue

                typ = entry.get("type", "")

                # ── Claude format: type=user, message.content is array ──
                if typ == "user":
                    msg = entry.get("message", {})
                    if isinstance(msg, dict):
                        content = msg.get("content", "")
                        if isinstance(content, list):
                            parts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") in ("text", "input_text")]
                            text = " ".join(parts).strip()
                            if text:
                                return text[:120]
                        elif isinstance(content, str) and content.strip():
                            return content.strip()[:120]

                # ── Codex CLI format: type=message, payload.role=user ──
                if typ == "message":
                    payload = entry.get("payload", {})
                    if isinstance(payload, dict) and payload.get("role") == "user":
                        content = payload.get("content", "")
                        if isinstance(content, list):
                            parts = [c.get("text", "") for c in content if isinstance(c, dict)]
                            text = " ".join(parts).strip()
                            if text:
                                return text[:120]
                        elif isinstance(content, str) and content.strip():
                            return content.strip()[:120]

                # ── Codex IDE format: type=turn_context, payload.context.messages ──
                if typ == "turn_context":
                    payload = entry.get("payload", {})
                    ctx = payload.get("context", {})
                    msgs = ctx.get("messages", [])
                    if isinstance(msgs, list):
                        for m in msgs:
                            if isinstance(m, dict) and m.get("role") == "user":
                                content = m.get("content", "")
                                if isinstance(content, list):
                                    parts = [c.get("text", "") for c in content if isinstance(c, dict)]
                                    text = " ".join(parts).strip()
                                    if text:
                                        return text[:120]
                                elif isinstance(content, str) and content.strip():
                                    return content.strip()[:120]

                # ── Codex IDE: session_meta.cwd fallback (show last path segment + project name) ──
                if typ == "session_meta":
                    payload = entry.get("payload", {})
                    cwd = payload.get("cwd", "")
                    if isinstance(cwd, str) and cwd.strip():
                        # Use last 2 segments for readability, e.g. "0.code/ai_outbonud_calling.fandow.com"
                        parts = cwd.replace("\\", "/").rstrip("/").split("/")
                        if len(parts) >= 2:
                            return "/".join(parts[-2:])[:120]
                        return cwd.strip()[:120]

    except OSError:
        pass
    return ""


def _extract_title_from_dir(session_dir: Path) -> str:
    """Try to extract title from any JSONL file in the session directory."""
    jsonl_files = sorted(session_dir.glob("*.jsonl"))
    for f in jsonl_files:
        title = _extract_title_from_jsonl(f)
        if title:
            return title
    return ""


# ── Agent-specific scanners ──────────────────────────────────────


def _scan_claude_sessions(agent_root: Path, agent_name: str) -> SessionCollection:
    """Scan .claude/projects/ — each subdirectory is one session."""
    projects_dir = agent_root / "projects"
    if not projects_dir.is_dir():
        return SessionCollection(agent_name=agent_name)

    sessions: list[SessionMeta] = []
    for entry in sorted(projects_dir.iterdir()):
        if not entry.is_dir():
            continue
        if "-latest-" in entry.name:
            continue

        size = _fast_tree_size(entry)
        jsonl_files = sorted(entry.glob("*.jsonl"))
        total_msgs = sum(_count_jsonl_messages(f) for f in jsonl_files)
        title = _extract_title_from_dir(entry)

        stat = entry.stat()
        sessions.append(SessionMeta(
            id=entry.name,
            title=title,
            created_at=_format_timestamp(stat.st_ctime),
            updated_at=_format_timestamp(stat.st_mtime),
            message_count=total_msgs,
            size_bytes=size,
            agent_name=agent_name,
            source_dir=str(entry),
        ))

    sessions.sort(key=lambda s: s.updated_at, reverse=True)
    total_size = sum(s.size_bytes for s in sessions)
    return SessionCollection(
        agent_name=agent_name,
        total_count=len(sessions),
        total_size_bytes=total_size,
        sessions=sessions,
    )


def _scan_codex_sessions(agent_root: Path, agent_name: str) -> SessionCollection:
    """Scan .codex/sessions/{year}/{month}/{day}/{session_id}/ JSONL tree.

    Each leaf directory containing .jsonl files is one session.
    """
    sessions_dir = agent_root / "sessions"
    if not sessions_dir.is_dir():
        return SessionCollection(agent_name=agent_name)

    sessions: list[SessionMeta] = []

    # Walk depth-first: find leaf dirs that contain .jsonl files, NOT just other dirs
    def _walk(d: Path, depth: int = 0):
        if depth > 5:
            return
        # Check if this dir itself contains jsonl files
        has_jsonl = any(f.suffix == ".jsonl" for f in d.iterdir() if f.is_file())
        subdirs = [e for e in d.iterdir() if e.is_dir()]

        if has_jsonl:
            # This is a session leaf
            size = _fast_tree_size(d)
            jsonl_files = sorted(d.glob("*.jsonl"))
            total_msgs = sum(_count_jsonl_messages(f) for f in jsonl_files)
            title = _extract_title_from_dir(d)
            stat = d.stat()
            # Build readable id from relative path
            rel = d.relative_to(sessions_dir).as_posix()
            sessions.append(SessionMeta(
                id=rel,
                title=title,
                created_at=_format_timestamp(stat.st_ctime),
                updated_at=_format_timestamp(stat.st_mtime),
                message_count=total_msgs,
                size_bytes=size,
                agent_name=agent_name,
                source_dir=str(d),
            ))
        else:
            # Recurse into subdirectories
            for sub in sorted(subdirs):
                _walk(sub, depth + 1)

    for year_dir in sorted(sessions_dir.iterdir()):
        if year_dir.is_dir():
            _walk(year_dir)

    sessions.sort(key=lambda s: s.updated_at, reverse=True)
    total_size = sum(s.size_bytes for s in sessions)
    return SessionCollection(
        agent_name=agent_name,
        total_count=len(sessions),
        total_size_bytes=total_size,
        sessions=sessions,
    )


def _scan_cursor_sessions(agent_root: Path, agent_name: str) -> SessionCollection:
    return _scan_claude_sessions(agent_root, agent_name)


def _scan_hermes_sessions(agent_root: Path, agent_name: str) -> SessionCollection:
    return _scan_codex_sessions(agent_root, agent_name)


def _scan_teamo_sessions(agent_root: Path, agent_name: str) -> SessionCollection:
    return _scan_claude_sessions(agent_root, agent_name)


SCANNERS = {
    ".claude": _scan_claude_sessions,
    ".codex": _scan_codex_sessions,
    ".cursor": _scan_cursor_sessions,
    ".hermes": _scan_hermes_sessions,
    ".teamo": _scan_teamo_sessions,
}


def discover_agent_sessions(agent_root: Path, agent_name: str) -> SessionCollection | None:
    scanner = SCANNERS.get(agent_name)
    if scanner is None:
        return None
    return scanner(agent_root, agent_name)


def discover_all_sessions(
    agent_roots: dict[str, Path],
) -> list[SessionCollection]:
    results: list[SessionCollection] = []
    for agent_name, root in agent_roots.items():
        if agent_name not in SCANNERS:
            continue
        col = discover_agent_sessions(root, agent_name)
        if col and col.total_count > 0:
            results.append(col)
    return results


def get_session_files(session_dir: Path) -> dict[str, Any]:
    if not session_dir.is_dir():
        return {"error": "Not found", "path": str(session_dir)}

    files: list[dict[str, Any]] = []
    total_size = 0
    for root_str, _, file_names in os.walk(session_dir):
        root_path = Path(root_str)
        for name in sorted(file_names):
            full = root_path / name
            try:
                size = full.stat().st_size
            except OSError:
                size = 0
            total_size += size
            files.append({
                "name": name,
                "path": str(full.relative_to(session_dir)),
                "size": size,
                "ext": full.suffix.lower(),
            })

    return {
        "path": str(session_dir),
        "file_count": len(files),
        "total_size": total_size,
        "files": files,
    }
