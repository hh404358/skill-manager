r"""Command-line entry point for Skill Manager.

Examples:
    python -m skill_manager list-agents
    python -m skill_manager skill "C:\Users\admin\.trae-cn\skills\skill-manager"
    python -m skill_manager diff <left> <right>
    python -m skill_manager sync <source> <target> [--dry-run]
    python -m skill_manager serve [--port PORT]
    python -m skill_manager mcp
    python -m skill_manager registry init
    python -m skill_manager registry sync [agent]
    python -m skill_manager registry list
    python -m skill_manager registry assign <skill> <agent>
    python -m skill_manager registry unassign <skill> <agent>
    python -m skill_manager registry status
    python -m skill_manager registry dedup
    python -m skill_manager registry conflicts
    python -m skill_manager registry content-conflicts
    python -m skill_manager registry resolve <skill_name> <source_agent>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from skill_manager.core import (
    delete_files,
    diff_directories,
    discover_agents,
    get_skill_detail,
    safe_path,
    sync_directories,
    text_diff,
)
from skill_manager.http_server import run_server_forever
from skill_manager.mcp_server import run_mcp_server
from skill_manager import registry as reg


def _print_json(data: object) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def cmd_diff(args: argparse.Namespace) -> int:
    left = safe_path(args.left)
    right = safe_path(args.right)
    result = diff_directories(left, right)
    _print_json(result)
    if args.show_text_diffs:
        different_paths = [item["path"] for item in result["different"]]
        for rel in different_paths:
            print(f"\n--- text diff: {rel} ---")
            for line in text_diff(left, right, rel):
                print(line)
    return 0 if result["identical"] else 1


def cmd_sync(args: argparse.Namespace) -> int:
    source = safe_path(args.source)
    target = safe_path(args.target)
    result = sync_directories(source, target, dry_run=args.dry_run)
    _print_json(result)
    return 0


def cmd_delete(args: argparse.Namespace) -> int:
    target = safe_path(args.target)
    result = delete_files(target, args.files, dry_run=args.dry_run)
    _print_json(result)
    return 0


def cmd_list_agents(_args: argparse.Namespace) -> int:
    _print_json(discover_agents())
    return 0


def cmd_skill(args: argparse.Namespace) -> int:
    skill_path = safe_path(args.path)
    _print_json(get_skill_detail(skill_path))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    run_server_forever(args.port)
    return 0


def cmd_mcp(_args: argparse.Namespace) -> int:
    run_mcp_server()
    return 0


# Registry CLI commands

def cmd_registry_init(_args: argparse.Namespace) -> int:
    _print_json(reg.init_registry())
    return 0


def cmd_registry_sync(args: argparse.Namespace) -> int:
    _print_json(reg.sync_skills(args.agent))
    return 0


def cmd_registry_list(_args: argparse.Namespace) -> int:
    _print_json(reg.list_registry())
    return 0


def cmd_registry_assign(args: argparse.Namespace) -> int:
    _print_json(reg.assign_skill(args.skill, args.agent))
    return 0


def cmd_registry_unassign(args: argparse.Namespace) -> int:
    _print_json(reg.unassign_skill(args.skill, args.agent))
    return 0


def cmd_registry_add_skill(args: argparse.Namespace) -> int:
    _print_json(reg.add_skill(
        args.name,
        scope=args.scope,
        agent=args.agent or "",
        skill_md_content=args.skill_md_content or "",
    ))
    return 0


def cmd_registry_import_skill(args: argparse.Namespace) -> int:
    _print_json(reg.import_skill(
        args.source,
        name=args.name or "",
        scope=args.scope,
        agent=args.agent or "",
    ))
    return 0


def cmd_registry_remove_skill(args: argparse.Namespace) -> int:
    _print_json(reg.remove_skill(args.name))
    return 0


def cmd_registry_status(_args: argparse.Namespace) -> int:
    _print_json(reg.compute_status())
    return 0


def cmd_registry_dedup(_args: argparse.Namespace) -> int:
    _print_json(reg.compute_dedup())
    return 0


def cmd_registry_conflicts(_args: argparse.Namespace) -> int:
    _print_json(reg.compute_conflicts())
    return 0


def cmd_registry_content_conflicts(_args: argparse.Namespace) -> int:
    _print_json(reg.compute_content_conflicts())
    return 0


def cmd_registry_resolve(args: argparse.Namespace) -> int:
    _print_json(reg.resolve_content_conflict(args.skill_name, args.source_agent))
    return 0


def cmd_registry_detect(_args: argparse.Namespace) -> int:
    _print_json({"detected": reg.detect_agents(), "total": len(reg.detect_agents())})
    return 0


def cmd_registry_add_agent(args: argparse.Namespace) -> int:
    _print_json(reg.add_agent(
        args.name,
        display_name=args.display_name or "",
        skill_dirs=args.skill_dirs,
        enabled=args.enabled,
    ))
    return 0


def cmd_registry_remove_agent(args: argparse.Namespace) -> int:
    _print_json(reg.remove_agent(args.name))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage agent skills across directories.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_diff = sub.add_parser("diff", help="Compare two skill directories.")
    p_diff.add_argument("left")
    p_diff.add_argument("right")
    p_diff.add_argument("--show-text-diffs", action="store_true")
    p_diff.set_defaults(func=cmd_diff)

    p_sync = sub.add_parser("sync", help="Copy missing/changed files from source to target.")
    p_sync.add_argument("source")
    p_sync.add_argument("target")
    p_sync.add_argument("--dry-run", action="store_true")
    p_sync.set_defaults(func=cmd_sync)

    p_delete = sub.add_parser("delete", help="Delete files from a skill directory.")
    p_delete.add_argument("target")
    p_delete.add_argument("files", nargs="+")
    p_delete.add_argument("--dry-run", action="store_true")
    p_delete.set_defaults(func=cmd_delete)

    p_list = sub.add_parser("list-agents", help="List discovered agents and skills.")
    p_list.set_defaults(func=cmd_list_agents)

    p_skill = sub.add_parser("skill", help="Show detail for a single skill directory.")
    p_skill.add_argument("path")
    p_skill.set_defaults(func=cmd_skill)

    p_serve = sub.add_parser("serve", help="Run the HTTP management UI.")
    p_serve.add_argument("--port", type=int, default=0)
    p_serve.set_defaults(func=cmd_serve)

    p_mcp = sub.add_parser("mcp", help="Run the MCP stdio server.")
    p_mcp.set_defaults(func=cmd_mcp)

    # Registry subcommand tree
    reg_parser = sub.add_parser("registry", help="Centralized skill registry management.")
    reg_sub = reg_parser.add_subparsers(dest="registry_command", required=True)

    p_reg_init = reg_sub.add_parser("init", help="Initialize registry and migrate skills.")
    p_reg_init.set_defaults(func=cmd_registry_init)

    p_reg_sync = reg_sub.add_parser("sync", help="Sync registry skills to agents via junctions.")
    p_reg_sync.add_argument("agent", nargs="?")
    p_reg_sync.set_defaults(func=cmd_registry_sync)

    p_reg_list = reg_sub.add_parser("list", help="List registry skills and assignments.")
    p_reg_list.set_defaults(func=cmd_registry_list)

    p_reg_assign = reg_sub.add_parser("assign", help="Assign a skill to an agent.")
    p_reg_assign.add_argument("skill")
    p_reg_assign.add_argument("agent")
    p_reg_assign.set_defaults(func=cmd_registry_assign)

    p_reg_unassign = reg_sub.add_parser("unassign", help="Unassign a skill from an agent.")
    p_reg_unassign.add_argument("skill")
    p_reg_unassign.add_argument("agent")
    p_reg_unassign.set_defaults(func=cmd_registry_unassign)

    p_reg_add = reg_sub.add_parser("add-skill", help="Create a new skill in centralized storage.")
    p_reg_add.add_argument("name")
    p_reg_add.add_argument("--scope", choices=["shared", "agent"], default="shared")
    p_reg_add.add_argument("--agent", help="Agent name if scope=agent")
    p_reg_add.add_argument("--skill-md-content", help="SKILL.md content")
    p_reg_add.set_defaults(func=cmd_registry_add_skill)

    p_reg_import = reg_sub.add_parser("import-skill", help="Import a skill directory/ZIP into centralized storage.")
    p_reg_import.add_argument("source")
    p_reg_import.add_argument("--name", help="Target skill name")
    p_reg_import.add_argument("--scope", choices=["shared", "agent"], default="shared")
    p_reg_import.add_argument("--agent", help="Agent name if scope=agent")
    p_reg_import.set_defaults(func=cmd_registry_import_skill)

    p_reg_remove = reg_sub.add_parser("remove-skill", help="Remove a skill from centralized storage.")
    p_reg_remove.add_argument("name")
    p_reg_remove.set_defaults(func=cmd_registry_remove_skill)

    p_reg_status = reg_sub.add_parser("status", help="Show agent sync status.")
    p_reg_status.set_defaults(func=cmd_registry_status)

    p_reg_dedup = reg_sub.add_parser("dedup", help="Find duplicate skills across agents.")
    p_reg_dedup.set_defaults(func=cmd_registry_dedup)

    p_reg_conflicts = reg_sub.add_parser("conflicts", help="List real-dir conflicts blocking junctions.")
    p_reg_conflicts.set_defaults(func=cmd_registry_conflicts)

    p_reg_content = reg_sub.add_parser("content-conflicts", help="Find same-name skills with different content.")
    p_reg_content.set_defaults(func=cmd_registry_content_conflicts)

    p_reg_resolve = reg_sub.add_parser("resolve", help="Unify a content conflict using one agent's version.")
    p_reg_resolve.add_argument("skill_name")
    p_reg_resolve.add_argument("source_agent")
    p_reg_resolve.set_defaults(func=cmd_registry_resolve)

    p_reg_detect = reg_sub.add_parser("detect", help="Scan HOME for agent skill directories.")
    p_reg_detect.set_defaults(func=cmd_registry_detect)

    p_reg_add_agent = reg_sub.add_parser("add-agent", help="Add an agent to config.")
    p_reg_add_agent.add_argument("name")
    p_reg_add_agent.add_argument("--display-name")
    p_reg_add_agent.add_argument("--skill-dirs", nargs="+", required=True)
    p_reg_add_agent.add_argument("--enabled", action="store_true", default=True)
    p_reg_add_agent.set_defaults(func=cmd_registry_add_agent)

    p_reg_remove_agent = reg_sub.add_parser("remove-agent", help="Remove an agent from config.")
    p_reg_remove_agent.add_argument("name")
    p_reg_remove_agent.set_defaults(func=cmd_registry_remove_agent)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
