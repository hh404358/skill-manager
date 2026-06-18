# Skill Manager API Reference

This document describes the HTTP REST endpoints and MCP tools exposed by Skill Manager.

## HTTP endpoints

All endpoints are served from `http://127.0.0.1:<port>/api` by `skill_manager serve`.

### `GET /api/agents`

List all discovered agent directories and their skills.

Response: list of `{ name, path, skills }`. Each skill contains `name`, `description`, `file_count`, `total_size_human`, `has_skill_md`, `junction_target`.

### `GET /api/skill?path=<dir>`

Return full detail for a skill directory.

Response: `{ name, description, file_count, total_size, total_size_human, has_skill_md, files, skill_md }`.

### `GET /api/file?path=<file>`

Return file content for preview.

Response: `{ path, name, size, size_human, is_text, content, truncated?, binary? }`.

### `GET /api/diff?left=<dir>&right=<dir>`

Compare two directories.

Response: `{ left, right, identical, only_left, only_right, different, identical_count, diffs }`.

- `only_left` / `only_right`: list of `{ path, size, size_human, is_text }`.
- `different`: list of `{ path, left_size, right_size, left_size_human, right_size_human, is_text }`.
- `diffs`: map `{ relative_path: unified_diff_lines }` for changed text files.

### `POST /api/sync`

Body: `{ source, target, dry_run }`

Response: `{ dry_run, source, target, copied, updated, failed }`.

### `POST /api/delete`

Body: `{ target, files, dry_run }`

`files` is a list of relative filenames inside `target`.

Response: `{ dry_run, target, deleted, skipped, failed }`.

### `POST /api/upload`

Multipart/form-data upload.

- Field `target_dir`: absolute path to target skill directory.
- Field `files`: one or more file parts.

Response: `{ target_dir, uploaded: [{ filename, path, size, size_human, saved, error? }], saved_count, total_count }`.

## MCP tools

The MCP server speaks JSON-RPC 2.0 over stdin/stdout.

### `skill_manager_list_agents`

No arguments. Returns a text list of agents and skills.

### `skill_manager_get_skill_detail`

Argument: `{ path: "<skill-dir>" }`

Returns skill metadata, file tree, and `SKILL.md` preview.

### `skill_manager_diff_skills`

Arguments: `{ left: "<dir>", right: "<dir>" }`

Returns comparison summary and unified diffs for changed text files.

### `skill_manager_sync_skills`

Arguments: `{ source: "<dir>", target: "<dir>", dry_run?: boolean }`

Copies missing/changed files from source to target.

### `skill_manager_delete_files`

Arguments: `{ target: "<dir>", files: ["file1", "file2"], dry_run?: boolean }`

Deletes the specified relative files from target. Directories are refused.

### `skill_manager_upload_file`

Arguments: `{ target_dir: "<dir>", filename: "name.txt", content_base64: "..." }`

Creates `filename` inside `target_dir` from the base64-decoded content.

### `skill_manager_serve_frontend`

Arguments: `{ port?: number }`

Starts the web UI in a background thread and returns the local URL.
