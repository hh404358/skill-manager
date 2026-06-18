"""HTTP server + web UI for Skill Manager.

Serves the single-page frontend and exposes REST endpoints consumed by it.
All heavy lifting is delegated to ``skill_manager.core``.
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
            result["diffs"] = {
                rel: text_diff(left, right, rel) for rel in different_paths[:50]
            }
            json_response(self, result)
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
