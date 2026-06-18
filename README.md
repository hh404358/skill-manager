# Skill Manager

A dependency-free Python toolkit for inspecting, diffing, syncing, deleting, and uploading files across AI-agent skill directories.

It provides three interfaces that share the same core logic:

1. **Web UI** — single-page browser app for visual diff/merge/upload/delete.
2. **MCP Server** — stdio-based Model Context Protocol server exposing tools such as `skill_manager_diff_skills` and `skill_manager_sync_skills`.
3. **CLI** — direct command-line access to all operations.

## Features

- Browse all agent directories (`.agents`, `.trae`, `.trae-cn`, `.claude`, `.cursor`, `.codex`, …) and their skills.
- Inspect a skill: description parsed from `SKILL.md` frontmatter, file tree with sizes, and file previews.
- Compare two skills with per-file size deltas and inline unified diffs.
- Sync source → target: copies missing and changed files, never deletes target files unless explicitly requested.
- Delete selected files from a target skill directory (dry-run supported).
- Upload files via drag-and-drop in the web UI or base64-encoded via the MCP tool.
- All paths are restricted to the user home directory; path-escape attempts are rejected.

## Requirements

- Python 3.10+
- No third-party packages required.

## Quick start

```bash
# Clone or copy this project
cd skill-manager

# Run the web UI
python -m skill_manager serve --port 8742
# Open http://127.0.0.1:8742/

# Run the MCP server
python -m skill_manager mcp

# CLI examples
python -m skill_manager list-agents
python -m skill_manager skill "C:\Users\admin\.trae-cn\skills\skill-manager"
python -m skill_manager diff "C:\...\left" "C:\...\right"
python -m skill_manager sync "C:\...\source" "C:\...\target" --dry-run
python -m skill_manager delete "C:\...\target" old_file.txt --dry-run
```

## Project layout

```
skill-manager/
├── README.md                 # this file
├── SKILL.md                  # agent skill entry point
├── skill_manager/
│   ├── core.py               # diff, sync, delete, upload, inspect logic
│   ├── http_server.py        # web UI + REST API
│   ├── mcp_server.py         # MCP stdio server
│   └── __main__.py           # CLI entry point
├── assets/
│   └── index.html            # single-page frontend
├── tests/                    # unittest suite
└── docs/
    └── API.md                # HTTP / MCP API reference
```

## Using as an MCP server

Add the following to your MCP client configuration (e.g., Claude Code / Trae / Cline):

```json
{
  "mcpServers": {
    "skill-manager": {
      "command": "python",
      "args": ["-m", "skill_manager", "mcp"],
      "cwd": "C:\\Users\\admin\\.agents\\skill-manager"
    }
  }
}
```

Available tools:

| Tool | Purpose |
|---|---|
| `skill_manager_list_agents` | List agents and skills with summary info. |
| `skill_manager_get_skill_detail` | Inspect one skill's files and `SKILL.md`. |
| `skill_manager_diff_skills` | Compare two skills with text diffs. |
| `skill_manager_sync_skills` | Copy missing/changed files from source to target. |
| `skill_manager_delete_files` | Delete selected files from target. |
| `skill_manager_upload_file` | Upload a base64-encoded file to target. |
| `skill_manager_serve_frontend` | Start the web UI in a background thread. |

## Safety rules

- All paths must resolve inside the user home directory (`C:\Users\<user>` on Windows, `~` elsewhere).
- Sync never deletes target files; use `delete_files` explicitly if you need that.
- Delete refuses directories, hidden files (except `.gitignore`/`.env`), and path-escape attempts.
- Upload rejects filenames containing path separators or `..`, and ignores `__pycache__`/`.venv`/`node_modules`/`.git`/`.DS_Store`.
- Max upload size per request: 50 MB.

## Testing

```bash
python -m unittest discover -s tests -v
```

## License

MIT
