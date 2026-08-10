# Installing android-harness

Two things only you can do — connect the phone, and register the skill.

## 1. Install the package

```bash
uv sync --group dev          # or: python -m venv .venv && .venv/Scripts/pip install -e .
```

This puts `android-harness` and `android-harness-mcp` in `.venv/Scripts/`.

## 2. Point it at your phone

```bash
cp config/device-profile.example.toml config/device-profile.toml
```

Fill in:

- `[adb].exe` — an **absolute path** to a pinned `adb.exe` (≥ 36.0.0). Never rely
  on `PATH`: Android Studio, scrcpy, BlueStacks and Play Games all ship their own
  `adb`, and whichever starts the server first owns it.
- `[device].serial` — from `adb devices`.

On the phone: **Settings → Developer options → USB debugging**, plug in over a
data-capable cable, then tap **Allow** on the prompt and tick *Always allow from
this computer*.

> The harness never authorises itself and never retries an `unauthorized` device
> in a loop. That prompt needs a human, by design.

## 3. Verify the whole chain

```bash
android-harness --doctor
```

```
[PASS] adb pinned: adb.exe — Android Debug Bridge version 1.0.41
[PASS] device authorized: state=device
[PASS] device paths not rewritten: /sdcard/android-harness-probe
[PASS] screencap PNG clean: 155297 bytes
[PASS] Windows OCR: en-US
```

Every check maps to a real failure that is otherwise silent and baffling — see
[the spec](docs/superpowers/specs/2026-08-10-android-harness-design.md) §3.

## 4. Register it as an agent skill

This is what makes an agent reach for the phone on its own, and what gives you
`/android-harness` as a slash command.

**The CLI prints its own skill document**, with the correct invocation path for
this machine baked in — so the registered copy can never drift from the code.

### Claude Code

```bash
mkdir -p ~/.claude/skills/android-harness
android-harness --skill > ~/.claude/skills/android-harness/SKILL.md
```

### Codex

```bash
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills/android-harness"
android-harness --skill > "${CODEX_HOME:-$HOME/.codex}/skills/android-harness/SKILL.md"
```

Re-run after `git pull` to keep the registered copy current.

**Windows note:** `~` is `C:\Users\<you>`, so the Claude Code path is
`C:\Users\<you>\.claude\skills\android-harness\SKILL.md`.

### Confirm it loaded

Claude Code picks up new skills live — no restart — *unless* `~/.claude/skills/`
did not exist before, in which case restart once. Then:

- run `/skills` and look for **android-harness**, or
- just ask: *"what skills are available?"*, or
- type `/android-harness`.

The directory name is what becomes the slash command, so keep it
`android-harness`.

### Project-scoped instead

To register it only for one repo, use `.claude/skills/android-harness/SKILL.md`
inside that repo instead of `~/.claude/`.

## 5. Optional: the MCP server

For MCP clients that cannot pipe a program in:

```bash
uv sync --extra mcp
android-harness-mcp        # stdio
```

The heredoc CLI stays the cheaper path for multi-step work — one script is one
screenshot, where one MCP tool call per tap is one screenshot each.

## Troubleshooting

| Symptom | Cause |
|---|---|
| `device authorized` fails with `unauthorized` | The RSA prompt on the phone was never accepted. Human-only step. |
| `device paths not rewritten` fails | A Git Bash/MSYS layer is rewriting `/sdcard/...` into `C:/Program Files/Git/sdcard/...`. The harness calls adb with `shell=False`, so this means something else is wrapping it. |
| `screencap PNG clean` fails with `0d 0d` in the signature | Something used `adb shell` instead of `exec-out`; a pty inserts a CR before every LF. |
| `Windows OCR` reports no languages | Rung 4 is disabled; the tree still works. OCR is a fallback for canvas/game screens only. |
| Skill does not fire on its own | Check the `description` in the installed `SKILL.md` — that text is the only thing Claude sees when deciding. Run with `--debug` to catch YAML errors. |
