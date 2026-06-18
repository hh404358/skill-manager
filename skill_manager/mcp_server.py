"""MCP stdio server for Skill Manager.

Exposes Skill Manager operations as MCP tools so that any MCP client (including
agents) can list agents, inspect skills, diff/sync/delete/upload files, and
launch the web frontend.

The server speaks JSON-RPC 2.0 over stdin/stdout and requires no third-party
dependencies.
"""

from __future__ import annotations

import base64
import json
import sys
import threading
import traceback
from typing import Any

from skill_manager.core import (
    delete_files,
    diff_directories,
    discover_agents,
    get_skill_detail,
    read_file_content,
    safe_path,
    save_uploaded_file,
    sync_directories,
    text_diff,
)
from skill_manager import registry as reg
from skill_manager.http_server import run_server

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "skill-manager"
SERVER_VERSION = "1.1.0"


def _send(message: dict[str, Any]) -> None:
    data = json.dumps(message, ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.write(b"\n")
    sys.stdout.buffer.flush()


def _error_response(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": code, "message": message},
    }


def _result_response(req_id: Any, result: Any) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "result": result,
    }


def _tool_result(text: str, is_error: bool = False) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }


TOOLS = [
    {
        "name": "skill_manager_list_agents",
        "description": "List all agent directories and their skills with summary info (name, description, file count, total size).",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "skill_manager_get_skill_detail",
        "description": "Get detailed information about a single skill directory, including description, file tree, and SKILL.md content.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute path to the skill directory."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "skill_manager_diff_skills",
        "description": "Compare two skill directories and return a detailed diff with file sizes and unified text diffs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "left": {"type": "string", "description": "Absolute path to the left/source skill directory."},
                "right": {"type": "string", "description": "Absolute path to the right/target skill directory."},
            },
            "required": ["left", "right"],
        },
    },
    {
        "name": "skill_manager_sync_skills",
        "description": "Copy missing or changed files from source skill to target skill. Never deletes target files unless explicitly requested via delete_files.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string", "description": "Absolute path to the source skill directory."},
                "target": {"type": "string", "description": "Absolute path to the target skill directory."},
                "dry_run": {"type": "boolean", "description": "If true, only report what would be copied/updated without making changes."},
            },
            "required": ["source", "target"],
        },
    },
    {
        "name": "skill_manager_delete_files",
        "description": "Delete specified files from a target skill directory. Refuses to delete directories or paths outside the target. Use dry_run first.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Absolute path to the skill directory."},
                "files": {"type": "array", "items": {"type": "string"}, "description": "Relative file paths to delete."},
                "dry_run": {"type": "boolean", "description": "If true, only report what would be deleted."},
            },
            "required": ["target", "files"],
        },
    },
    {
        "name": "skill_manager_upload_file",
        "description": "Upload a single file (base64 encoded) into a target skill directory.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_dir": {"type": "string", "description": "Absolute path to the target skill directory."},
                "filename": {"type": "string", "description": "Name of the file to create."},
                "content_base64": {"type": "string", "description": "File content encoded as base64."},
            },
            "required": ["target_dir", "filename", "content_base64"],
        },
    },
    {
        "name": "skill_manager_init_registry",
        "description": "Initialize the centralized skill registry (~/.agents/skills, config.json, skill-registry.json) and migrate existing skills.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "skill_manager_sync_registry",
        "description": "Sync skills from the registry to agent directories via junctions. Optionally sync only one agent.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent": {"type": "string", "description": "Optional agent name to sync only that agent."},
            },
            "required": [],
        },
    },
    {
        "name": "skill_manager_list_registry",
        "description": "List all skills in the centralized registry with assignments, scope, and sizes.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "skill_manager_assign_skill",
        "description": "Assign a shared skill to a specific agent in the registry.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "skill": {"type": "string", "description": "Skill name or registry key."},
                "agent": {"type": "string", "description": "Agent name."},
            },
            "required": ["skill", "agent"],
        },
    },
    {
        "name": "skill_manager_unassign_skill",
        "description": "Remove a skill assignment from a specific agent in the registry.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "skill": {"type": "string", "description": "Skill name or registry key."},
                "agent": {"type": "string", "description": "Agent name."},
            },
            "required": ["skill", "agent"],
        },
    },
    {
        "name": "skill_manager_add_skill",
        "description": "Create a new skill in centralized storage.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Skill name."},
                "scope": {"type": "string", "description": "'shared' or 'agent'."},
                "agent": {"type": "string", "description": "Agent name if scope='agent'."},
                "skill_md_content": {"type": "string", "description": "Optional SKILL.md content."},
            },
            "required": ["name"],
        },
    },
    {
        "name": "skill_manager_import_skill",
        "description": "Import an existing skill directory or ZIP into centralized storage.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string", "description": "Source directory or ZIP path."},
                "name": {"type": "string", "description": "Optional target skill name."},
                "scope": {"type": "string", "description": "'shared' or 'agent'."},
                "agent": {"type": "string", "description": "Agent name if scope='agent'."},
            },
            "required": ["source"],
        },
    },
    {
        "name": "skill_manager_remove_skill",
        "description": "Remove a skill from centralized storage and its junctions.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "skill": {"type": "string", "description": "Skill name or registry key."},
            },
            "required": ["skill"],
        },
    },
    {
        "name": "skill_manager_status",
        "description": "Show sync status for all agents: synced, missing, conflict, extra, native skills.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "skill_manager_dedup",
        "description": "Find duplicate skills across agent directories and report potential savings.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "skill_manager_conflicts",
        "description": "List real directories that conflict with registry junctions for each agent.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "skill_manager_content_conflicts",
        "description": "Find skills with the same name but different content across agents.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "skill_manager_resolve_content_conflict",
        "description": "Unify all agents to use one agent's version of a same-name skill.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "skill_name": {"type": "string", "description": "Skill name with conflicting content."},
                "source_agent": {"type": "string", "description": "Agent whose version becomes canonical."},
            },
            "required": ["skill_name", "source_agent"],
        },
    },
    {
        "name": "skill_manager_detect_agents",
        "description": "Scan HOME for .xx directories containing skills and report detected agents.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "skill_manager_serve_frontend",
        "description": "Start the Skill Manager web frontend on a local port. Returns the URL. The server runs in a background process and serves until the process is killed.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "port": {"type": "integer", "description": "Port to listen on (0 = random available port)."},
            },
        },
    },
]


def _handle_list_agents(_args: dict[str, Any]) -> dict[str, Any]:
    agents = discover_agents()
    lines = []
    for agent in agents:
        lines.append(f"[{agent['name']}] {agent['path']} ({len(agent['skills'])} skills)")
        for skill in agent["skills"]:
            junc = " ↗" if skill.get("junction_target") else ""
            lines.append(
                f"  • {skill['name']}{junc} — {skill.get('file_count', 0)} files, "
                f"{skill.get('total_size_human', '0 B')} — {skill.get('description', '')[:80]}"
            )
    return _tool_result("\n".join(lines))


def _handle_get_skill_detail(args: dict[str, Any]) -> dict[str, Any]:
    try:
        path = safe_path(args["path"])
    except (KeyError, ValueError) as e:
        return _tool_result(f"Invalid path: {e}", is_error=True)
    if not path.is_dir():
        return _tool_result(f"Not a directory: {path}", is_error=True)
    data = get_skill_detail(path)
    lines = [
        f"Name: {data['name']}",
        f"Path: {data['path']}",
        f"Files: {data['file_count']} ({data['total_size_human']})",
        f"SKILL.md: {'yes' if data['has_skill_md'] else 'no'}",
        "",
        "Files:",
    ]
    for f in data.get("files", []):
        lines.append(f"  {f['path']} ({f['size_human']})")
    if data.get("skill_md"):
        lines.append("")
        lines.append("SKILL.md preview (first 2000 chars):")
        lines.append(data["skill_md"][:2000])
    return _tool_result("\n".join(lines))


def _handle_diff(args: dict[str, Any]) -> dict[str, Any]:
    try:
        left = safe_path(args["left"])
        right = safe_path(args["right"])
    except (KeyError, ValueError) as e:
        return _tool_result(f"Invalid path: {e}", is_error=True)
    result = diff_directories(left, right)
    lines = [
        f"Left:  {result['left']}",
        f"Right: {result['right']}",
        f"Identical: {result['identical']}",
        f"Only in left: {len(result['only_left'])}",
        f"Only in right: {len(result['only_right'])}",
        f"Different: {len(result['different'])}",
        f"Identical files: {result['identical_count']}",
        "",
    ]
    if result["only_left"]:
        lines.append("Only in left:")
        for f in result["only_left"]:
            lines.append(f"  + {f['path']} ({f['size_human']})")
    if result["only_right"]:
        lines.append("Only in right:")
        for f in result["only_right"]:
            lines.append(f"  - {f['path']} ({f['size_human']})")
    if result["different"]:
        lines.append("Different:")
        for f in result["different"]:
            delta = f["left_size"] - f["right_size"]
            delta_str = f"{delta:+,d} B" if delta else "±0 B"
            lines.append(
                f"  ~ {f['path']} ({f['left_size_human']} -> {f['right_size_human']}, {delta_str})"
            )
        # Append unified diffs for first 3 text files.
        lines.append("")
        lines.append("Unified diffs (first 3 changed text files):")
        for f in result["different"][:3]:
            rel = f["path"]
            if not f["is_text"]:
                lines.append(f"\n--- {rel} ---\n(Binary file, no text diff)")
                continue
            diff_lines = text_diff(left, right, rel)
            lines.append(f"\n--- {rel} ---")
            lines.extend(diff_lines[:200])
            if len(diff_lines) > 200:
                lines.append("... (truncated)")
    return _tool_result("\n".join(lines))


def _handle_sync(args: dict[str, Any]) -> dict[str, Any]:
    try:
        source = safe_path(args["source"])
        target = safe_path(args["target"])
        dry_run = bool(args.get("dry_run", False))
    except (KeyError, ValueError) as e:
        return _tool_result(f"Invalid path: {e}", is_error=True)
    result = sync_directories(source, target, dry_run=dry_run)
    mode = "Dry-run" if dry_run else "Sync"
    lines = [
        f"{mode}: {result['source']} -> {result['target']}",
        f"Copied:  {len(result['copied'])}",
        f"Updated: {len(result['updated'])}",
        f"Failed:  {len(result['failed'])}",
    ]
    if result["copied"]:
        lines.append("")
        lines.append("Copied:")
        for f in result["copied"]:
            lines.append(f"  + {f}")
    if result["updated"]:
        lines.append("")
        lines.append("Updated:")
        for f in result["updated"]:
            lines.append(f"  ~ {f}")
    if result["failed"]:
        lines.append("")
        lines.append("Failed:")
        for f in result["failed"]:
            lines.append(f"  ! {f}")
    return _tool_result("\n".join(lines))


def _handle_delete(args: dict[str, Any]) -> dict[str, Any]:
    try:
        target = safe_path(args["target"])
        files = list(args.get("files", []))
        dry_run = bool(args.get("dry_run", False))
    except (KeyError, ValueError) as e:
        return _tool_result(f"Invalid path: {e}", is_error=True)
    if not files:
        return _tool_result("No files specified for deletion.", is_error=True)
    result = delete_files(target, files, dry_run=dry_run)
    mode = "Dry-run delete" if dry_run else "Delete"
    lines = [
        f"{mode}: {result['target']}",
        f"Deleted: {len(result['deleted'])}",
        f"Skipped: {len(result['skipped'])}",
        f"Failed:  {len(result['failed'])}",
    ]
    if result["deleted"]:
        lines.append("")
        lines.append("Deleted:")
        for f in result["deleted"]:
            lines.append(f"  - {f}")
    if result["skipped"]:
        lines.append("")
        lines.append("Skipped (not found):")
        for f in result["skipped"]:
            lines.append(f"  ? {f}")
    if result["failed"]:
        lines.append("")
        lines.append("Failed:")
        for f in result["failed"]:
            lines.append(f"  ! {f}")
    return _tool_result("\n".join(lines))


def _handle_upload(args: dict[str, Any]) -> dict[str, Any]:
    try:
        target_dir = safe_path(args["target_dir"])
        filename = args["filename"]
        content = base64.b64decode(args["content_base64"])
    except (KeyError, ValueError) as e:
        return _tool_result(f"Invalid input: {e}", is_error=True)
    if not target_dir.is_dir():
        return _tool_result(f"Target is not a directory: {target_dir}", is_error=True)
    result = save_uploaded_file(target_dir, filename, content)
    if result.get("saved"):
        return _tool_result(
            f"Saved {result['filename']} ({result['size_human']}) to {result['path']}"
        )
    return _tool_result(f"Failed to save {filename}: {result.get('error')}", is_error=True)


def _registry_result(data: dict[str, Any]) -> dict[str, Any]:
    if "error" in data:
        return _tool_result(f"Error: {data['error']}", is_error=True)
    return _tool_result(json.dumps(data, ensure_ascii=False, indent=2))


def _handle_init_registry(_args: dict[str, Any]) -> dict[str, Any]:
    return _registry_result(reg.init_registry())


def _handle_sync_registry(args: dict[str, Any]) -> dict[str, Any]:
    return _registry_result(reg.sync_skills(args.get("agent")))


def _handle_list_registry(_args: dict[str, Any]) -> dict[str, Any]:
    return _registry_result(reg.list_registry())


def _handle_assign(args: dict[str, Any]) -> dict[str, Any]:
    return _registry_result(reg.assign_skill(args.get("skill", ""), args.get("agent", "")))


def _handle_unassign(args: dict[str, Any]) -> dict[str, Any]:
    return _registry_result(reg.unassign_skill(args.get("skill", ""), args.get("agent", "")))


def _handle_add_skill(args: dict[str, Any]) -> dict[str, Any]:
    return _registry_result(reg.add_skill(
        args.get("name", ""),
        scope=args.get("scope", "shared"),
        agent=args.get("agent", ""),
        skill_md_content=args.get("skill_md_content", ""),
    ))


def _handle_import_skill(args: dict[str, Any]) -> dict[str, Any]:
    return _registry_result(reg.import_skill(
        args.get("source", ""),
        name=args.get("name", ""),
        scope=args.get("scope", "shared"),
        agent=args.get("agent", ""),
    ))


def _handle_remove_skill(args: dict[str, Any]) -> dict[str, Any]:
    return _registry_result(reg.remove_skill(args.get("skill", "")))


def _handle_status(_args: dict[str, Any]) -> dict[str, Any]:
    return _registry_result(reg.compute_status())


def _handle_dedup(_args: dict[str, Any]) -> dict[str, Any]:
    return _registry_result(reg.compute_dedup())


def _handle_conflicts(_args: dict[str, Any]) -> dict[str, Any]:
    return _registry_result(reg.compute_conflicts())


def _handle_content_conflicts(_args: dict[str, Any]) -> dict[str, Any]:
    return _registry_result(reg.compute_content_conflicts())


def _handle_resolve_content_conflict(args: dict[str, Any]) -> dict[str, Any]:
    return _registry_result(reg.resolve_content_conflict(args.get("skill_name", ""), args.get("source_agent", "")))


def _handle_detect_agents(_args: dict[str, Any]) -> dict[str, Any]:
    detected = reg.detect_agents()
    lines = [f"Detected {len(detected)} agent(s):"]
    for a in detected:
        lines.append(f"  • {a['display_name']} ({a['name']}): {a['skill_dirs'][0]} {'[new]' if a['is_new'] else ''}")
    return _tool_result("\n".join(lines))


def _handle_serve(args: dict[str, Any]) -> dict[str, Any]:
    port = int(args.get("port", 0))
    try:
        _httpd, url = run_server(port)
    except Exception as e:
        traceback.print_exc(file=sys.stderr)
        return _tool_result(f"Failed to start frontend: {e}", is_error=True)
    return _tool_result(
        f"Frontend started at {url}. The server runs in a background thread "
        "while this MCP server process is alive."
    )


TOOL_HANDLERS = {
    "skill_manager_list_agents": _handle_list_agents,
    "skill_manager_get_skill_detail": _handle_get_skill_detail,
    "skill_manager_diff_skills": _handle_diff,
    "skill_manager_sync_skills": _handle_sync,
    "skill_manager_delete_files": _handle_delete,
    "skill_manager_upload_file": _handle_upload,
    "skill_manager_init_registry": _handle_init_registry,
    "skill_manager_sync_registry": _handle_sync_registry,
    "skill_manager_list_registry": _handle_list_registry,
    "skill_manager_assign_skill": _handle_assign,
    "skill_manager_unassign_skill": _handle_unassign,
    "skill_manager_add_skill": _handle_add_skill,
    "skill_manager_import_skill": _handle_import_skill,
    "skill_manager_remove_skill": _handle_remove_skill,
    "skill_manager_status": _handle_status,
    "skill_manager_dedup": _handle_dedup,
    "skill_manager_conflicts": _handle_conflicts,
    "skill_manager_content_conflicts": _handle_content_conflicts,
    "skill_manager_resolve_content_conflict": _handle_resolve_content_conflict,
    "skill_manager_detect_agents": _handle_detect_agents,
    "skill_manager_serve_frontend": _handle_serve,
}


def _handle_initialize(req_id: Any) -> dict[str, Any]:
    return _result_response(req_id, {
        "protocolVersion": PROTOCOL_VERSION,
        "capabilities": {"tools": {}},
        "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
    })


def _handle_tools_list(req_id: Any) -> dict[str, Any]:
    return _result_response(req_id, {"tools": TOOLS})


def _handle_tools_call(req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
    name = params.get("name")
    args = params.get("arguments", {})
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        return _error_response(req_id, -32601, f"Unknown tool: {name}")
    try:
        result = handler(args)
        return _result_response(req_id, result)
    except Exception as e:
        traceback.print_exc(file=sys.stderr)
        return _result_response(req_id, _tool_result(f"Unhandled error: {e}", is_error=True))


def _dispatch(request: dict[str, Any]) -> dict[str, Any] | None:
    req_id = request.get("id")
    method = request.get("method")
    params = request.get("params", {})

    # Notifications have no id and require no response.
    if method == "notifications/initialized":
        return None

    if method == "initialize":
        return _handle_initialize(req_id)
    if method == "tools/list":
        return _handle_tools_list(req_id)
    if method == "tools/call":
        return _handle_tools_call(req_id, params)

    return _error_response(req_id, -32601, f"Method not found: {method}")


def run_mcp_server() -> None:
    """Run the MCP stdio server until stdin closes."""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as e:
            _send(_error_response(None, -32700, f"Parse error: {e}"))
            continue
        response = _dispatch(request)
        if response is not None:
            _send(response)
