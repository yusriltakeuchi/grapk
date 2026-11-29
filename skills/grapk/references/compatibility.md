# Compatibility & Cross-Agent Installation

## Supported Agent Environments

| Environment | Execution Support | Skill Install Path |
|---|---|---|
| **Claude Code** | Full local CLI execution + plugin support | `~/.claude/skills/grapk/` (or plugin via `.claude-plugin/`) |
| **Codex** | Full local CLI execution | `~/.codex/skills/grapk/` |
| **Cursor** | Full local CLI execution | `~/.cursor/skills/grapk/` |
| **Google Antigravity (`agy`)** | Full local CLI execution + plugin | Global: `~/.gemini/antigravity-cli/skills/grapk/` · Shared: `~/.gemini/skills/grapk/` · Config: `~/.gemini/config/skills/grapk/` · Workspace: `.agents/skills/grapk/` · Plugin (`~/.gemini/config/plugins/`): `agy plugin install` |
| **Claude.ai** | Subject to sandbox limits & native binary availability | Upload ZIP of `skills/grapk/` |
| **ChatGPT** | Brainstorm & command-generation only (cannot execute local `goopdl`/`apkeep` binaries) | Upload/reference instructions only |

## Operating System Support

- **macOS, Linux, and Windows**: All paths use Python's `pathlib`, `subprocess.run(..., shell=False)`, and platform-neutral download directories (`~/Downloads/Grapk/`).
- Do not assume a Unix shell exists.
- Never save runtime downloads or credentials inside the installed `grapk` skill directory.
