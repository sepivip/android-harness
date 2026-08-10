# android-harness

Let your agent drive your Android phone — from Windows, over ADB, with nothing
installed on the phone.

> **Status: design phase.** The full v1 design lives in
> [`docs/superpowers/specs/2026-08-10-android-harness-design.md`](docs/superpowers/specs/2026-08-10-android-harness-design.md).
> Implementation has not started yet.

## What it is

A thin, editable harness that lets an LLM coding agent (Claude Code, or any MCP
client) control a **real personal Android phone from a Windows PC** to do
everyday tasks — open apps, read screens, tap, type (including Georgian),
navigate flows end to end.

It is a **personal-agent** tool: it runs against your daily-driver phone with
your real accounts, so a real safety layer is a first-class part of the design.

## How it differs from the thing that inspired it

The idea is inspired by [ShawnPana/phone-harness](https://github.com/ShawnPana/phone-harness)
(iPhone + macOS iPhone Mirroring). That project is a clever workaround for a
*locked* platform: no automation API, so it fakes touches as HID events and
reconstructs a pseudo-DOM from OCR.

**Android isn't locked.** ADB is an official control plane, so android-harness
is built on it directly:

| | phone-harness (iOS) | android-harness (this) |
|---|---|---|
| Transport | macOS iPhone Mirroring window | pinned `adb.exe` |
| "Sees" via | screenshot + Vision OCR | real semantic tree + pixels + Windows OCR |
| "Acts" via | synthesized HID `CGEvent`s | `adb shell input` / `am start` / deep links |
| On-device footprint | none (uses Apple's mirror) | none (Tier 0: pure ADB) |

This is an **independent, from-scratch implementation.** No code is taken from
phone-harness — only the spirit: thin, editable, stateless-per-call,
one-command `doctor`, and hard-won gotchas written down.

## Design principles

1. **The floor never breaks** — every capability works over pure ADB with
   nothing installed on the phone; accelerators are optional and degrade back.
2. **Cheap by default, deep on demand** — perception escalates rung by rung and
   reports what each observation cost.
3. **Reversible** — the phone is left exactly as it was found.
4. **Respects the phone's security model** — it detects security boundaries
   (e.g. FLAG_SECURE) and reports them; it never tries to defeat them, spoof
   integrity checks, or hide from apps.
5. **Editable** — the agent can read the whole core and add a verb in a few lines.

## License

MIT © 2026 Beka Zakaidze. See [LICENSE](LICENSE).
