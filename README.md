# android-harness

Let your agent drive your Android phone — from Windows, over ADB, with **nothing
installed on the phone**.

> **Status: v1 working.** Tier 0 (pure ADB). 155 unit tests and 12 device tests
> pass against a real device.
> [Spec](docs/superpowers/specs/2026-08-10-android-harness-design.md) ·
> [Plan](docs/superpowers/plans/2026-08-10-android-harness-v1.md)

## What it is

A thin, editable harness that lets an LLM coding agent (Claude Code, or any MCP
client) control a **real personal Android phone from a Windows PC** — open apps,
read screens, tap, navigate flows end to end.

It is a **personal-agent** tool: it runs against your daily-driver phone with
your real accounts, so the safety layer is a first-class part of the design.

## Setup prompt

Paste this into Claude Code, Codex, or Hermes. It does everything except the
two steps only you can do.

```text
Set up android-harness for me. Clone https://github.com/sepivip/android-harness
into ~/.android-harness (its canonical home) and read install.md first.

Install it: prefer `uv sync --group dev`; if uv isn't on PATH, look for it in
%LOCALAPPDATA%\hermes\bin or fall back to
`python -m venv .venv && .venv/Scripts/pip install -e .`

Then configure it FOR me rather than asking me to:
- Find a real adb.exe (platform-tools, an Android SDK, or the one bundled with
  scrcpy) and use its absolute path — never bare `adb` from PATH, because
  Android Studio, scrcpy and BlueStacks each ship their own and whichever
  starts the server first owns it.
- Run `adb devices` and use the serial you find.
- Write both into config/device-profile.toml, copied from the .example.

Two things only I can do — walk me through them and wait for me:
1. On the phone: Settings > About > tap Build number 7x, then Developer
   options > USB debugging. Plug in with a DATA cable, not charge-only.
2. Tap "Allow" on the USB debugging prompt and tick "Always allow from this
   computer". Never retry this in a loop — it needs my hands.

Verify with `android-harness --doctor` and show me the output. Every check maps
to a real Windows-specific failure, so don't hand-wave a FAIL.

Then register it as a skill so you reach for it automatically:
  android-harness --skill > ~/.claude/skills/android-harness/SKILL.md
(For Codex use ${CODEX_HOME:-$HOME/.codex}/skills/android-harness/, and for
Hermes use %LOCALAPPDATA%\hermes\skills\mobile\android-harness/.)

Finally, as a harmless demo that it actually works: open Settings on the phone,
`observe(rung=2)`, print the receipt and the first few elements, then press
home. Don't tap anything consequential.
```

## Quick start

1. Copy the device profile template and fill in your values:

   ```bash
   cp config/device-profile.example.toml config/device-profile.toml
   ```

   Set `[adb].exe` to an absolute path to a pinned `adb.exe` (≥ 36.0.0) and
   `[device].serial` to the output of `adb devices`.

2. On the phone: enable **Developer Options → USB debugging**, plug it in, and
   tap **Allow** (tick *Always allow from this computer*).

3. Verify the whole chain:

   ```bash
   uv run android-harness --doctor
   ```

   ```
   [PASS] adb pinned: adb.exe — Android Debug Bridge version 1.0.41
   [PASS] device authorized: state=device
   [PASS] device paths not rewritten: /sdcard/android-harness-probe
   [PASS] screencap PNG clean: 155297 bytes
   [PASS] Windows OCR: en-US
   ```

4. Drive it. One agent turn = one script = one screenshot:

   ```bash
   uv run android-harness <<'PY'
   launch("com.android.settings")
   wait_stable()
   obs = observe(rung=2)
   print(obs.receipt)          # rung=2 ms=2755 est_tokens=1205
   print(obs.compact)
   tap_text("Network & internet")
   PY
   ```

Every run writes a self-contained HTML replay to `runs/<timestamp>/replay.html`
and restores every device setting it changed.

## Register it as an agent skill

So an agent reaches for the phone on its own (and you get `/android-harness`):

```bash
mkdir -p ~/.claude/skills/android-harness
android-harness --skill > ~/.claude/skills/android-harness/SKILL.md
```

The CLI **prints its own skill document**, with this machine's invocation path
baked in, so the registered copy cannot drift from the code — re-run it after a
pull. Full steps and Codex instructions in [install.md](install.md).

## The perception ladder

Cheap by default, deep on demand, and **always priced** — every observation
returns a receipt saying what it cost.

| Rung | What | Measured | Est. tokens |
|---|---|---|---|
| 0 | State probe (one batched `dumpsys`) | ~180 ms | ~120 |
| 1 | Pixels, downscaled — **the default** | ~350 ms | ~700 |
| 2 | Set-of-mark: numbered tappable elements | +30 ms | +400 |
| 3 | Full accessibility tree (never sent raw) | ~2.2 s | distilled 12.6× |
| 4 | OCR (`Windows.Media.Ocr`, offline, in-box) | ~150 ms | +300 |
| 5 | Crop & zoom a sub-rect | ~10 ms | +200 |

The core primitive is `tap_text`, and it is not "tap the OCR box centre":
on real screens **the node holding a label and the node accepting the tap are
different nodes**, so it resolves a text match up to its nearest clickable
ancestor.

## Safety

Two halves, both deliberate.

**Protecting you from the agent** — irreversible actions (pay, send, delete,
transfer…) are classified against a danger lexicon plus package globs and
**block on human approval**; every device setting is read before it is written
and restored on exit, even after a crash; OTP/PII are redacted before reaching
a log, a replay, or the model.

**Respecting the phone's security model** — capture-protected screens
(`FLAG_SECURE`: banking, DRM) are **detected and reported**, never bypassed, and
the model is never shown the black frame to hallucinate over. No Play Integrity
spoofing, no hiding `adb_enabled`, no evading an app's debugging checks. If an
app declines to be automated, that is respected.

## Known limitations (v1)

- **Typing is ASCII-only.** `adb shell input text` goes through
  `KeyCharacterMap`, which has no Georgian or emoji, and Android 14 exposes no
  shell clipboard command. `type_text()` raises a clear error rather than
  silently no-opping. *Reading* non-ASCII is unaffected — it arrives as UTF-8
  from the accessibility tree. See spec §6.4 for the two v2 routes.
- **Windows OCR is English-only** on a stock host (`en-US`). Rarely matters:
  text normally comes from the tree, not from pixels.
- One device, one session. No multi-device orchestration by design.

## How it differs from the thing that inspired it

Inspired by [ShawnPana/phone-harness](https://github.com/ShawnPana/phone-harness)
(iPhone + macOS iPhone Mirroring). That project is a clever workaround for a
*locked* platform: no automation API, so it fakes touches as HID events and
reconstructs a pseudo-DOM from OCR.

**Android isn't locked.** ADB is an official control plane, so this is built on
it directly:

| | phone-harness (iOS) | android-harness |
|---|---|---|
| Transport | macOS iPhone Mirroring window | pinned `adb.exe` |
| Sees via | screenshot + Vision OCR | real accessibility tree, then pixels, then OCR |
| Acts via | synthesized HID `CGEvent`s | `input` / `am start` / deep links |
| On-device footprint | none (uses Apple's mirror) | none (pure ADB) |

This is an **independent, from-scratch implementation.** No code is taken from
phone-harness — only the spirit: thin, editable, stateless-per-call, a
one-command `doctor`, and hard-won gotchas written down.

## Development

```bash
uv sync --group dev
uv run pytest                      # unit tests, no device needed
uv run pytest -m device            # requires an attached phone
uv run --extra mcp pytest          # includes the MCP server tests
```

Windows-specific rules the code enforces, each learned the hard way:

- adb is **never** routed through a POSIX shell — Git Bash/MSYS rewrites
  `/sdcard/x` into `C:/Program Files/Git/sdcard/x`. `doctor` has a canary for it.
- Binary output **never** passes through PowerShell (BOM + CRLF corruption) and
  always uses `exec-out`, never `shell` (a pty inserts `0x0d` before every `0x0a`).
- `subprocess.run(capture_output=True)` still **inherits stdin**; adb must get
  `stdin=DEVNULL` or it eats the agent's script.

## License

MIT © 2026 Beka Zakaidze. See [LICENSE](LICENSE).
