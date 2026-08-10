# Installing android-harness

**Fastest path: paste the setup prompt below into your agent** — it does
everything except the two steps that need your hands (enabling USB debugging,
and tapping "Allow" on the phone).

## Setup prompt

```text
Set up android-harness for me. Clone https://github.com/sepivip/android-harness
into ~/.android-harness and read install.md first.

Install it: prefer `uv sync --group dev`; if uv isn't on PATH, look in
%LOCALAPPDATA%\hermesin, or fall back to
`python -m venv .venv && .venv/Scripts/pip install -e .`

Two things only I can do — walk me through them and wait for me:
1. On the phone: Settings > About > tap Build number 7x, then Developer
   options > USB debugging. Plug in with a DATA cable, not charge-only.
2. Tap "Allow" on the USB debugging prompt and tick "Always allow from this
   computer". Never retry this in a loop — it needs my hands.

Then run `android-harness --doctor` and show me the output. It finds adb and
my device on its own, so don't write a config file unless doctor tells you the
setup is ambiguous (several phones, or several adb binaries). Every check maps
to a real Windows-specific failure, so don't hand-wave a FAIL.

Register it as a skill so you reach for it automatically:
  android-harness --skill > ~/.claude/skills/android-harness/SKILL.md
(Codex: ${CODEX_HOME:-$HOME/.codex}/skills/android-harness/ — Hermes:
%LOCALAPPDATA%\hermes\skills\mobilendroid-harness\)

Finally, as a harmless demo: open Settings on the phone, `observe(rung=2)`,
print the receipt and the first few elements, then press home. Don't tap
anything consequential.
```

The manual steps follow, for when you'd rather drive.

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

### Hermes agent (Nous Research)

Hermes uses the same `SKILL.md` standard, so **the same generated file works** —
its validator needs only `name`, `description` and a body, and ignores keys it
does not know. The document already carries the Hermes-specific extras
(`platforms`, `metadata.hermes.tags`, `requires_toolsets`).

Rather than copying the file, generate it once and point Hermes at the
directory, so a single artifact serves every agent:

```bash
mkdir -p skills/android-harness
android-harness --skill > skills/android-harness/SKILL.md
```

Then add to Hermes' `config.yaml` (`%LOCALAPPDATA%\hermes\config.yaml` on
Windows) — **merge into the existing `skills:` block, don't append a second one**:

```yaml
skills:
  external_dirs:
    - E:/GIT/android-harness/skills
```

External dirs are read-only to Hermes, which is what you want: its
self-improvement loop cannot rewrite a generated artifact behind your back.

Two things worth knowing about the split:

- **Hermes routes on `description` alone and truncates it to 57 characters**,
  while Claude Code reads `description` + `when_to_use`. That is why the
  description here is deliberately short and the trigger phrases live in
  `when_to_use` and in the body's `## When to Use` section.
- `allowed-tools` is enforced by Claude Code and treated as informational by
  Hermes, so carrying it in one shared file is safe.

`skills/` is gitignored: `--skill` bakes in this machine's absolute path, so the
output is per-machine. Regenerate rather than commit it.

### Installing from GitHub (either agent)

Hermes' Skills Hub probes `skills/`, `.agents/skills/` and **`.claude/skills/`**
in any GitHub repo, so Claude Code's layout is a first-class install source
there — not a coincidence. This repo therefore commits a **portable** copy at
`.claude/skills/android-harness/SKILL.md` (bare `android-harness` command, no
machine paths), which makes one commit installable by both ecosystems:

```bash
hermes skills install sepivip/android-harness/android-harness
```

Regenerate that copy after changing the skill text:

```bash
android-harness --skill --portable > .claude/skills/android-harness/SKILL.md
```

It assumes `android-harness` is on PATH. For a local install where it is not,
use plain `--skill`, which resolves the absolute path for this machine.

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
