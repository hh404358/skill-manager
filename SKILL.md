---
name: skill-manager
description: Manage, merge, diff, inspect, upload, and delete Agent Skills across multiple IDE/agent directories via a local web UI and an MCP server. Use when the user mentions managing skills, merging skill changes, checking skill differences, syncing skill-creator-backup, uploading skill files, deleting skill files, inspecting skill details, skill-manager service, or skill diff UI. Trigger on phrases like "skill manager", "manage skills", "merge skill", "check skill diff", "sync skill-creator", "skill diff", "skill 差异", "合并 skill", "管理 skill", "上传 skill 文件", "删除 skill 文件", "查看 skill 详情", "skill-manager frontend".
---

# Skill Manager

A utility skill for inspecting, synchronizing, diffing, uploading, and deleting files in skills across agent directories (`.trae`, `.trae-cn`, `.claude`, `.codex`, `.cursor`, `.agents`, etc.).

It provides:

- A **local web UI** for browsing agents, inspecting skills, comparing diffs, uploading files, and deleting target-only files.
- An **MCP server** that exposes the same operations as MCP tools, so any MCP client can manage skills programmatically.
- A **CLI** for scripting and direct use.

## 1. When to use

Use this skill when the user says anything like:

- "manage skills", "skill manager", "skill 管理"
- "merge skill changes", "合并 skill"
- "check skill diff", "skill 差异", "compare skills"
- "sync skill-creator-backup", "unify skill-creator"
- "skill-manager service", "skill UI", "frontend for skills"
- "inspect skill", "view skill detail", "查看 skill 详情"
- "upload skill files", "上传 skill 文件", "add files to skill"
- "delete skill files", "删除 skill 文件", "remove skill files"

## 2. Quick start

Start the web UI and open the browser:

```bash
python -m skill_manager serve --port 8742
```

Then navigate to `http://127.0.0.1:8742/`.

Run the MCP server:

```bash
python -m skill_manager mcp
```

## 3. Project paths

- Standalone project: `C:\Users\admin\.agents\skill-manager\`
- Agent skill package: `C:\Users\admin\.agents\skills\skill-manager\`

Both copies contain the same code. The skill package is what the agent loads; the standalone project is the GitHub-publishesable source.

## 4. Web UI workflow

1. **Browse** agents and skills in the left panel. Use the search box to filter.
2. **Inspect** any skill by clicking its name. The right panel shows description, file tree, file sizes, and `SKILL.md` preview. Click any file to preview its contents.
3. **Compare** two skills:
   - First skill click sets **Left (source)**.
   - Second click sets **Right (target)**.
   - Third click shifts the window (Left ← Right, Right ← new).
   - Use **Swap** or **Clear** to adjust.
4. **View detailed diffs**: summary stats, file lists with size deltas, and inline unified diffs for changed text files.
5. **Sync**: use **Dry-run Sync** to preview, then **Sync → Right** to apply.
6. **Delete**: in the diff view, check files under *Only in right* or *Different*, then click **Delete selected from right** or **Dry-run delete selected**.
7. **Upload**: select a skill in the detail panel, then drag-and-drop files onto the upload zone (or click to pick). Uploaded files are saved into the selected skill directory.

## 5. MCP tools

When running `python -m skill_manager mcp`, the following tools are available:

| Tool | Purpose |
|---|---|
| `skill_manager_list_agents` | List agents and skills with summary info. |
| `skill_manager_get_skill_detail` | Inspect one skill's files and `SKILL.md`. |
| `skill_manager_diff_skills` | Compare two skills with text diffs. |
| `skill_manager_sync_skills` | Copy missing/changed files from source to target. |
| `skill_manager_delete_files` | Delete selected files from target. Use `dry_run` first. |
| `skill_manager_upload_file` | Upload a base64-encoded file to target. |
| `skill_manager_serve_frontend` | Start the web UI in a background thread and return the URL. |

## 6. CLI commands

```bash
python -m skill_manager list-agents
python -m skill_manager skill <skill-dir>
python -m skill_manager diff <left> <right> [--show-text-diffs]
python -m skill_manager sync <source> <target> [--dry-run]
python -m skill_manager delete <target> <file> [<file> ...] [--dry-run]
python -m skill_manager serve [--port PORT]
python -m skill_manager mcp
```

## 7. Safety rules

1. **Paths are restricted to the user home directory**. Requests for paths outside home return an error.
2. **Sync never deletes target files**; use `delete_files` explicitly.
3. **Delete refuses directories** and rejects path-escape attempts (`..`, absolute paths).
4. **Upload rejects** filenames with path separators or `..`, and ignores `__pycache__`/`.venv`/`node_modules`/`.git`/`.DS_Store`.
5. **Max upload size**: 50 MB per request.

## 8. Reference files

- `skill_manager/core.py` — shared diff/sync/delete/upload/inspect logic
- `skill_manager/http_server.py` — web UI + REST API
- `skill_manager/mcp_server.py` — MCP stdio server
- `assets/index.html` — single-page frontend
- `tests/` — unittest suite
- `README.md` — full project documentation
- `docs/API.md` — HTTP / MCP API reference
