"""Centralized skill registry management ported from skill-manager.py.

This module manages the ~/.agents/skills/ storage, ~/.agents/config.json
agent definitions, and ~/.agents/skill-registry.json assignments.

Operations include init, sync, assign/unassign, duplicate detection,
content-conflict resolution, and agent/skill lifecycle management.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from skill_manager.core import (
    build_skill_info,
    format_size,
    hash_file,
    safe_path,
    walk_directory,
)

HOME = Path.home()
AGENTS_DIR = HOME / ".agents"
SKILLS_DIR = AGENTS_DIR / "skills"
SHARED_DIR = SKILLS_DIR
AGENT_SPECIFIC_DIR = SKILLS_DIR / "_agents"
CONFIG_FILE = AGENTS_DIR / "config.json"
REGISTRY_FILE = AGENTS_DIR / "skill-registry.json"
JUNCTION_MARKER = ".skill-manager-junction"

DEFAULT_AGENTS: dict[str, dict[str, Any]] = {
    "codex": {
        "display_name": "OpenAI Codex",
        "skill_dirs": ["~/.codex/skills"],
        "format": "directory",
        "enabled": True,
    },
    "claude-code": {
        "display_name": "Claude Code",
        "skill_dirs": ["~/.claude/skills"],
        "format": "directory",
        "enabled": True,
    },
    "hermes": {
        "display_name": "Hermes",
        "skill_dirs": ["~/.hermes/skills"],
        "format": "directory",
        "enabled": True,
    },
    "trae": {
        "display_name": "Trae IDE",
        "skill_dirs": ["~/.trae-cn/skills"],
        "format": "directory",
        "enabled": True,
    },
    "workbuddy": {
        "display_name": "WorkBuddy",
        "skill_dirs": ["~/.workbuddy/skills-marketplace/skills"],
        "format": "directory",
        "enabled": True,
    },
    "openclaw": {
        "display_name": "OpenClaw",
        "skill_dirs": ["~/.openclaw/skills"],
        "format": "directory",
        "enabled": False,
    },
    "opencode": {
        "display_name": "OpenCode",
        "skill_dirs": ["~/.config/opencode/skills"],
        "format": "directory",
        "enabled": False,
    },
}

KNOWN_AGENT_NAMES: dict[str, str] = {
    "codex": "OpenAI Codex",
    "claude": "Claude Code",
    "claude-code": "Claude Code",
    "hermes": "Hermes",
    "trae": "Trae IDE",
    "trae-cn": "Trae IDE",
    "workbuddy": "WorkBuddy",
    "openclaw": "OpenClaw",
    "opencode": "OpenCode",
    "cursor": "Cursor",
    "augment": "Augment",
    "aider-desk": "Aider Desk",
    "continue": "Continue",
    "forge": "Forge",
    "kilocode": "KiloCode",
    "kiro": "Kiro",
    "roo": "Roo Code",
    "junie": "Junie",
    "vibe": "Vibe",
    "qwen": "Qwen",
    "bob": "Bob",
    "factory": "Factory",
    "mux": "Mux",
    "neovate": "Neovate",
    "pochi": "Pochi",
    "qoder": "Qoder",
    "codebuddy": "CodeBuddy",
    "codemaker": "CodeMaker",
    "codestudio": "CodeStudio",
    "commandcode": "CommandCode",
    "codeartsdoer": "CodeArts Doer",
    "iflow": "iFlow",
    "zencoder": "Zencoder",
    "rovodev": "RovoDev",
    "openhands": "OpenHands",
    "mcpjam": "MCPJam",
    "kode": "Kode",
    "adal": "ADAL",
}


def _expand_path(p: str) -> Path:
    """Expand ~ and environment variables in a path string."""
    return Path(os.path.expanduser(os.path.expandvars(p)))


def is_junction(path: Path) -> bool:
    """Check if a path is a Windows junction point or symlink."""
    if not path.exists():
        return False
    try:
        return path.is_symlink() or path.is_junction()
    except AttributeError:
        if sys.platform == "win32":
            try:
                result = subprocess.run(
                    ["fsutil", "reparsepoint", "query", str(path)],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                return result.returncode == 0
            except Exception:
                return False
        return path.is_symlink()


def create_junction(link_path: Path, target_path: Path) -> bool:
    """Create a Windows directory junction (mklink /J) or symlink on Unix."""
    if not target_path.exists():
        return False

    if link_path.exists():
        if is_junction(link_path):
            try:
                current_target = link_path.resolve()
                if current_target == target_path.resolve():
                    return True
            except Exception:
                pass
            try:
                link_path.rmdir()
            except Exception:
                return False
        else:
            return False

    link_path.parent.mkdir(parents=True, exist_ok=True)

    if sys.platform == "win32":
        try:
            result = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link_path), str(target_path)],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode == 0:
                marker = link_path / JUNCTION_MARKER
                try:
                    marker.write_text(f"target={target_path}\n", encoding="utf-8")
                except Exception:
                    pass
                return True
            return False
        except Exception:
            return False
    else:
        try:
            link_path.symlink_to(target_path, target_is_directory=True)
            return True
        except Exception:
            return False


def remove_junction(link_path: Path) -> bool:
    """Remove a junction without deleting the target directory."""
    if not link_path.exists() and not is_junction(link_path):
        return True
    if is_junction(link_path):
        try:
            link_path.rmdir()
            return True
        except Exception:
            return False
    return False


def find_skill_dirs(base_dir: Path) -> list[str]:
    """Find all skill directory names under base_dir (contains SKILL.md)."""
    skills: list[str] = []
    if not base_dir.exists():
        return skills
    for entry in sorted(base_dir.iterdir()):
        if entry.is_dir() and not entry.name.startswith("."):
            if (entry / "SKILL.md").exists():
                skills.append(entry.name)
    return skills


def get_skill_size(skill_path: Path) -> int:
    """Calculate total size of a skill directory in bytes."""
    total = 0
    if not skill_path.exists():
        return 0
    for root, _dirs, files in os.walk(skill_path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def load_config() -> dict[str, Any]:
    """Load agent configuration."""
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"agents": DEFAULT_AGENTS.copy()}


def save_config(config: dict[str, Any]) -> None:
    """Save agent configuration."""
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)


def load_registry() -> dict[str, Any]:
    """Load skill registry."""
    if REGISTRY_FILE.exists():
        with open(REGISTRY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"version": 1, "skills": {}}


def save_registry(registry: dict[str, Any]) -> None:
    """Save skill registry."""
    REGISTRY_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(REGISTRY_FILE, "w", encoding="utf-8") as f:
        json.dump(registry, f, indent=2, ensure_ascii=False)


def detect_agents() -> list[dict[str, Any]]:
    """Scan HOME for .xx directories containing skills with SKILL.md."""
    config = load_config()
    existing_dirs = set()
    for agent_cfg in config.get("agents", {}).values():
        for d in agent_cfg.get("skill_dirs", []):
            existing_dirs.add(str(_expand_path(d)).lower())

    detected: list[dict[str, Any]] = []
    try:
        for entry in HOME.iterdir():
            if not entry.is_dir() or not entry.name.startswith("."):
                continue
            if entry.name in (".", "..", ".agents"):
                continue
            skills_dir = entry / "skills"
            if not skills_dir.is_dir():
                continue
            has_skill_md = any(
                (sub.is_dir() and (sub / "SKILL.md").exists())
                for sub in skills_dir.iterdir()
                if sub.is_dir() and not sub.name.startswith(".")
            )
            if has_skill_md:
                agent_name = entry.name.lstrip(".")
                display_name = KNOWN_AGENT_NAMES.get(agent_name, agent_name.title())
                skill_dir_path = f"~/{entry.name}/skills"
                is_new = str(_expand_path(skill_dir_path)).lower() not in existing_dirs
                detected.append({
                    "name": agent_name,
                    "display_name": display_name,
                    "skill_dirs": [skill_dir_path],
                    "dir_path": str(entry),
                    "is_new": is_new,
                })
    except PermissionError:
        pass
    return detected


def _get_skills_for_agent(agent_name: str, registry: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Get all skills that should be synced to a specific agent."""
    skills: list[tuple[str, dict[str, Any]]] = []
    for skill_key, skill_info in registry.get("skills", {}).items():
        assigned = skill_info.get("assigned_agents", [])
        if "*" in assigned or agent_name in assigned:
            skill_name = skill_key.split("/")[-1] if "/" in skill_key else skill_key
            skills.append((skill_name, skill_info))
    return sorted(skills, key=lambda x: x[0])


def _cleanup_stale_junctions(skill_dir: Path, active_skills: list[tuple[str, dict[str, Any]]]) -> list[str]:
    """Remove junctions that are no longer in the registry."""
    active_names = {name for name, _ in active_skills}
    removed: list[str] = []
    if not skill_dir.exists():
        return removed
    for entry in skill_dir.iterdir():
        if entry.is_dir() and is_junction(entry):
            skill_name = entry.name
            if skill_name not in active_names:
                marker = entry / JUNCTION_MARKER
                if marker.exists():
                    if remove_junction(entry):
                        removed.append(skill_name)
    return removed


def _remove_readonly(_func: Any, path: str, _excinfo: Any) -> None:
    """Error handler for shutil.rmtree to handle read-only files."""
    os.chmod(path, 0o777)


def _dir_content_hash(dir_path: Path) -> str:
    """Compute a fast fingerprint of a directory for comparison."""
    h = hashlib.sha256()
    file_count = 0
    skill_md = dir_path / "SKILL.md"
    if skill_md.exists():
        try:
            h.update(skill_md.read_bytes())
            file_count += 1
        except OSError:
            pass
    for root, _dirs, files in os.walk(dir_path):
        for f in sorted(files):
            fp = os.path.join(root, f)
            rel = os.path.relpath(fp, dir_path)
            try:
                size = os.path.getsize(fp)
            except OSError:
                size = -1
            h.update(f"{rel}:{size}\n".encode("utf-8"))
            file_count += 1
    return f"{file_count}:{h.hexdigest()[:16]}"


def _get_skill_summary(skill_path: Path) -> dict[str, Any]:
    """Get summary info for a skill directory."""
    size = get_skill_size(skill_path)
    file_count = 0
    skill_md_preview = ""
    for root, _dirs, files in os.walk(skill_path):
        for _f in files:
            file_count += 1
    skill_md = skill_path / "SKILL.md"
    if skill_md.exists():
        try:
            text = skill_md.read_text(encoding="utf-8")
            lines = [l.strip() for l in text.splitlines() if l.strip()]
            if lines:
                skill_md_preview = lines[0][:80]
        except Exception:
            pass
    return {
        "path": str(skill_path),
        "size": size,
        "size_human": format_size(size),
        "file_count": file_count,
        "content_hash": _dir_content_hash(skill_path),
        "skill_md_preview": skill_md_preview,
        "is_junction": is_junction(skill_path),
    }


def init_registry() -> dict[str, Any]:
    """Initialize directory structure and migrate existing skills."""
    SKILLS_DIR.mkdir(parents=True, exist_ok=True)
    AGENT_SPECIFIC_DIR.mkdir(parents=True, exist_ok=True)

    config = load_config()
    created_config = False
    if not CONFIG_FILE.exists():
        config = {"agents": DEFAULT_AGENTS.copy()}
        save_config(config)
        created_config = True

    registry = load_registry()
    existing_skills = find_skill_dirs(SKILLS_DIR)
    existing_skills = [s for s in existing_skills if s != "_agents"]

    new_count = 0
    for skill_name in existing_skills:
        if skill_name not in registry["skills"]:
            skill_path = SKILLS_DIR / skill_name
            size = get_skill_size(skill_path)
            registry["skills"][skill_name] = {
                "scope": "shared",
                "assigned_agents": ["*"],
                "source_path": f"skills/{skill_name}",
                "size": size,
                "size_human": format_size(size),
            }
            new_count += 1

    if AGENT_SPECIFIC_DIR.exists():
        for agent_dir in AGENT_SPECIFIC_DIR.iterdir():
            if agent_dir.is_dir() and not agent_dir.name.startswith("."):
                agent_name = agent_dir.name
                agent_skills = find_skill_dirs(agent_dir)
                for skill_name in agent_skills:
                    full_name = f"{agent_name}/{skill_name}"
                    if full_name not in registry["skills"]:
                        skill_path = agent_dir / skill_name
                        size = get_skill_size(skill_path)
                        registry["skills"][full_name] = {
                            "scope": "agent",
                            "assigned_agents": [agent_name],
                            "source_path": f"skills/_agents/{agent_name}/{skill_name}",
                            "size": size,
                            "size_human": format_size(size),
                        }
                        new_count += 1

    save_registry(registry)

    agent_dirs: list[dict[str, Any]] = []
    for agent_name, agent_config in config.get("agents", {}).items():
        if not agent_config.get("enabled", True):
            continue
        for skill_dir_str in agent_config.get("skill_dirs", []):
            skill_dir = _expand_path(skill_dir_str)
            if skill_dir.exists():
                agent_dirs.append({"agent": agent_name, "path": skill_dir_str, "exists": True})
            else:
                agent_dirs.append({"agent": agent_name, "path": skill_dir_str, "exists": False})

    return {
        "ok": True,
        "created_config": created_config,
        "shared_dir": str(SKILLS_DIR),
        "agent_specific_dir": str(AGENT_SPECIFIC_DIR),
        "new_skills": new_count,
        "total_skills": len(registry["skills"]),
        "agent_dirs": agent_dirs,
    }


def sync_skills(agent_name: str | None = None) -> dict[str, Any]:
    """Sync skills to agent directories via junctions."""
    config = load_config()
    registry = load_registry()

    target_agents: list[str] = []
    if agent_name:
        if agent_name not in config.get("agents", {}):
            return {"error": f"Unknown agent: {agent_name}"}
        target_agents = [agent_name]
    else:
        target_agents = [
            name for name, cfg in config.get("agents", {}).items()
            if cfg.get("enabled", True)
        ]

    total_created = 0
    total_skipped = 0
    total_errors = 0
    details: list[dict[str, Any]] = []
    cleaned: dict[str, list[str]] = {}

    for ag_name in target_agents:
        agent_config = config["agents"][ag_name]
        for skill_dir_str in agent_config.get("skill_dirs", []):
            skill_dir = _expand_path(skill_dir_str)
            skill_dir.mkdir(parents=True, exist_ok=True)

            skills_to_sync = _get_skills_for_agent(ag_name, registry)
            for skill_name, skill_info in skills_to_sync:
                try:
                    source_path = safe_path(AGENTS_DIR / skill_info["source_path"])
                except ValueError as e:
                    total_errors += 1
                    details.append({"skill": skill_name, "agent": ag_name, "status": "error", "message": str(e)})
                    continue
                link_path = skill_dir / skill_name

                if create_junction(link_path, source_path):
                    total_created += 1
                    details.append({"skill": skill_name, "agent": ag_name, "status": "created"})
                elif link_path.exists():
                    total_skipped += 1
                    details.append({"skill": skill_name, "agent": ag_name, "status": "skipped"})
                else:
                    total_errors += 1
                    details.append({"skill": skill_name, "agent": ag_name, "status": "error"})

            removed = _cleanup_stale_junctions(skill_dir, skills_to_sync)
            if removed:
                cleaned[ag_name] = removed

    return {
        "ok": True,
        "agents": target_agents,
        "created": total_created,
        "skipped": total_skipped,
        "errors": total_errors,
        "cleaned": cleaned,
        "details": details,
    }


def list_registry() -> dict[str, Any]:
    """List all skills and their assignments from the registry."""
    registry = load_registry()
    shared_skills: list[tuple[str, dict[str, Any]]] = []
    agent_skills: dict[str, list[tuple[str, dict[str, Any]]]] = {}

    for skill_key, skill_info in registry.get("skills", {}).items():
        scope = skill_info.get("scope", "shared")
        if scope == "shared":
            shared_skills.append((skill_key, skill_info))
        else:
            agent_name = skill_key.split("/")[0] if "/" in skill_key else "unknown"
            agent_skills.setdefault(agent_name, []).append((skill_key, skill_info))

    total_shared_size = sum(s.get("size", 0) for _, s in shared_skills)
    total_agent_size = sum(s.get("size", 0) for v in agent_skills.values() for _, s in v)

    return {
        "shared": [{"name": k, **v} for k, v in sorted(shared_skills, key=lambda x: x[0])],
        "agent_specific": {
            k: [{"name": name, **info} for name, info in sorted(v, key=lambda x: x[0])]
            for k, v in sorted(agent_skills.items())
        },
        "total": len(shared_skills) + sum(len(v) for v in agent_skills.values()),
        "shared_total_size": total_shared_size,
        "shared_total_size_human": format_size(total_shared_size),
        "agent_total_size": total_agent_size,
        "agent_total_size_human": format_size(total_agent_size),
    }


def _resolve_skill_key(skill_name: str, registry: dict[str, Any]) -> str | None:
    """Resolve a skill name (or suffix) to a registry key."""
    if skill_name in registry["skills"]:
        return skill_name
    for key in registry["skills"]:
        if key.split("/")[-1] == skill_name:
            return key
    return None


def assign_skill(skill_name: str, agent_name: str) -> dict[str, Any]:
    """Assign a skill to a specific agent."""
    registry = load_registry()
    config = load_config()

    if agent_name not in config.get("agents", {}):
        return {"error": f"Unknown agent: {agent_name}"}

    key = _resolve_skill_key(skill_name, registry)
    if key is None:
        return {"error": f"Skill not found: {skill_name}"}

    skill_info = registry["skills"][key]
    assigned = skill_info.get("assigned_agents", [])

    if agent_name in assigned:
        return {"ok": True, "message": "Already assigned", "assigned_to": assigned}

    if "*" in assigned:
        all_agents = [name for name, cfg in config.get("agents", {}).items() if cfg.get("enabled", True)]
        assigned = all_agents

    assigned.append(agent_name)
    skill_info["assigned_agents"] = assigned

    enabled_count = sum(1 for cfg in config.get("agents", {}).values() if cfg.get("enabled", True))
    if skill_info.get("scope") == "shared" and len(assigned) < enabled_count:
        skill_info["scope"] = "partial"

    save_registry(registry)
    return {"ok": True, "skill": key, "assigned_to": assigned}


def unassign_skill(skill_name: str, agent_name: str) -> dict[str, Any]:
    """Remove a skill from a specific agent."""
    registry = load_registry()
    config = load_config()

    key = _resolve_skill_key(skill_name, registry)
    if key is None:
        return {"error": f"Skill not found: {skill_name}"}

    skill_info = registry["skills"][key]
    assigned = skill_info.get("assigned_agents", [])

    if "*" in assigned:
        return {"error": "Cannot unassign from shared skill. Use assign first to make explicit."}

    if agent_name not in assigned:
        return {"ok": True, "message": "Not assigned", "assigned_to": assigned}

    assigned.remove(agent_name)
    skill_info["assigned_agents"] = assigned
    save_registry(registry)

    if agent_name in config.get("agents", {}):
        for skill_dir_str in config["agents"][agent_name].get("skill_dirs", []):
            skill_dir = _expand_path(skill_dir_str)
            junction_path = skill_dir / key.split("/")[-1]
            if is_junction(junction_path):
                remove_junction(junction_path)

    return {"ok": True, "skill": key, "assigned_to": assigned}


def add_skill(skill_name: str, scope: str = "shared", agent: str = "", skill_md_content: str = "") -> dict[str, Any]:
    """Add a new skill to centralized storage."""
    if scope == "agent" and not agent:
        return {"error": "Agent is required when scope is 'agent'"}

    if scope == "shared":
        target_dir = SHARED_DIR / skill_name
    else:
        target_dir = AGENT_SPECIFIC_DIR / agent / skill_name

    if target_dir.exists():
        return {"error": f"Skill already exists: {target_dir}"}

    target_dir.mkdir(parents=True, exist_ok=True)
    if not skill_md_content.strip():
        skill_md_content = f'---\nname: "{skill_name}"\ndescription: "TODO"\n---\n\n# {skill_name}\n'
    (target_dir / "SKILL.md").write_text(skill_md_content, encoding="utf-8")

    registry = load_registry()
    skill_key = f"{agent}/{skill_name}" if scope == "agent" else skill_name
    size = get_skill_size(target_dir)
    registry["skills"][skill_key] = {
        "scope": scope,
        "assigned_agents": [agent] if scope == "agent" else ["*"],
        "source_path": f"skills/_agents/{agent}/{skill_name}" if scope == "agent" else f"skills/{skill_name}",
        "size": size,
        "size_human": format_size(size),
    }
    save_registry(registry)
    return {"ok": True, "skill": skill_key, "path": str(target_dir)}


def import_skill(source: str, name: str = "", scope: str = "shared", agent: str = "") -> dict[str, Any]:
    """Import an existing skill from a directory or ZIP file."""
    source_path = Path(source)
    if not source_path.exists():
        return {"error": f"Source does not exist: {source}"}

    extracted_dir: Path | None = None
    if source_path.suffix.lower() == ".zip":
        try:
            tmp_dir = Path(tempfile.mkdtemp(prefix="skill-import-"))
            with zipfile.ZipFile(str(source_path), "r") as zf:
                zf.extractall(str(tmp_dir))
            if (tmp_dir / "SKILL.md").exists():
                source_path = tmp_dir
                extracted_dir = tmp_dir
            else:
                for entry in tmp_dir.iterdir():
                    if entry.is_dir() and (entry / "SKILL.md").exists():
                        source_path = entry
                        extracted_dir = tmp_dir
                        break
                else:
                    shutil.rmtree(str(tmp_dir), ignore_errors=True)
                    return {"error": "ZIP does not contain a valid skill (no SKILL.md found)"}
        except zipfile.BadZipFile:
            return {"error": "Invalid ZIP file"}
        except Exception as e:
            return {"error": f"Failed to extract ZIP: {e}"}
    elif not (source_path / "SKILL.md").exists():
        return {"error": "Not a valid skill directory (no SKILL.md)"}

    if scope == "agent" and not agent:
        return {"error": "Agent is required when scope is 'agent'"}

    skill_name = name or source_path.name
    if scope == "shared":
        target_dir = SHARED_DIR / skill_name
    else:
        target_dir = AGENT_SPECIFIC_DIR / agent / skill_name

    if target_dir.exists():
        return {"error": f"Skill already exists in centralized storage: {target_dir}"}

    shutil.copytree(str(source_path), str(target_dir))
    size = get_skill_size(target_dir)

    registry = load_registry()
    skill_key = f"{agent}/{skill_name}" if scope == "agent" else skill_name
    registry["skills"][skill_key] = {
        "scope": scope,
        "assigned_agents": [agent] if scope == "agent" else ["*"],
        "source_path": f"skills/_agents/{agent}/{skill_name}" if scope == "agent" else f"skills/{skill_name}",
        "size": size,
        "size_human": format_size(size),
        "imported_from": str(source_path),
    }
    save_registry(registry)

    if extracted_dir:
        shutil.rmtree(str(extracted_dir), ignore_errors=True)

    return {"ok": True, "skill": skill_key, "path": str(target_dir), "size": format_size(size)}


def remove_skill(skill_name: str) -> dict[str, Any]:
    """Remove a skill from centralized storage."""
    registry = load_registry()
    config = load_config()

    key = _resolve_skill_key(skill_name, registry)
    if key is None:
        return {"error": f"Skill not found: {skill_name}"}

    skill_info = registry["skills"][key]
    try:
        source_path = safe_path(AGENTS_DIR / skill_info["source_path"])
    except ValueError as e:
        return {"error": str(e)}

    if source_path.exists():
        shutil.rmtree(str(source_path), onerror=_remove_readonly)

    skill_dir_name = key.split("/")[-1]
    for agent_name, agent_config in config.get("agents", {}).items():
        for skill_dir_str in agent_config.get("skill_dirs", []):
            skill_dir = _expand_path(skill_dir_str)
            junction_path = skill_dir / skill_dir_name
            if is_junction(junction_path):
                remove_junction(junction_path)

    del registry["skills"][key]
    save_registry(registry)
    return {"ok": True, "removed": key}


def compute_status() -> dict[str, Any]:
    """Compute sync status for all agents."""
    config = load_config()
    registry = load_registry()
    result: dict[str, Any] = {}

    for agent_name, agent_config in config.get("agents", {}).items():
        if not agent_config.get("enabled", True):
            continue
        agent_result: dict[str, list[str]] = {"synced": [], "missing": [], "conflict": [], "extra": [], "native": []}

        for skill_dir_str in agent_config.get("skill_dirs", []):
            skill_dir = _expand_path(skill_dir_str)
            if not skill_dir.exists():
                continue

            expected = _get_skills_for_agent(agent_name, registry)
            expected_names = {name for name, _ in expected}

            actual_junctions: set[str] = set()
            actual_real: set[str] = set()
            for entry in skill_dir.iterdir():
                if entry.is_dir() and not entry.name.startswith("."):
                    if (entry / "SKILL.md").exists() or is_junction(entry):
                        if is_junction(entry):
                            actual_junctions.add(entry.name)
                        else:
                            actual_real.add(entry.name)

            agent_result["synced"] = sorted(expected_names & actual_junctions)
            agent_result["missing"] = sorted(expected_names - actual_junctions - actual_real)
            agent_result["conflict"] = sorted(expected_names & actual_real)
            agent_result["extra"] = sorted(actual_junctions - expected_names)
            agent_result["native"] = sorted(actual_real - expected_names)

        result[agent_name] = agent_result
    return result


def compute_dedup() -> dict[str, Any]:
    """Find duplicate skills across agent directories."""
    config = load_config()
    agent_skills: dict[str, dict[str, Path]] = {}

    for agent_name, agent_config in config.get("agents", {}).items():
        if not agent_config.get("enabled", True):
            continue
        agent_skills[agent_name] = {}
        for skill_dir_str in agent_config.get("skill_dirs", []):
            skill_dir = _expand_path(skill_dir_str)
            if not skill_dir.exists():
                continue
            for entry in skill_dir.iterdir():
                if entry.is_dir() and (entry / "SKILL.md").exists():
                    if is_junction(entry):
                        continue
                    agent_skills[agent_name][entry.name] = entry

    skill_locations: dict[str, list[dict[str, Any]]] = {}
    for agent_name, skills in agent_skills.items():
        for skill_name, skill_path in skills.items():
            skill_locations.setdefault(skill_name, []).append({"agent": agent_name, "path": str(skill_path)})

    duplicates: dict[str, dict[str, Any]] = {}
    total_savings = 0
    for skill_name, locs in skill_locations.items():
        if len(locs) > 1:
            ref_path = Path(locs[0]["path"])
            ref_size = get_skill_size(ref_path) if ref_path.exists() else 0
            locs[0]["size"] = format_size(ref_size)
            savings = ref_size * (len(locs) - 1)
            total_savings += savings
            duplicates[skill_name] = {"locations": locs, "savings": format_size(savings)}

    return {
        "duplicates": duplicates,
        "count": len(duplicates),
        "potential_savings": format_size(total_savings),
    }


def compute_conflicts() -> dict[str, Any]:
    """Get conflict details (real dirs that block junction creation)."""
    status = compute_status()
    conflicts: dict[str, list[str]] = {}
    for agent_name, agent_status in status.items():
        if agent_status["conflict"]:
            conflicts[agent_name] = agent_status["conflict"]
    return {"conflicts": conflicts, "total": sum(len(v) for v in conflicts.values())}


def compute_content_conflicts() -> dict[str, Any]:
    """Find skills with same name but different content across agents."""
    config = load_config()
    agent_skills: dict[str, dict[str, dict[str, Any]]] = {}

    for agent_name, agent_config in config.get("agents", {}).items():
        if not agent_config.get("enabled", True):
            continue
        agent_skills[agent_name] = {}
        for skill_dir_str in agent_config.get("skill_dirs", []):
            skill_dir = _expand_path(skill_dir_str)
            if not skill_dir.exists():
                continue
            for entry in skill_dir.iterdir():
                if entry.is_dir() and not entry.name.startswith("."):
                    if (entry / "SKILL.md").exists():
                        agent_skills[agent_name][entry.name] = _get_skill_summary(entry)

    skill_groups: dict[str, list[dict[str, Any]]] = {}
    for agent_name, skills in agent_skills.items():
        for skill_name, summary in skills.items():
            skill_groups.setdefault(skill_name, []).append({"agent": agent_name, **summary})

    content_conflicts: dict[str, Any] = {}
    for skill_name, versions in skill_groups.items():
        if len(versions) < 2:
            continue
        hashes = set(v["content_hash"] for v in versions)
        if len(hashes) < 2:
            continue
        content_conflicts[skill_name] = versions

    return {"conflicts": content_conflicts, "total": len(content_conflicts)}


def resolve_conflict(skill_name: str, agent_name: str) -> dict[str, Any]:
    """Replace a real directory with a junction (resolve conflict)."""
    if not skill_name or not agent_name:
        return {"error": "Both skill and agent are required"}

    config = load_config()
    registry = load_registry()

    if agent_name not in config.get("agents", {}):
        return {"error": f"Unknown agent: {agent_name}"}

    skill_key = _resolve_skill_key(skill_name, registry)
    if skill_key is None:
        return {"error": f"Skill not found: {skill_name}"}

    skill_info = registry["skills"][skill_key]
    try:
        source_path = safe_path(AGENTS_DIR / skill_info["source_path"])
    except ValueError as e:
        return {"error": str(e)}

    if not source_path.exists():
        return {"error": f"Centralized skill source not found: {source_path}. Run sync first."}

    for skill_dir_str in config["agents"][agent_name].get("skill_dirs", []):
        skill_dir = _expand_path(skill_dir_str)
        real_dir = skill_dir / skill_name.split("/")[-1]
        if real_dir.exists() and not is_junction(real_dir):
            backup_dir = skill_dir / f".{skill_name.split('/')[-1]}.backup"
            try:
                real_dir.rename(backup_dir)
            except Exception as e:
                return {"error": f"Failed to backup {real_dir}: {e}"}

            if create_junction(real_dir, source_path):
                try:
                    shutil.rmtree(str(backup_dir), onerror=_remove_readonly)
                except Exception:
                    pass
                return {"ok": True, "message": f"Replaced {skill_name} in {agent_name} with junction"}
            else:
                try:
                    backup_dir.rename(real_dir)
                except Exception:
                    pass
                return {"error": f"Failed to create junction for {skill_name}. Original directory restored."}

    return {"error": f"No conflict found for {skill_name} in {agent_name}"}


def resolve_content_conflict(skill_name: str, source_agent: str) -> dict[str, Any]:
    """Resolve a content conflict by choosing one agent's version as canonical."""
    if not skill_name or not source_agent:
        return {"error": "Both skill_name and source_agent are required"}

    config = load_config()
    registry = load_registry()

    if source_agent not in config.get("agents", {}):
        return {"error": f"Unknown agent: {source_agent}"}

    source_skill_path: Path | None = None
    for skill_dir_str in config["agents"][source_agent].get("skill_dirs", []):
        skill_dir = _expand_path(skill_dir_str)
        candidate = skill_dir / skill_name
        if candidate.exists() and (candidate / "SKILL.md").exists():
            if is_junction(candidate):
                try:
                    resolved = candidate.resolve()
                    if resolved.exists() and (resolved / "SKILL.md").exists():
                        source_skill_path = resolved
                    else:
                        continue
                except Exception:
                    continue
            else:
                source_skill_path = candidate
            break

    if not source_skill_path:
        return {"error": f"Skill '{skill_name}' not found in agent '{source_agent}' (or junction target is broken)"}

    central_path = SKILLS_DIR / skill_name
    if source_skill_path.resolve() != central_path.resolve():
        if central_path.exists():
            try:
                shutil.rmtree(str(central_path), onerror=_remove_readonly)
            except Exception as e:
                return {"error": f"Failed to remove existing central skill: {e}"}
        try:
            shutil.copytree(str(source_skill_path), str(central_path))
        except Exception as e:
            return {"error": f"Failed to copy skill to centralized storage: {e}"}

    results: dict[str, list[str]] = {"replaced": [], "skipped": [], "errors": []}
    for agent_name, agent_config in config.get("agents", {}).items():
        if not agent_config.get("enabled", True):
            continue
        for skill_dir_str in agent_config.get("skill_dirs", []):
            skill_dir = _expand_path(skill_dir_str)
            real_dir = skill_dir / skill_name
            if not real_dir.exists():
                continue
            if is_junction(real_dir):
                try:
                    if real_dir.resolve() == central_path.resolve():
                        results["skipped"].append(f"{agent_name} (already correct junction)")
                    else:
                        real_dir.rmdir()
                        if create_junction(real_dir, central_path):
                            results["replaced"].append(f"{agent_name} (junction updated)")
                        else:
                            results["errors"].append(f"{agent_name} (failed to update junction)")
                except Exception as e:
                    results["errors"].append(f"{agent_name} (junction check error: {e})")
                continue

            try:
                shutil.rmtree(str(real_dir), onerror=_remove_readonly)
            except Exception as e:
                results["errors"].append(f"{agent_name} (remove failed: {e})")
                continue

            if create_junction(real_dir, central_path):
                results["replaced"].append(agent_name)
            else:
                results["errors"].append(f"{agent_name} (junction creation failed after removal)")

    skill_key = skill_name
    if skill_key not in registry["skills"]:
        for k in registry["skills"]:
            if k.split("/")[-1] == skill_name:
                skill_key = k
                break
        else:
            skill_key = skill_name

    registry["skills"][skill_key] = {
        "scope": "shared",
        "assigned_agents": ["*"],
        "source_path": f"skills/{skill_name}",
        "size": get_skill_size(central_path),
        "size_human": format_size(get_skill_size(central_path)),
    }
    save_registry(registry)

    return {
        "ok": True,
        "message": f"Unified '{skill_name}' using {source_agent}'s version.",
        "results": results,
    }


def add_agent(agent_name: str, display_name: str = "", skill_dirs: list[str] | None = None, enabled: bool = True) -> dict[str, Any]:
    """Add an agent to config."""
    if not agent_name:
        return {"error": "Agent name is required"}
    if not skill_dirs:
        return {"error": "At least one skill_dir is required"}

    config = load_config()
    if agent_name in config.get("agents", {}):
        return {"error": f"Agent '{agent_name}' already exists in config"}

    if "agents" not in config:
        config["agents"] = {}

    config["agents"][agent_name] = {
        "display_name": display_name or agent_name.title(),
        "skill_dirs": skill_dirs,
        "format": "directory",
        "enabled": enabled,
    }
    save_config(config)
    return {"ok": True, "message": f"Added agent '{agent_name}'"}


def remove_agent(agent_name: str) -> dict[str, Any]:
    """Remove an agent from config."""
    if not agent_name:
        return {"error": "Agent name is required"}

    config = load_config()
    if agent_name not in config.get("agents", {}):
        return {"error": f"Agent '{agent_name}' not found in config"}

    del config["agents"][agent_name]
    save_config(config)
    return {"ok": True, "message": f"Removed agent '{agent_name}'"}


def compute_conflict_diff(skill_name: str) -> dict[str, Any]:
    """Compute file-level diff between conflicting versions of a skill.

    Returns per-agent file lists and text diffs for changed files.
    """
    config = load_config()
    versions: list[dict[str, Any]] = []

    for agent_name, agent_config in config.get("agents", {}).items():
        if not agent_config.get("enabled", True):
            continue
        for skill_dir_str in agent_config.get("skill_dirs", []):
            skill_dir = _expand_path(skill_dir_str)
            candidate = skill_dir / skill_name
            if candidate.exists() and (candidate / "SKILL.md").exists():
                if not is_junction(candidate):
                    versions.append({"agent": agent_name, "path": str(candidate)})

    if len(versions) < 2:
        return {"skill": skill_name, "versions": versions, "diffs": {}, "error": "Need at least 2 real directories to diff"}

    # Compare first version against each other version
    from skill_manager.core import diff_directories, text_diff, safe_path as core_safe_path

    base = Path(versions[0]["path"])
    diffs: dict[str, Any] = {}
    for v in versions[1:]:
        other = Path(v["path"])
        try:
            d = diff_directories(base, other)
            different_paths = [item["path"] for item in d["different"]]
            d["text_diffs"] = {rel: text_diff(base, other, rel) for rel in different_paths[:30]}
            diffs[f"{versions[0]['agent']}_vs_{v['agent']}"] = d
        except Exception as e:
            diffs[f"{versions[0]['agent']}_vs_{v['agent']}"] = {"error": str(e)}

    return {"skill": skill_name, "versions": versions, "diffs": diffs}


def skill_overview() -> dict[str, Any]:
    """Get overview of all skills across all agents with sync status.

    Returns grouped skill info showing which agents have each skill,
    whether it's a real dir or junction, content hash, and size.
    Also identifies skills needing sync and content conflicts.
    """
    config = load_config()

    # Collect skills per agent (lightweight - only what the UI needs)
    agent_skills: dict[str, dict[str, dict[str, Any]]] = {}
    for agent_name, agent_config in config.get("agents", {}).items():
        if not agent_config.get("enabled", True):
            continue
        agent_skills[agent_name] = {}
        for skill_dir_str in agent_config.get("skill_dirs", []):
            skill_dir = _expand_path(skill_dir_str)
            if not skill_dir.exists():
                continue
            for entry in skill_dir.iterdir():
                if entry.is_dir() and not entry.name.startswith("."):
                    if (entry / "SKILL.md").exists() or is_junction(entry):
                        is_junc = is_junction(entry)
                        agent_skills[agent_name][entry.name] = {
                            "agent": agent_name,
                            "skill_name": entry.name,
                            "is_junction": is_junc,
                            "size_human": format_size(get_skill_size(entry)) if not is_junc else "",
                            "content_hash": _dir_content_hash(entry) if not is_junc else "",
                        }

    # Group by skill name
    skill_groups: dict[str, list[dict[str, Any]]] = {}
    for agent_name, skills in agent_skills.items():
        for skill_name, summary in skills.items():
            skill_groups.setdefault(skill_name, []).append(summary)

    # Central skills
    central_skills = find_skill_dirs(SKILLS_DIR)
    central_skills = [s for s in central_skills if s != "_agents" and not s.startswith(".")]

    # Categorize
    needs_sync: list[str] = []
    has_conflicts: list[str] = []
    synced: list[str] = []
    only_in_agents: list[str] = []

    for skill_name, versions in skill_groups.items():
        in_central = skill_name in central_skills
        hashes = set(v["content_hash"] for v in versions if not v["is_junction"] and v["content_hash"])
        real_dirs = [v for v in versions if not v["is_junction"]]
        all_junctions = all(v["is_junction"] for v in versions)

        if len(hashes) > 1:
            has_conflicts.append(skill_name)
        elif in_central and all_junctions:
            synced.append(skill_name)
        elif in_central and real_dirs:
            needs_sync.append(skill_name)
        elif not in_central:
            only_in_agents.append(skill_name)
        else:
            synced.append(skill_name)

    return {
        "skills": skill_groups,
        "central_skills": central_skills,
        "needs_sync": needs_sync,
        "has_conflicts": has_conflicts,
        "synced": synced,
        "only_in_agents": only_in_agents,
        "total": len(skill_groups),
    }


def sync_skill_to_central(skill_name: str, source_agent: str = "") -> dict[str, Any]:
    """Sync a skill to centralized .agents/skills/ and create junctions for all agents.

    If source_agent is provided, copy that agent's version to .agents/skills/.
    If not, use the existing .agents/skills/ version.
    Then replace all real dirs with junctions pointing to .agents/skills/<skill>.
    """
    config = load_config()
    registry = load_registry()
    central_path = SKILLS_DIR / skill_name

    # Step 1: Ensure skill exists in centralized storage
    if not central_path.exists() or not (central_path / "SKILL.md").exists():
        if not source_agent:
            return {"error": f"Skill '{skill_name}' not in centralized storage and no source_agent specified"}

        # Find source skill in agent directory
        source_skill_path = None
        if source_agent in config.get("agents", {}):
            for skill_dir_str in config["agents"][source_agent].get("skill_dirs", []):
                skill_dir = _expand_path(skill_dir_str)
                candidate = skill_dir / skill_name
                if candidate.exists() and (candidate / "SKILL.md").exists():
                    if is_junction(candidate):
                        try:
                            resolved = candidate.resolve()
                            if resolved.exists() and (resolved / "SKILL.md").exists():
                                source_skill_path = resolved
                        except Exception:
                            continue
                    else:
                        source_skill_path = candidate
                    break

        if not source_skill_path:
            return {"error": f"Skill '{skill_name}' not found in agent '{source_agent}'"}

        # Copy to centralized storage
        if central_path.exists():
            shutil.rmtree(str(central_path), onerror=_remove_readonly)
        try:
            shutil.copytree(str(source_skill_path), str(central_path))
        except Exception as e:
            return {"error": f"Failed to copy skill to centralized storage: {e}"}

    # Step 2: Replace real dirs with junctions for all agents
    results: dict[str, list[str]] = {"replaced": [], "created": [], "skipped": [], "errors": []}
    for agent_name, agent_config in config.get("agents", {}).items():
        if not agent_config.get("enabled", True):
            continue
        for skill_dir_str in agent_config.get("skill_dirs", []):
            skill_dir = _expand_path(skill_dir_str)
            real_dir = skill_dir / skill_name

            if is_junction(real_dir):
                try:
                    if real_dir.resolve() == central_path.resolve():
                        results["skipped"].append(agent_name)
                    else:
                        real_dir.rmdir()
                        if create_junction(real_dir, central_path):
                            results["replaced"].append(agent_name)
                        else:
                            results["errors"].append(agent_name)
                except Exception as e:
                    results["errors"].append(f"{agent_name} ({e})")
                continue

            if real_dir.exists():
                # Real directory - replace with junction
                try:
                    shutil.rmtree(str(real_dir), onerror=_remove_readonly)
                except Exception as e:
                    results["errors"].append(f"{agent_name} (remove failed: {e})")
                    continue

                if create_junction(real_dir, central_path):
                    results["replaced"].append(agent_name)
                else:
                    results["errors"].append(f"{agent_name} (junction creation failed)")
                continue

            # Doesn't exist - create junction
            if create_junction(real_dir, central_path):
                results["created"].append(agent_name)
            else:
                results["errors"].append(f"{agent_name} (junction creation failed)")

    # Step 3: Update registry
    skill_key = skill_name
    if skill_key not in registry["skills"]:
        for k in registry["skills"]:
            if k.split("/")[-1] == skill_name:
                skill_key = k
                break
        else:
            skill_key = skill_name

    registry["skills"][skill_key] = {
        "scope": "shared",
        "assigned_agents": ["*"],
        "source_path": f"skills/{skill_name}",
        "size": get_skill_size(central_path),
        "size_human": format_size(get_skill_size(central_path)),
    }
    save_registry(registry)

    return {
        "ok": True,
        "skill": skill_name,
        "central_path": str(central_path),
        "results": results,
    }


def refresh_registry() -> dict[str, Any]:
    """Rescan disk and update registry with new/missing skills."""
    registry = load_registry()
    existing_in_dir = find_skill_dirs(SKILLS_DIR)
    existing_in_dir = [s for s in existing_in_dir if s != "_agents" and not s.startswith(".")]

    added = 0
    for skill_name in existing_in_dir:
        if skill_name not in registry["skills"]:
            skill_path = SKILLS_DIR / skill_name
            size = get_skill_size(skill_path)
            registry["skills"][skill_name] = {
                "scope": "shared",
                "assigned_agents": ["*"],
                "source_path": f"skills/{skill_name}",
                "size": size,
                "size_human": format_size(size),
            }
            added += 1

    if AGENT_SPECIFIC_DIR.exists():
        for agent_dir in AGENT_SPECIFIC_DIR.iterdir():
            if agent_dir.is_dir() and not agent_dir.name.startswith("."):
                for skill_name in find_skill_dirs(agent_dir):
                    full_name = f"{agent_dir.name}/{skill_name}"
                    if full_name not in registry["skills"]:
                        skill_path = agent_dir / skill_name
                        size = get_skill_size(skill_path)
                        registry["skills"][full_name] = {
                            "scope": "agent",
                            "assigned_agents": [agent_dir.name],
                            "source_path": f"skills/_agents/{agent_dir.name}/{skill_name}",
                            "size": size,
                            "size_human": format_size(size),
                        }
                        added += 1

    save_registry(registry)
    return {"ok": True, "added": added, "total": len(registry["skills"])}
