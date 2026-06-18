# Skill Manager

> 跨 Agent 技能统一管理平台 — 一站式浏览、对比、同步、冲突解决

**【标签】** 学习工作

**【标题】** AI 工具链 + SkillSync：跨 Agent 技能统一管理平台

---

## 创意名称 + 创意介绍

**想解决什么问题：** 当开发者同时使用多个 AI 编程助手（Claude Code、Trae IDE、Cursor、Codex 等），每个 Agent 都有独立的 skill/插件目录，同名技能文件散落各处、版本不一致、重复占用磁盘空间，手动管理极其痛苦。

**为什么会想到做这个：** 日常工作中频繁切换不同 AI 编程工具，发现同一份 skill 在 `.agents`、`.claude`、`.trae-cn` 等目录中反复存在且内容不同步。改了这边忘了那边，技能版本混乱导致行为不一致，磁盘也被重复文件白白占满。

**大概是什么产品：** 一个零依赖的本地 Web 管理系统，通过浏览器可视化操作，支持 CLI 和 MCP 协议调用，实现跨 Agent 技能的统一管理、差异对比、一键同步和冲突解决。

## 目标用户及痛点

**面向哪些用户：** 同时使用 2 个以上 AI 编程助手（Claude Code、Trae、Cursor、Codex、OpenClaw 等）的开发者，以及需要为团队统一管理 AI 技能配置的技术负责人。

**在什么场景下使用：** 
- 安装/更新一个 skill 后，需要确保所有 Agent 都能使用最新版本
- 发现不同 Agent 的同名 skill 行为不一致，需要排查差异
- 磁盘空间紧张，需要清理重复的 skill 副本
- 新增 Agent 工具，需要快速同步已有技能库

**当前痛点：** 
- 各 Agent 的 skill 目录完全独立，没有统一管理入口
- 同名 skill 在不同目录中内容可能不同，无法快速发现和解决冲突
- 手动复制文件容易遗漏或出错，无法保证一致性
- 重复文件浪费磁盘空间（一个 skill 可能被复制 5-6 份）

## 价值与意义

**效率提升：** 将技能管理从"手动逐目录操作"升级为"一键可视化同步"，技能部署时间从分钟级降至秒级。冲突检测和差异对比让版本不一致问题无处藏身，开发者不再需要记住每个 Agent 的 skill 存放路径。

**商业价值：** 随着 AI 编程助手生态爆发式增长，多 Agent 并行工作成为常态。Skill Manager 填补了跨 Agent 工具链管理的基础设施空白，可作为 AI 开发工具链的标配组件，通过 MCP 协议无缝集成到任何支持 MCP 的客户端中。

---

## Features

- Browse all agent directories (`.agents`, `.trae`, `.trae-cn`, `.claude`, `.cursor`, `.codex`, …) and their skills.
- Inspect a skill: description parsed from `SKILL.md` frontmatter, file tree with sizes, and file previews.
- **Side-by-side diff**: Compare two skills with visual left/right cards, per-file size deltas and inline unified diffs.
- Sync source → target: copies missing and changed files, never deletes target files unless explicitly requested.
- Delete selected files from a target skill directory (dry-run supported).
- Upload files via drag-and-drop in the web UI or base64-encoded via the MCP tool.
- **Skill Sync tab**: Overview of all skills across agents, categorized as synced / needs-sync / conflict / only-in-agents.
- **Conflict resolution with diff view**: When skills have different content across agents, view inline diffs before choosing which version to unify.
- **One-click sync to `.agents`**: Sync any skill to centralized `.agents/skills/` and replace all agent directories with junctions/symlinks.
- Centralized skill registry: initialize, sync via junctions, assign/unassign skills, detect duplicates, and manage agent configurations.
- Web UI supports Chinese/English language switching.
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

# Registry management
python -m skill_manager registry init
python -m skill_manager registry sync
python -m skill_manager registry list
python -m skill_manager registry assign <skill> <agent>
python -m skill_manager registry unassign <skill> <agent>
python -m skill_manager registry status
python -m skill_manager registry dedup
python -m skill_manager registry conflicts
python -m skill_manager registry content-conflicts
python -m skill_manager registry resolve <skill_name> <source_agent>
python -m skill_manager registry detect
```

## Project layout

```
skill-manager/
├── README.md                 # this file
├── SKILL.md                  # agent skill entry point
├── skill_manager/
│   ├── core.py               # diff, sync, delete, upload, inspect logic
│   ├── registry.py           # centralized skill registry management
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
| `skill_manager_init_registry` | Initialize the centralized skill registry. |
| `skill_manager_sync_registry` | Sync registry skills to agent directories. |
| `skill_manager_list_registry` | List centralized registry skills. |
| `skill_manager_assign_skill` | Assign a skill to an agent in the registry. |
| `skill_manager_unassign_skill` | Unassign a skill from an agent. |
| `skill_manager_add_skill` | Create a new skill in centralized storage. |
| `skill_manager_import_skill` | Import a skill directory/ZIP into centralized storage. |
| `skill_manager_remove_skill` | Remove a skill from centralized storage. |
| `skill_manager_status` | Show agent sync status. |
| `skill_manager_dedup` | Find duplicate skills across agents. |
| `skill_manager_conflicts` | List real-directory conflicts blocking junctions. |
| `skill_manager_content_conflicts` | Find same-name skills with different content. |
| `skill_manager_resolve_content_conflict` | Unify all agents to one skill version. |
| `skill_manager_detect_agents` | Scan HOME for agent skill directories. |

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
