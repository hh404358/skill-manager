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

### Registry endpoints

The registry manages the centralized `~/.agents/skills/` storage, `~/.agents/config.json`, and `~/.agents/skill-registry.json`.

#### `POST /api/init`

Initialize the registry directory structure and migrate existing skills.

Response: `{ ok, created_config, shared_dir, agent_specific_dir, new_skills, total_skills, agent_dirs }`.

#### `GET /api/registry`

List all skills in the centralized registry.

Response: `{ shared, agent_specific, total, shared_total_size, shared_total_size_human, agent_total_size, agent_total_size_human }`.

#### `GET /api/config`

Return agent configuration.

Response: `{ agents: { name: { display_name, skill_dirs, format, enabled } } }`.

#### `POST /api/sync-registry`

Body: `{ agent?: string | null }`

Sync registry skills to agent directories via junctions. If `agent` is omitted or `null`, syncs all enabled agents.

Response: `{ ok, agents, created, skipped, errors, cleaned, details }`.

#### `POST /api/assign`

Body: `{ skill, agent }`

Assign a skill to an agent in the registry.

Response: `{ ok, skill, assigned_to }` or `{ error }`.

#### `POST /api/unassign`

Body: `{ skill, agent }`

Unassign a skill from an agent.

Response: `{ ok, skill, assigned_to }` or `{ error }`.

#### `POST /api/add-skill`

Body: `{ name, scope?, agent?, skill_md_content? }`

Create a new skill in centralized storage.

Response: `{ ok, skill, path }` or `{ error }`.

#### `POST /api/import-skill`

Body: `{ source, name?, scope?, agent? }`

Import an existing skill directory or ZIP into centralized storage.

Response: `{ ok, skill, path, size }` or `{ error }`.

#### `POST /api/remove-skill/<skill_name>`

Remove a skill from centralized storage and its junctions.

Response: `{ ok, removed }` or `{ error }`.

#### `GET /api/status`

Show sync status for all agents.

Response: `{ agent_name: { synced, missing, conflict, extra, native } }`.

#### `GET /api/dedup`

Find duplicate skills across agent directories.

Response: `{ duplicates: { skill_name: { locations, savings } }, count, potential_savings }`.

#### `GET /api/conflicts`

List real directories that conflict with registry junctions.

Response: `{ conflicts: { agent_name: [skill_name] }, total }`.

#### `GET /api/content-conflicts`

Find skills with the same name but different content across agents.

Response: `{ conflicts: { skill_name: [versions] }, total }`.

#### `POST /api/resolve-content-conflict`

Body: `{ skill_name, source_agent }`

Unify all agents to use `source_agent`'s version of the conflicting skill.

Response: `{ ok, message, results }` or `{ error }`.

#### `GET /api/detect-agents`

Scan HOME for `.xx` directories containing skills.

Response: `{ detected, total }`.

#### `POST /api/add-agent`

Body: `{ name, display_name?, skill_dirs, enabled? }`

Add an agent to the config.

Response: `{ ok, message }` or `{ error }`.

#### `POST /api/remove-agent`

Body: `{ agent_name }`

Remove an agent from the config.

Response: `{ ok, message }` or `{ error }`.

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

### Registry MCP tools

| Tool | Arguments | Purpose |
|---|---|---|
| `skill_manager_init_registry` | — | Initialize registry and migrate skills. |
| `skill_manager_sync_registry` | `{ agent?: string }` | Sync registry skills to agents. |
| `skill_manager_list_registry` | — | List centralized registry skills. |
| `skill_manager_assign_skill` | `{ skill, agent }` | Assign skill to agent. |
| `skill_manager_unassign_skill` | `{ skill, agent }` | Unassign skill from agent. |
| `skill_manager_add_skill` | `{ name, scope?, agent?, skill_md_content? }` | Create new skill. |
| `skill_manager_import_skill` | `{ source, name?, scope?, agent? }` | Import skill dir/ZIP. |
| `skill_manager_remove_skill` | `{ skill }` | Remove skill from registry. |
| `skill_manager_status` | — | Agent sync status. |
| `skill_manager_dedup` | — | Duplicate skill detection. |
| `skill_manager_conflicts` | — | Real-directory conflicts. |
| `skill_manager_content_conflicts` | — | Same-name different-content skills. |
| `skill_manager_resolve_content_conflict` | `{ skill_name, source_agent }` | Unify to one version. |
| `skill_manager_detect_agents` | — | Scan HOME for agents. |
