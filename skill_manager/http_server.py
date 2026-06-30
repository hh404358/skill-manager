"""HTTP server + web UI for Skill Manager.

Serves the single-page frontend and exposes REST endpoints consumed by it.
All heavy lifting is delegated to ``skill_manager.core`` and
``skill_manager.registry``.
"""

from __future__ import annotations

import http.server
import json
import os
import re
import socketserver
import threading
import urllib.parse
from pathlib import Path
from typing import Any

from skill_manager.core import (
    delete_files,
    diff_directories,
    discover_agents,
    get_skill_detail,
    parse_multipart,
    read_file_content,
    safe_path,
    save_uploaded_file,
    sync_directories,
    text_diff,
)
from skill_manager import registry as reg
from skill_manager.mcp_engine import (
    delete_mcp_from_target,
    diff_mcps,
    discover_agent_mcps,
    parse_mcp,
    sync_mcp_to_target,
)
from skill_manager.session_engine import (
    discover_agent_sessions,
    discover_all_sessions,
    get_session_files,
)

MAX_UPLOAD_BYTES = 50 * 1024 * 1024


def json_response(handler: http.server.BaseHTTPRequestHandler, data: Any, status: int = 200) -> None:
    body = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def static_response(handler: http.server.BaseHTTPRequestHandler, body: bytes, content_type: str) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _read_json(handler: http.server.BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length", 0))
    if not length:
        return {}
    return json.loads(handler.rfile.read(length).decode("utf-8"))


class SkillManagerHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        pass

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path == "/" or path == "/index.html":
            index_path = Path(__file__).parent.parent / "assets" / "index.html"
            if index_path.exists():
                static_response(self, index_path.read_bytes(), "text/html; charset=utf-8")
            else:
                json_response(self, {"error": "index.html not found"}, 404)
            return

        if path == "/api/agents":
            json_response(self, discover_agents())
            return

        if path == "/api/skill":
            try:
                skill_path = safe_path(query["path"][0])
            except (KeyError, IndexError, ValueError) as e:
                json_response(self, {"error": str(e)}, 400)
                return
            if not skill_path.is_dir():
                json_response(self, {"error": f"Not a directory: {skill_path}"}, 400)
                return
            json_response(self, get_skill_detail(skill_path))
            return

        if path == "/api/file":
            try:
                file_path = safe_path(query["path"][0])
            except (KeyError, IndexError, ValueError) as e:
                json_response(self, {"error": str(e)}, 400)
                return
            json_response(self, read_file_content(file_path))
            return

        if path == "/api/diff":
            try:
                left = safe_path(query["left"][0])
                right = safe_path(query["right"][0])
            except (KeyError, IndexError, ValueError) as e:
                json_response(self, {"error": str(e)}, 400)
                return
            result = diff_directories(left, right)
            different_paths = [item["path"] for item in result["different"]]
            result["diffs"] = {rel: text_diff(left, right, rel) for rel in different_paths[:50]}
            json_response(self, result)
            return

        # Registry endpoints
        if path == "/api/registry":
            json_response(self, reg.list_registry())
            return

        if path == "/api/config":
            json_response(self, reg.load_config())
            return

        if path == "/api/detect-agents":
            json_response(self, {"detected": reg.detect_agents(), "total": len(reg.detect_agents())})
            return

        if path == "/api/status":
            json_response(self, reg.compute_status())
            return

        if path == "/api/dedup":
            json_response(self, reg.compute_dedup())
            return

        if path == "/api/conflicts":
            json_response(self, reg.compute_conflicts())
            return

        if path == "/api/content-conflicts":
            json_response(self, reg.compute_content_conflicts())
            return

        if path == "/api/skill-overview":
            json_response(self, reg.skill_overview())
            return

        if path == "/api/conflict-diff":
            try:
                skill_name = query["skill"][0]
            except (KeyError, IndexError):
                json_response(self, {"error": "Missing skill parameter"}, 400)
                return
            json_response(self, reg.compute_conflict_diff(skill_name))
            return

        if path.startswith("/api/registry/skill/"):
            skill_name = urllib.parse.unquote(path[len("/api/registry/skill/"):])
            r = reg.load_registry()
            key = reg._resolve_skill_key(skill_name, r)
            if key is None:
                json_response(self, {"error": "Skill not found"}, 404)
                return
            json_response(self, {"name": key, **r["skills"][key]})
            return

        # Agent Manager: MCP endpoints
        if path == "/api/mcp/agents":
            from pathlib import Path as _Path
            home = _Path.home()
            result = []
            for name in discover_agents():
                agent_root = home / name["name"]
                manifest = discover_agent_mcps(agent_root)
                if manifest:
                    result.append(manifest.to_dict())
            json_response(self, result)
            return

        if path == "/api/mcp/diff":
            try:
                left_name = query["left"][0]
                right_name = query["right"][0]
            except (KeyError, IndexError) as e:
                json_response(self, {"error": str(e)}, 400)
                return
            from pathlib import Path as _Path
            home = _Path.home()
            left_manifest = discover_agent_mcps(home / left_name)
            right_manifest = discover_agent_mcps(home / right_name)
            if not left_manifest or not right_manifest:
                json_response(self, {"error": "One or both agents have no MCP config"}, 400)
                return
            json_response(self, diff_mcps(left_manifest, right_manifest).to_dict())
            return

        # Agent Manager: Session endpoints
        if path == "/api/sessions":
            from pathlib import Path as _Path
            home = _Path.home()
            results = []
            for name in discover_agents():
                agent_root = home / name["name"]
                col = discover_agent_sessions(agent_root, name["name"])
                if col and col.total_count > 0:
                    results.append(col.to_dict())
            json_response(self, results)
            return

        if path == "/api/sessions/files":
            try:
                session_dir = safe_path(query["dir"][0])
            except (KeyError, IndexError, ValueError) as e:
                json_response(self, {"error": str(e)}, 400)
                return
            json_response(self, get_session_files(session_dir))
            return

        json_response(self, {"error": "Not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/sync":
            length = int(self.headers.get("Content-Length", 0))
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                source = safe_path(payload["source"])
                target = safe_path(payload["target"])
                dry_run = bool(payload.get("dry_run", False))
            except (json.JSONDecodeError, KeyError, ValueError) as e:
                json_response(self, {"error": str(e)}, 400)
                return
            json_response(self, sync_directories(source, target, dry_run=dry_run))
            return

        if path == "/api/delete":
            length = int(self.headers.get("Content-Length", 0))
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                target = safe_path(payload["target"])
                files = list(payload.get("files", []))
                dry_run = bool(payload.get("dry_run", False))
            except (json.JSONDecodeError, KeyError, ValueError) as e:
                json_response(self, {"error": str(e)}, 400)
                return
            json_response(self, delete_files(target, files, dry_run=dry_run))
            return

        if path == "/api/upload":
            self._handle_upload()
            return

        # Registry POST endpoints
        if path == "/api/init":
            json_response(self, reg.init_registry())
            return

        if path == "/api/refresh-registry":
            json_response(self, reg.refresh_registry())
            return

        if path == "/api/sync-registry":
            payload = _read_json(self)
            json_response(self, reg.sync_skills(payload.get("agent")))
            return

        if path == "/api/assign":
            payload = _read_json(self)
            json_response(self, reg.assign_skill(payload.get("skill", ""), payload.get("agent", "")))
            return

        if path == "/api/unassign":
            payload = _read_json(self)
            json_response(self, reg.unassign_skill(payload.get("skill", ""), payload.get("agent", "")))
            return

        if path == "/api/add-skill":
            payload = _read_json(self)
            json_response(self, reg.add_skill(
                payload.get("name", ""),
                scope=payload.get("scope", "shared"),
                agent=payload.get("agent", ""),
                skill_md_content=payload.get("skill_md_content", ""),
            ))
            return

        if path == "/api/import-skill":
            payload = _read_json(self)
            json_response(self, reg.import_skill(
                payload.get("source", ""),
                name=payload.get("name", ""),
                scope=payload.get("scope", "shared"),
                agent=payload.get("agent", ""),
            ))
            return

        if path.startswith("/api/remove-skill/"):
            skill_name = urllib.parse.unquote(path[len("/api/remove-skill/"):])
            json_response(self, reg.remove_skill(skill_name))
            return

        if path == "/api/resolve-conflict":
            payload = _read_json(self)
            json_response(self, reg.resolve_conflict(payload.get("skill", ""), payload.get("agent", "")))
            return

        if path == "/api/resolve-content-conflict":
            payload = _read_json(self)
            json_response(self, reg.resolve_content_conflict(payload.get("skill_name", ""), payload.get("source_agent", "")))
            return

        if path == "/api/sync-skill-to-central":
            payload = _read_json(self)
            json_response(self, reg.sync_skill_to_central(payload.get("skill_name", ""), payload.get("source_agent", "")))
            return

        if path == "/api/add-agent":
            payload = _read_json(self)
            json_response(self, reg.add_agent(
                payload.get("name", ""),
                display_name=payload.get("display_name", ""),
                skill_dirs=payload.get("skill_dirs", []),
                enabled=payload.get("enabled", True),
            ))
            return

        if path == "/api/remove-agent":
            payload = _read_json(self)
            json_response(self, reg.remove_agent(payload.get("agent_name", "")))
            return

        # Agent Manager: MCP sync/delete
        if path == "/api/mcp/sync":
            payload = _read_json(self)
            try:
                source_agent = payload["source_agent"]
                target_agent = payload["target_agent"]
                server_names = payload.get("server_names", [])
                dry_run = payload.get("dry_run", False)
            except KeyError as e:
                json_response(self, {"error": f"Missing field: {e}"}, 400)
                return
            from pathlib import Path as _Path
            home = _Path.home()
            source_manifest = discover_agent_mcps(home / source_agent)
            if not source_manifest:
                json_response(self, {"error": "Source agent has no MCP config"}, 400)
                return
            target_root = home / target_agent
            json_response(self, sync_mcp_to_target(source_manifest, target_root, server_names, dry_run=dry_run))
            return

        if path == "/api/mcp/delete":
            payload = _read_json(self)
            try:
                target_agent = payload["target_agent"]
                server_names = payload.get("server_names", [])
                dry_run = payload.get("dry_run", False)
            except KeyError as e:
                json_response(self, {"error": f"Missing field: {e}"}, 400)
                return
            from pathlib import Path as _Path
            home = _Path.home()
            target_root = home / target_agent
            json_response(self, delete_mcp_from_target(target_root, server_names, dry_run=dry_run))
            return

        json_response(self, {"error": "Not found"}, 404)

    def _handle_upload(self) -> None:
        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            json_response(self, {"error": "Expected multipart/form-data"}, 400)
            return

        boundary_match = re.search(r'boundary=([^;]+)', content_type)
        if not boundary_match:
            json_response(self, {"error": "Missing multipart boundary"}, 400)
            return
        boundary = boundary_match.group(1).strip('"').encode("utf-8")

        length = int(self.headers.get("Content-Length", 0))
        if length > MAX_UPLOAD_BYTES:
            json_response(self, {"error": f"Upload too large (max {MAX_UPLOAD_BYTES} bytes)"}, 413)
            return

        body = self.rfile.read(length)
        parts = parse_multipart(body, boundary)

        target_dir_str = None
        files_to_save = []
        for part in parts:
            if part["filename"] is not None:
                files_to_save.append(part)
            elif part["name"] == "target_dir":
                try:
                    target_dir_str = part["data"].decode("utf-8")
                except UnicodeDecodeError:
                    pass

        if not target_dir_str:
            json_response(self, {"error": "Missing target_dir field"}, 400)
            return
        if not files_to_save:
            json_response(self, {"error": "No files in upload"}, 400)
            return

        try:
            target_dir = safe_path(target_dir_str)
        except ValueError as e:
            json_response(self, {"error": str(e)}, 400)
            return

        if not target_dir.is_dir():
            json_response(self, {"error": f"Target is not a directory: {target_dir}"}, 400)
            return

        results = []
        saved_count = 0
        for part in files_to_save:
            res = save_uploaded_file(target_dir, part["filename"], part["data"])
            results.append(res)
            if res.get("saved"):
                saved_count += 1

        json_response(self, {
            "target_dir": str(target_dir),
            "uploaded": results,
            "saved_count": saved_count,
            "total_count": len(files_to_save),
        })

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()


def run_server(port: int = 0) -> tuple[socketserver.TCPServer, str]:
    """Start the HTTP server in a background thread and return (httpd, url)."""
    httpd = socketserver.TCPServer(("127.0.0.1", port), SkillManagerHandler)
    actual_port = httpd.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, url


def run_server_forever(port: int = 0) -> None:
    """Run the HTTP server in the foreground (CLI mode)."""
    httpd, url = run_server(port)
    print(f"Skill Manager server running at {url}")
    print("Press Ctrl+C to stop.")
    try:
        while True:
            threading.Event().wait(1)
    except KeyboardInterrupt:
        print("\nShutting down.")
        httpd.shutdown()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    run_server_forever(args.port)
