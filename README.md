# android-harness

Let your agent drive your Android phone — from Windows, over ADB, with **nothing
installed on the phone**.

Works with **Claude Code**, **Codex**, and **Hermes**.

## Setup in one prompt

Paste this into Claude Code, Codex or Hermes and it installs itself:

```text
Set up android-harness for me: clone https://github.com/sepivip/android-harness
and follow its install.md.

It auto-detects adb and my phone, so don't write a config file.

Two steps need my hands — walk me through them and wait for me: enabling USB
debugging on the phone, and tapping "Allow" on the prompt (never retry that in
a loop). Then verify with `android-harness --doctor` and register it as a skill
so you reach for it automatically.
```

## Or do it yourself

Plug the phone in, enable **Settings → Developer options → USB debugging**, and
tap **Allow** when it asks. Then:

```bash
uv sync --group dev
uv run android-harness --doctor
```

```
[PASS] adb (auto-detected): …/platform-tools/adb.exe — 1.0.41 — device R5CT…
[PASS] device authorized: state=device
[PASS] device paths not rewritten: /sdcard/android-harness-probe
[PASS] screencap PNG clean: 155297 bytes
[PASS] Windows OCR: en-US
```

There is nothing to configure. The harness finds adb and your device itself.
Drive it:

```bash
uv run android-harness <<'PY'
launch("com.android.settings")
wait_stable()
print(observe(rung=2).compact)
tap_text("Network & internet")
PY
```

Every run writes a self-contained HTML replay to `runs/` and restores every
device setting it touched.

## Give it to your agent

So the agent reaches for the phone on its own (and you get `/android-harness`):

```bash
mkdir -p ~/.claude/skills/android-harness
android-harness --skill > ~/.claude/skills/android-harness/SKILL.md
```

The CLI prints its own skill document, so the instructions can't drift from the
code — re-run it after a pull. Codex and Hermes paths are in
[install.md](install.md).

## How it works

**Cheap by default, deep on demand** — every observation reports what it cost.

| Rung | What | Measured | Tokens |
|---|---|---|---|
| 0 | State probe | ~180 ms | ~120 |
| 1 | Pixels, downscaled — **default** | ~350 ms | ~700 |
| 2 | Numbered tappable elements | +30 ms | +400 |
| 3 | Full accessibility tree | ~2.2 s | distilled 12.6× |
| 4 | OCR (offline, in-box) | ~150 ms | +300 |
| 5 | Crop & zoom | ~10 ms | +200 |

The core primitive is `tap_text`, and it is **not** "tap the centre of the
label". On real screens the node holding the text and the node accepting the tap
are different nodes:

```
View[clickable]              ← takes the tap, has no label
 └ TextView "Seed Vault"     ← has the label, isn't clickable
```

So it resolves a text match up to its nearest clickable ancestor. Only 1 of 79
nodes on a real screen had a `resource-id`, so selector-by-ID is not viable on
modern Compose/RN apps.

## Safety

Built for your daily driver, not a test rig.

**Protecting you from the agent** — irreversible actions (pay, send, delete,
permission grants) block on your approval; every device setting is read before
it's written and restored on exit, even after a crash; OTP/PII are redacted
before reaching a log, a replay, or the model. Unattended runs deny rather than
hang.

**Respecting the phone** — capture-protected screens (`FLAG_SECURE`: banking,
DRM) are detected and reported, never bypassed. No Play Integrity spoofing, no
hiding `adb_enabled`. If an app declines to be automated, that's respected.

## Limitations

- **Typing is ASCII-only.** `input text` goes through `KeyCharacterMap`, which
  has no Georgian or emoji, and Android 14 exposes no shell clipboard command.
  `type_text()` raises rather than silently corrupting. *Reading* non-ASCII is
  unaffected — it arrives as UTF-8 from the tree.
- **OCR is English-only** on a stock Windows host. Rarely matters; text normally
  comes from the tree, not from pixels.
- One device, one session.

## Related work

- [ShawnPana/phone-harness](https://github.com/ShawnPana/phone-harness) — the
  inspiration. iPhone via macOS Mirroring. iOS is locked, so it reconstructs a
  DOM from OCR; Android isn't, so this reads the real tree.
- [CursorTouch/Android-MCP](https://github.com/CursorTouch/Android-MCP) — a
  mature MCP server for Android. Built on `uiautomator2`, so it provisions an
  app on the device, which is what buys it Unicode typing; it has no safety
  gating (its docs suggest test devices). This one installs nothing and gates
  irreversible actions — a different trade, not a better one.

## Configuration (optional)

Only needed when the machine is ambiguous — several phones attached, or several
`adb` binaries where the wrong one would own the server:

```bash
cp config/device-profile.example.toml config/device-profile.toml
```

Or just set `ANDROID_HARNESS_SERIAL` / `ANDROID_HARNESS_ADB`. Safety rules live
in `config/policy.toml` (see the `.example`); without one, safe defaults apply.

## Development

```bash
uv run pytest                 # 167 tests, no device needed
uv run pytest -m device       # requires an attached phone
uv run --extra mcp pytest     # includes the MCP server
```

Windows rules the code enforces, each learned the hard way:

- adb is **never** routed through a POSIX shell — Git Bash rewrites `/sdcard/x`
  into `C:/Program Files/Git/sdcard/x`. `doctor` has a canary for it.
- Binary output never passes through PowerShell, and always uses `exec-out`
  (`adb shell` is a pty and inserts `0x0d` before every `0x0a`).
- `subprocess.run(capture_output=True)` still **inherits stdin** — adb will eat
  the agent's script.

## License

MIT © 2026 Beka Zakaidze
