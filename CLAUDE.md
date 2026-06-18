# CLAUDE.md — Skill Manager

This file is a concise rulebook for AI agents working on the Skill Manager project.

## Project purpose

Skill Manager is a dependency-free Python toolkit for inspecting, diffing, syncing, deleting, and uploading files across AI-agent skill directories. It ships as:

1. A standalone project: `C:\Users\admin\.agents\skill-manager\`
2. An agent skill package: `C:\Users\admin\.agents\skills\skill-manager\`

Both copies must stay in sync.

## Hard rules

- **Python 3 standard library only.** Do not add third-party dependencies.
- **All paths must stay inside the user home directory.** Reject path-escape attempts (`..`, absolute paths outside home) with a clear error.
- **Sync never deletes target files.** Deletion is a separate explicit operation.
- **Delete refuses directories.** Only regular files may be deleted.
- **Upload max size**: 50 MB per request.
- **Ignored names**: `__pycache__`, `.venv`, `node_modules`, `.git`, `.DS_Store`.
- **Tests must pass before any push.** Run `python -m unittest discover -s tests -v`.

## Architecture

| File | Responsibility |
|---|---|
| `skill_manager/core.py` | All business logic: diff, sync, delete, upload, inspect, walk. |
| `skill_manager/http_server.py` | HTTP request handler and web UI server. |
| `skill_manager/mcp_server.py` | JSON-RPC 2.0 / MCP stdio server. |
| `skill_manager/__main__.py` | CLI entry point. |
| `assets/index.html` | Single-page frontend (no build step). |
| `tests/` | `unittest` suite covering core, HTTP, and MCP. |
| `docs/API.md` | HTTP and MCP API reference. |

## Adding a new operation

1. Implement the core logic in `skill_manager/core.py`.
2. Expose it as an HTTP endpoint in `skill_manager/http_server.py`.
3. Expose it as an MCP tool in `skill_manager/mcp_server.py`.
4. Add a CLI subcommand in `skill_manager/__main__.py`.
5. Add UI controls in `assets/index.html` if relevant.
6. Add tests in `tests/`.
7. Update `docs/API.md` and `README.md`.

## Testing

```bash
python -m unittest discover -s tests -v
```

Run the full suite before committing or syncing to `C:\Users\admin\.agents\skills\skill-manager\`.

## Syncing to the skill package

After modifying the project, copy the changed files to `C:\Users\admin\.agents\skills\skill-manager\` so the agent skill stays current. Exclude `.git/` and `__pycache__/`.

## MCP configuration example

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
