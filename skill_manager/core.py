"""Core logic for Skill Manager: diff, sync, inspect, upload, and delete skill files.

All operations are read-only where stated and enforce that paths stay within the
user home directory. This module is intentionally dependency-free (Python 3
standard library only) so it can be reused by the HTTP server, the MCP server,
and any future CLI.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
from pathlib import Path
from typing import Any

USER_HOME = Path.home()
# ── Auto-discovered: all dirs in HOME matching ^\.[a-z] with a skills/ subdir ──
def _auto_discover_agents() -> list[str]:
    """Scan HOME for all directories matching ^\\.[a-z] that have a skills/ subdir."""
    import re as _re
    names: list[str] = []
    try:
        for entry in sorted(USER_HOME.iterdir()):
            if not entry.is_dir():
                continue
            if not _re.match(r'^\.[a-z]', entry.name):
                continue
            if (entry / "skills").is_dir():
                names.append(entry.name)
    except OSError:
        pass
    return names

# Cache auto-discovered agents at import time
AGENT_NAMES = _auto_discover_agents()
IGNORE_NAMES = {"__pycache__", ".venv", "node_modules", ".git", ".DS_Store"}

# Max file size (bytes) for inline content preview / text diff.
MAX_PREVIEW_BYTES = 200_000
# Max total upload size per request (50 MB).
MAX_UPLOAD_BYTES = 50 * 1024 * 1024


def safe_path(p: str | Path) -> Path:
    """Resolve and enforce the path stays within the user home directory."""
    target = Path(p).resolve()
    # On Windows, Path.home() may not match if the path uses a different casing;
    # compare using os.path.normcase.
    if not os.path.normcase(str(target)).startswith(os.path.normcase(str(USER_HOME))):
        raise ValueError(f"Path outside user home: {target}")
    return target


def hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def format_size(num: int) -> str:
    """Human-readable file size."""
    if num < 1024:
        return f"{num} B"
    if num < 1024 * 1024:
        return f"{num / 1024:.1f} KB"
    if num < 1024 * 1024 * 1024:
        return f"{num / (1024 * 1024):.1f} MB"
    return f"{num / (1024 * 1024 * 1024):.2f} GB"


def is_text_file(path: Path) -> bool:
    """Heuristic: detect text files by extension or content sniff."""
    text_exts = {
        ".md", ".txt", ".py", ".js", ".ts", ".tsx", ".jsx", ".json",
        ".yaml", ".yml", ".toml", ".ini", ".cfg", ".html", ".css",
        ".sh", ".bat", ".ps1", ".rs", ".go", ".java", ".c", ".cpp",
        ".h", ".hpp", ".rb", ".php", ".swift", ".kt", ".scala",
        ".sql", ".xml", ".svg", ".gitignore", ".env",
    }
    if path.suffix.lower() in text_exts:
        return True
    if path.name.lower() in {".gitignore", ".env", "license", "readme"}:
        return True
    try:
        with open(path, "rb") as f:
            chunk = f.read(1024)
        return b"\x00" not in chunk
    except OSError:
        return False


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Parse YAML-like frontmatter from SKILL.md. Returns (meta, body)."""
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    raw_meta = parts[1].strip()
    body = parts[2].lstrip("\n")
    meta: dict[str, str] = {}
    for line in raw_meta.splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip().strip('"').strip("'")
    return meta, body


def walk_directory(dir_path: Path) -> dict[str, str]:
    """Return {relative_posix_path: sha256} for all files under dir_path."""
    result: dict[str, str] = {}
    if not dir_path.exists():
        return result
    for root, dirs, files in os.walk(dir_path):
        dirs[:] = [d for d in dirs if d not in IGNORE_NAMES]
        for name in files:
            full = Path(root) / name
            if name in IGNORE_NAMES:
                continue
            rel = full.relative_to(dir_path).as_posix()
            try:
                result[rel] = hash_file(full)
            except OSError:
                pass
    return result


def diff_directories(left: Path, right: Path) -> dict[str, Any]:
    """Compare two directories. Returns metadata plus per-file status with sizes."""
    left_files = walk_directory(left)
    right_files = walk_directory(right)
    only_left = sorted(set(left_files) - set(right_files))
    only_right = sorted(set(right_files) - set(left_files))
    different = sorted(
        [rel for rel in set(left_files) & set(right_files) if left_files[rel] != right_files[rel]]
    )
    identical = sorted(
        [rel for rel in set(left_files) & set(right_files) if left_files[rel] == right_files[rel]]
    )

    def file_meta(base: Path, rel: str) -> dict[str, Any]:
        full = base / rel
        size = file_size(full)
        return {
            "path": rel,
            "size": size,
            "size_human": format_size(size),
            "is_text": is_text_file(full),
        }

    return {
        "left": str(left),
        "right": str(right),
        "only_left": [file_meta(left, rel) for rel in only_left],
        "only_right": [file_meta(right, rel) for rel in only_right],
        "different": [
            {
                "path": rel,
                "left_size": file_size(left / rel),
                "right_size": file_size(right / rel),
                "left_size_human": format_size(file_size(left / rel)),
                "right_size_human": format_size(file_size(right / rel)),
                "is_text": is_text_file(left / rel) and is_text_file(right / rel),
            }
            for rel in different
        ],
        "identical_count": len(identical),
        "identical": not only_left and not only_right and not different,
    }


def text_diff(left_path: Path, right_path: Path, rel: str) -> list[str]:
    """Return a unified diff for a single file pair."""
    try:
        left_text = left_path.joinpath(rel).read_text(encoding="utf-8").splitlines()
        right_text = right_path.joinpath(rel).read_text(encoding="utf-8").splitlines()
    except (UnicodeDecodeError, OSError):
        return [f"Binary or unreadable file: {rel}"]
    return list(
        __import__("difflib").unified_diff(
            right_text,
            left_text,
            fromfile=f"{right_path}/{rel}",
            tofile=f"{left_path}/{rel}",
            lineterm="",
        )
    )


def sync_directories(source: Path, target: Path, dry_run: bool = False) -> dict[str, Any]:
    """Copy missing or changed files from source to target; never delete."""
    diff = diff_directories(source, target)
    copied: list[str] = []
    updated: list[str] = []
    failed: list[str] = []

    only_left_paths = [item["path"] for item in diff["only_left"]]
    different_paths = [item["path"] for item in diff["different"]]

    for rel in only_left_paths + different_paths:
        src_file = source / rel
        dst_file = target / rel
        try:
            if not dry_run:
                dst_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, dst_file)
            if rel in only_left_paths:
                copied.append(rel)
            else:
                updated.append(rel)
        except OSError as e:
            failed.append(f"{rel}: {e}")

    return {
        "dry_run": dry_run,
        "source": str(source),
        "target": str(target),
        "copied": copied,
        "updated": updated,
        "failed": failed,
    }


def _sanitize_filename(filename: str) -> str | None:
    """Reject paths containing separators or parent traversal. Return basename."""
    normalized = filename.replace("\\", "/")
    if "/" in normalized or normalized in (".", "..") or ".." in normalized.split("/"):
        return None
    return os.path.basename(normalized)


def delete_files(target: Path, files: list[str], dry_run: bool = False) -> dict[str, Any]:
    """Delete specified files under target directory. Returns operation result.

    Each path in ``files`` is treated as relative to ``target``. Absolute paths,
    parent traversal, and paths outside ``target`` are rejected. The function
    refuses to delete directories.
    """
    deleted: list[str] = []
    failed: list[str] = []
    skipped: list[str] = []

    for rel in files:
        safe_name = _sanitize_filename(rel)
        if not safe_name:
            failed.append(f"{rel}: invalid filename")
            continue
        target_file = target / safe_name
        # Ensure the resolved path stays inside target.
        try:
            resolved = target_file.resolve()
            target_resolved = target.resolve()
            if not os.path.normcase(str(resolved)).startswith(os.path.normcase(str(target_resolved))):
                failed.append(f"{rel}: path escape detected")
                continue
        except OSError as e:
            failed.append(f"{rel}: path resolution failed ({e})")
            continue

        if not target_file.exists():
            skipped.append(rel)
            continue
        if target_file.is_dir():
            failed.append(f"{rel}: refusing to delete directory")
            continue
        try:
            if not dry_run:
                target_file.unlink()
            deleted.append(rel)
        except OSError as e:
            failed.append(f"{rel}: {e}")

    return {
        "dry_run": dry_run,
        "target": str(target),
        "deleted": deleted,
        "skipped": skipped,
        "failed": failed,
    }


def discover_agents() -> list[dict[str, Any]]:
    """Find agent roots and their skill directories + MCP + session metadata.

    Returns list of agent dicts with:
      name, path, display_name, skills, has_mcp, has_sessions
    """
    from skill_manager.mcp_engine import discover_agent_mcps  # local import to avoid circular
    from skill_manager.session_engine import discover_agent_sessions  # local import

    agents = []
    for name in AGENT_NAMES:
        agent_root = USER_HOME / name
        skills_root = agent_root / "skills"
        if not skills_root.is_dir():
            continue

        # ── Skills ──
        skills = []
        for entry in sorted(skills_root.iterdir()):
            if entry.is_dir() and not entry.name.startswith("."):
                junction = entry / ".skill-manager-junction"
                target = None
                if junction.exists():
                    try:
                        target = junction.read_text(encoding="utf-8").strip().split("=")[-1]
                    except OSError:
                        pass
                skill_info = build_skill_info(entry)
                skill_info["junction_target"] = target
                skills.append(skill_info)

        # ── MCPs ──
        mcp_manifest = discover_agent_mcps(agent_root)
        has_mcp = mcp_manifest is not None
        mcp_summary = mcp_manifest.to_dict() if mcp_manifest else None

        # ── Sessions ──
        session_collection = discover_agent_sessions(agent_root, name)
        has_sessions = session_collection is not None and session_collection.total_count > 0
        session_summary = session_collection.to_dict() if session_collection else None

        # ── Capabilities ──
        capabilities = []
        if skills:
            capabilities.append("skills")
        if has_mcp:
            capabilities.append("mcp")
        if has_sessions:
            capabilities.append("sessions")

        agent_entry = {
            "name": name,
            "display_name": name.lstrip(".").replace("-", " ").title(),
            "path": str(skills_root),
            "root": str(agent_root),
            "skills": skills,
            "skill_count": len(skills),
            "capabilities": capabilities,
            "has_mcp": has_mcp,
            "has_sessions": has_sessions,
        }
        if mcp_summary:
            agent_entry["mcps"] = mcp_summary
        if session_summary:
            agent_entry["sessions"] = session_summary

        agents.append(agent_entry)
    return agents


def build_skill_info(skill_dir: Path) -> dict[str, Any]:
    """Build summary info for a skill directory (no file contents)."""
    skill_md = skill_dir / "SKILL.md"
    name = skill_dir.name
    description = ""
    if skill_md.exists():
        try:
            text = skill_md.read_text(encoding="utf-8")
            meta, _ = parse_frontmatter(text)
            name = meta.get("name", name)
            description = meta.get("description", "")
        except OSError:
            pass

    file_count = 0
    total_size = 0
    for root, dirs, files in os.walk(skill_dir):
        dirs[:] = [d for d in dirs if d not in IGNORE_NAMES]
        for fname in files:
            if fname in IGNORE_NAMES:
                continue
            file_count += 1
            try:
                total_size += Path(root, fname).stat().st_size
            except OSError:
                pass

    return {
        "name": name,
        "dir_name": skill_dir.name,
        "path": str(skill_dir),
        "description": description,
        "file_count": file_count,
        "total_size": total_size,
        "total_size_human": format_size(total_size),
        "has_skill_md": skill_md.exists(),
    }


def get_skill_detail(skill_dir: Path) -> dict[str, Any]:
    """Return full detail for a skill: info + file tree + SKILL.md content."""
    info = build_skill_info(skill_dir)

    files: list[dict[str, Any]] = []
    for root, dirs, file_names in os.walk(skill_dir):
        dirs[:] = [d for d in dirs if d not in IGNORE_NAMES]
        for fname in sorted(file_names):
            if fname in IGNORE_NAMES:
                continue
            full = Path(root) / fname
            rel = full.relative_to(skill_dir).as_posix()
            size = file_size(full)
            files.append({
                "path": rel,
                "name": fname,
                "size": size,
                "size_human": format_size(size),
                "is_text": is_text_file(full),
                "ext": full.suffix.lower(),
            })
    files.sort(key=lambda x: x["path"])

    skill_md_content = ""
    skill_md_path = skill_dir / "SKILL.md"
    if skill_md_path.exists():
        try:
            skill_md_content = skill_md_path.read_text(encoding="utf-8")
        except OSError:
            pass

    return {
        **info,
        "files": files,
        "skill_md": skill_md_content,
    }


def read_file_content(file_path: Path) -> dict[str, Any]:
    """Read a single file for preview. Returns content or binary flag."""
    if not file_path.exists() or not file_path.is_file():
        return {"error": "File not found", "path": str(file_path)}
    size = file_size(file_path)
    is_text = is_text_file(file_path)
    result: dict[str, Any] = {
        "path": str(file_path),
        "name": file_path.name,
        "size": size,
        "size_human": format_size(size),
        "is_text": is_text,
    }
    if not is_text:
        result["content"] = ""
        result["binary"] = True
        return result
    try:
        text = file_path.read_text(encoding="utf-8", errors="replace")
        if len(text.encode("utf-8")) > MAX_PREVIEW_BYTES:
            result["content"] = text[:MAX_PREVIEW_BYTES]
            result["truncated"] = True
            result["total_size"] = size
        else:
            result["content"] = text
            result["truncated"] = False
    except OSError as e:
        result["content"] = ""
        result["error"] = str(e)
    return result


def save_uploaded_file(target_dir: Path, filename: str, data: bytes) -> dict[str, Any]:
    """Save uploaded bytes to target_dir/filename. Creates parent dirs."""
    safe_name = _sanitize_filename(filename)
    if not safe_name or safe_name in IGNORE_NAMES:
        return {"filename": filename, "saved": False, "error": "Invalid filename"}
    if safe_name.startswith(".") and safe_name not in {".gitignore", ".env"}:
        return {"filename": filename, "saved": False, "error": "Hidden file rejected"}

    target_file = target_dir / safe_name
    try:
        resolved = target_file.resolve()
        if not os.path.normcase(str(resolved)).startswith(os.path.normcase(str(target_dir.resolve()))):
            return {"filename": filename, "saved": False, "error": "Path escape detected"}
    except OSError:
        return {"filename": filename, "saved": False, "error": "Path resolution failed"}

    try:
        target_file.parent.mkdir(parents=True, exist_ok=True)
        with open(target_file, "wb") as f:
            f.write(data)
        return {
            "filename": safe_name,
            "path": str(target_file),
            "size": len(data),
            "size_human": format_size(len(data)),
            "saved": True,
        }
    except OSError as e:
        return {"filename": safe_name, "saved": False, "error": str(e)}


def parse_multipart(body: bytes, boundary: bytes) -> list[dict[str, Any]]:
    """Parse multipart/form-data body. Returns list of {name, filename, data}."""
    parts = []
    if not boundary:
        return parts
    segments = body.split(b"--" + boundary)
    for seg in segments:
        if not seg or seg in (b"--", b"--\r\n", b"\r\n"):
            continue
        seg = seg.strip(b"\r\n")
        if not seg or seg.startswith(b"--"):
            continue
        try:
            header_blob, _, content = seg.partition(b"\r\n\r\n")
        except ValueError:
            continue
        headers = header_blob.decode("utf-8", errors="replace")
        name_match = re.search(r'name="([^"]+)"', headers)
        filename_match = re.search(r'filename="([^"]*)"', headers)
        if not name_match:
            continue
        if content.endswith(b"\r\n"):
            content = content[:-2]
        parts.append({
            "name": name_match.group(1),
            "filename": filename_match.group(1) if filename_match else None,
            "data": content,
        })
    return parts
