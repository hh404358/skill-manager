r"""Command-line entry point for Skill Manager.

Examples:
    python -m skill_manager list-agents
    python -m skill_manager skill "C:\Users\admin\.trae-cn\skills\skill-manager"
    python -m skill_manager diff <left> <right>
    python -m skill_manager sync <source> <target> [--dry-run]
    python -m skill_manager serve [--port PORT]
    python -m skill_manager mcp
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


def cmd_diff(args: argparse.Namespace) -> int:
    left = safe_path(args.left)
    right = safe_path(args.right)
    result = diff_directories(left, right)
    print(json.dumps(result, ensure_ascii=False, indent=2))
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
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_delete(args: argparse.Namespace) -> int:
    target = safe_path(args.target)
    result = delete_files(target, args.files, dry_run=args.dry_run)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_list_agents(_args: argparse.Namespace) -> int:
    print(json.dumps(discover_agents(), ensure_ascii=False, indent=2))
    return 0


def cmd_skill(args: argparse.Namespace) -> int:
    skill_path = safe_path(args.path)
    print(json.dumps(get_skill_detail(skill_path), ensure_ascii=False, indent=2))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    run_server_forever(args.port)
    return 0


def cmd_mcp(_args: argparse.Namespace) -> int:
    run_mcp_server()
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

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
