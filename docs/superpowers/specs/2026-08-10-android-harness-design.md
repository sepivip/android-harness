# android-harness — Design Spec (v1)

**Date:** 2026-08-10
**Status:** Approved for implementation planning
**Host:** Windows 11 · **Target:** a real, personal Android phone over ADB
**Lineage:** Inspired by [ShawnPana/phone-harness](https://github.com/ShawnPana/phone-harness) (stateless, no daemon, agent-editable helper file, `--doctor`, negative-knowledge-written-down). This is an independent, from-scratch implementation — no code is taken from that project.

---

## 1. What this is

A thin harness that lets an LLM coding agent (Claude Code, or any MCP client) drive a **real personal Android phone from a Windows PC** to accomplish everyday tasks — open apps, read screens, tap, type (including Georgian), navigate flows end to end.

It is a **personal-agent** tool, not a QA rig and not a device farm. It runs against the owner's daily-driver phone with the owner's real accounts, so the safety layer is a first-class component, not an afterthought.

### The reframe from phone-harness

phone-harness is a workaround for a *locked* platform: iOS exposes no automation API, so it synthesizes touches as HID events against a video-mirror window and reconstructs a pseudo-DOM from OCR. **Android is not locked.** ADB is an official, documented control plane that gives us:

- a **real semantic tree** (`uiautomator`) instead of OCR guesses,
- **real app launch** by intent and **deep links**,
- **package / window / input introspection** (`dumpsys`, `cmd package`),
- **many devices** addressable by serial.

So we keep phone-harness's *soul* (thin, editable, stateless-per-call, script-per-turn, one-command doctor, hard-won gotchas documented) and rebuild the *body* around ADB.

### Design values

1. **The floor never breaks.** Every capability works over pure ADB with nothing installed on the phone. Accelerators are optional and always degrade back to the floor.
2. **Cheap by default, deep on demand.** Perception escalates rung by rung and reports what each observation cost.
3. **Reversible.** The phone is left exactly as it was found.
4. **Respects the phone's security model.** We detect security boundaries; we never defeat them.
5. **Editable.** The agent can read the whole core and add a verb in a few lines.

---

## 2. Scope

> **Implementation status (2026-08-10):** v1 is **built and verified on the reference device** — 113 unit tests and 8 acceptance criteria pass. Two things changed during implementation, both recorded inline below: Windows OCR is English-only (§5), and non-ASCII typing does not work on Tier 0 (§6.4). Everything else shipped as designed.

### In scope for v1 (this spec)

- **Tier 0 control plane:** pure ADB, zero device-side install, zero persistent processes.
- **Full interaction:** tap, swipe, long-press, drag, type, key, scroll, launch, back/home/recents, clipboard, app reset.
- **Perception ladder** rungs 0–5, including Windows-native OCR.
- **Safety layer:** irreversible-action gate with Windows-toast approval, reversible-session ledger, OTP/PII redaction.
- **Two agent interfaces:** a heredoc CLI (`android-harness <<'PY' … PY`) and an MCP server over stdio, both wrapping one Python core.
- **`doctor`** end-to-end diagnostics.
- **HTML session replay.**

### Deferred to a v2 spec (explicitly not now)

- **Tier 1 sidecars:** pushed `scrcpy-server` (≈50 ms frames, smooth gestures, socket input) and the openatx uiautomator server (fast tree). *Exception:* a **single, transparent, ephemeral** scrcpy-clipboard escalation is used **only** to type non-ASCII (see §6.4) — this is the one place v1 touches the fast path, because pure ADB physically cannot type Georgian.

### Never (documented traps, not oversights)

AccessibilityService APK · MediaProjection · Appium / uiautomator2-server / instrumentation · minicap/minitouch/STF · root/Magisk · emulator gRPC control plane · multi-device orchestration · cloud device farms · WSA / Waydroid-on-WSL2 / redroid-on-WSL2 · raw-framebuffer capture · WSL2 for the control plane. Rationale for each is in §11.

---

## 3. Measured ground truth (this hardware)

All numbers measured on the reference device — **Solana Saga, Android 14 (SDK 34), 1080×2400 @ 420 dpi, USB 2.0** — on this Windows 11 box on 2026-08-10. They anchor every design decision; re-measure on other hardware.

| Operation | Result | Design consequence |
|---|---|---|
| `adb` warm round-trip | 35–70 ms/call | Never loop adb per element; batch into one `adb shell "a; b; c"`. |
| `exec-out screencap -p` | **~350 ms**, 154 KB PNG | The Tier-0 perception floor. Design the loop around 350 ms. |
| `exec-out screencap` (raw) | ~1030 ms, 10.3 MB | **3× slower** than PNG on USB 2.0 — do not use. |
| `exec-out uiautomator dump /dev/tty` | **~2.2 s**, 26 KB XML, single round-trip, no device file | Default tree read. ~6× the cost of a screenshot. |
| `uiautomator dump --compressed` | ~2.2 s, no speedup | `--compressed` is an idle-state aid, not a speed aid. |
| Tree distillation (actionable+text only) | 26 KB → **~2 KB (12.6×)** | The tree is *never* sent raw; it is filtered into a set-of-marks list. |
| `adb shell input text` | ASCII only | Cannot type Georgian/emoji → §6.4 escalation. |
| `cmd clipboard` (Android 14) | "No shell command implementation" | The no-install clipboard-unicode path is closed on this OS. |
| `OcrEngine.AvailableRecognizerLanguages` | **`en-US` only** (1 language) | Rung 4 is English-only; Georgian text comes from the tree, not OCR (§5). |
| `exec-out screencap -p` PNG signature | `89 50 4E 47 0D 0A 1A 0A` (clean) | Confirms `exec-out` avoids the pty `0x0d` corruption; `shell` does not. |

### Windows-specific hazards (each becomes a `doctor` check)

- **Git Bash rewrites device paths.** `adb shell echo /sdcard/x` returns `C:/Program Files/Git/sdcard/x` because MSYS rewrites POSIX args. *Discovered live during this design.* → Prefer `/dev/tty` streaming (no device paths); where unavoidable use `MSYS_NO_PATHCONV=1` or a leading `//`. The core **never routes adb through a POSIX shell** — it uses Python `subprocess` with `shell=False`.
- **PowerShell corrupts binary stdout** (BOM + `U+FFFD` + LF→CRLF). Binary I/O never touches PowerShell.
- **`adb shell` pty inserts `0x0d` before every `0x0a`.** Validate all 8 PNG signature bytes; always use `exec-out`.
- **adb server ownership race.** A 37.x client silently drives a 36.x server started by scrcpy/Studio/BlueStacks. Pin the absolute `adb.exe`, own the server lifecycle, assert version.

---

## 4. Architecture

```
                    ┌───────────────────────────────────────────────┐
   Claude Code /    │                android-harness                 │
   MCP client  ───▶ │                                               │
                    │  ┌──────────────┐        ┌──────────────────┐  │
   heredoc CLI ───▶ │  │  agent iface │        │   safety layer   │  │
   android-harness  │  │  (cli + mcp) │───────▶│  gate · ledger · │  │
   <<'PY' … PY      │  └──────────────┘        │   redaction      │  │
                    │         │                └──────────────────┘  │
                    │         ▼                                       │
                    │  ┌───────────────────────────────────────────┐ │
                    │  │        core (single editable module)      │ │
                    │  │  verbs · perception ladder · settle gate  │ │
                    │  │  reversible session · replay recorder     │ │
                    │  └───────────────────────────────────────────┘ │
                    │         │  subprocess(shell=False)              │
                    └─────────┼───────────────────────────────────────┘
                              ▼
                     pinned adb.exe  ── USB ──▶  phone (adbd, nothing installed)
                              │
                     Windows.Media.Ocr (WinRT, offline, in-box)
```

**Stateless-per-call, like phone-harness.** No daemon. Window/geometry/state are re-queried each call. The one piece of durable state is the **reversible-session ledger** (a small on-disk journal of settings we changed), so we can restore the phone even across a crash.

**Single core module** is the agent-editable surface the project is named after. Both the CLI and the MCP server are thin wrappers over it.

### 4.1 Component responsibilities

| Component | One job | Depends on |
|---|---|---|
| `adb` transport | Run one adb command safely on Windows, return bytes | pinned `adb.exe` |
| `verbs` | The ~14 actions (tap/type/launch/…) | transport |
| `perception` | The rung ladder + receipts + distillation | transport, OCR |
| `settle` | "Screen has stopped changing" without `sleep()` | transport |
| `session` | Normalize device at start, journal + restore on exit | transport |
| `safety` | Classify actions, gate irreversible ones, redact secrets | verbs, Windows toast |
| `replay` | Append each step; emit one HTML file on exit | perception |
| `doctor` | Verify the whole chain in one command | all |
| `cli` / `mcp` | Expose the core to the agent | core |

Each unit is understandable and testable in isolation; a large file is a signal it is doing too much.

---

## 5. Perception ladder

Escalate only on an explicit trigger. **Every `observe()` returns a receipt: `{rung, ms, est_tokens, degraded_from}`.** Claude image cost ≈ `(w × h) / 750` tokens.

| Rung | What | Mechanism (Tier 0) | Latency | Est. tokens | Escalate when |
|---|---|---|---|---|---|
| **0** State probe | Where am I / keyboard up / screen on | ONE batched `dumpsys` (activity, window focus, input_method, power) | ~100 ms | ~120 | Always — free context every step |
| **1** Pixels | The frame the model reasons over | `exec-out screencap -p`, Pillow-resize long edge → 1092 px | ~350 ms | ~700 | Default |
| **2** Set-of-Mark | Numbered boxes on the frame + compact JSON of tappables | Rung-3 tree filtered to `clickable\|editable\|scrollable\|focusable`, indices drawn | +30 ms | +400–1200 | Model must tap precisely; last tap produced no change; text-dense |
| **3** Semantic tree | Full a11y hierarchy | `exec-out uiautomator dump /dev/tty` (one shot) | ~2.2 s | filtered only | Screenshot ambiguous; need exact bounds |
| **4** OCR | Text when the tree is empty | **`Windows.Media.Ocr`** (WinRT, offline, in-box, zero install) over the rung-1 frame | ~150 ms | +200–600 | Tree ≤3 nodes / one opaque node (Canvas, Unity, Flutter, unlabeled WebView, merged Compose) |

> **OCR language limit (measured 2026-08-10).** `OcrEngine.AvailableRecognizerLanguages` on this host returns exactly **one** language: `en-US`. Windows OCR ships a limited recognizer set and **does not cover Georgian**. This is a smaller problem than it sounds: in normal Android apps, Georgian text reaches us as **real UTF-8 strings from the rung-3 tree**, not from pixels — OCR is only the fallback for canvas/game/unlabeled-WebView screens. Consequence: **rung 4 is English-only in practice.** If a Georgian *canvas* screen ever needs reading, that requires an optional Tesseract `kat` install — deferred to v2, not a v1 dependency. `doctor` reports the available OCR languages so this is never a silent surprise.
| **5** Crop & zoom | Re-read a sub-rect at native res | Crop rung-1 frame to a bbox, no rescale | ~10 ms | +150–400 | "Can't read that" / hit target <44 px |

### Hard rules

1. **Rungs 0+1 on every step** (~800 tokens, ~450 ms) is the whole default budget.
2. **Rung 3 is never sent raw.** It exists to produce rung 2. Raw XML = a 9k-token self-own.
3. **Between rungs, the settle gate — never `sleep()`.** dHash(frame) + hash(tree), 150 ms debounce, 3 s ceiling. For launches use `am start -S -W` (blocks, prints `TotalTime`).
4. **Rung 1 is gated by the black-frame detector** (§8.2). A FLAG_SECURE screen is a valid all-black PNG; the model must never be shown it.
5. **Escalation is monotonic within a step and resets each step.** No step exceeds ~3500 perception tokens without the agent explicitly calling `deep_observe()`.

### 5.1 The core tapping primitive

Measured on this device: **the node carrying the text and the node accepting the tap are different nodes**, and only 1 of 79 nodes had a `resource-id`. Classic "find by id" and "tap the OCR box centre" are both unreliable here. Our primitive:

> **`tap_text(query)` = find the node whose text/desc matches → walk up to its nearest `clickable=true` ancestor → tap that node's bounds centre.**

Strictly more reliable than pixel-centre tapping, and only possible because we have a real tree. Falls back to OCR-box centre (rung 4) when no tree node matches.

---

## 6. Control plane & verb surface

### 6.1 Transports

- **Agent ↔ harness:** (a) **heredoc CLI** — `android-harness <<'PY' … PY`, helpers pre-imported, one agent turn = one multi-step script = one screenshot (cheapest tokens, hot-editable); (b) **MCP server over stdio** — typed tools for non-Claude-Code clients, no port, no network, dies with the session. Both wrap the same core.
- **Harness ↔ phone:** pinned `adb.exe` (absolute path, `AdbWinApi.dll` beside it), `shell=False`, `-s <serial>` on every call, 15 s timeout, `--exit-on-write-error`.

```python
ADB = r"<pinned>\platform-tools\adb.exe"   # never resolved from PATH
def sh(*args, timeout=15) -> bytes:
    return subprocess.run([ADB, "-s", SERIAL, "--exit-on-write-error", *args],
                          capture_output=True, shell=False, timeout=timeout,
                          check=False).stdout
```

### 6.2 Verbs (deliberately small — ~14)

`observe · tap · swipe · long_press · drag · type · key · scroll · launch · clipboard_get/set · back/home/recents · app_reset · device_prepare · doctor`

Notable behaviours:

- **`tap(x, y, w, h)`** — coordinates are passed in the **image space** the model saw; the harness records the scale factor alongside the frame and rescales to device pixels. (Coordinate-space passthrough — §9.5.)
- **`long_press`** uses `input motionevent DOWN/UP` (a `swipe` can't express a stationary hold).
- **`drag`** uses `input draganddrop` (a real drag sequence, not a swipe).
- **`launch(pkg, uri=None)`** tries a **deep link first** (`am start -a android.intent.action.VIEW -d "<uri>" <pkg>`), else resolves the launcher activity and `am start -S -W`. Immune to layout drift; skips multi-tap sequences.

### 6.3 Composite verbs are the point

A bare adb call costs 35–70 ms, so composites batch into **one** shell: e.g. `tap_and_observe(x,y)` fires `input tap X Y; sleep 0.4; dumpsys activity … ; dumpsys input_method …` in a single invocation. Only the image itself gets its own `exec-out`.

### 6.4 Text input & the one v1 escalation

- **ASCII:** `input text '<utf8>'` (with `%s` handling for spaces), after confirming `dumpsys input_method | grep mInputShown`.
- **Non-ASCII (Georgian, emoji): NOT SUPPORTED in v1.** *(Revised 2026-08-10 after implementation — the original plan here was wrong.)*

> **What was measured.** The intended design was to have `type()` ephemerally push `scrcpy-server`, send `SET_CLIPBOARD` + paste, and tear down. Implementation disproved it. On the reference device, in one focused field, same session:
> | Attempt | Result |
> |---|---|
> | `input text "hello"` | ✅ lands |
> | `input text "გამარჯობა"` | ❌ does not land |
> | `cmd clipboard` | ❌ "No shell command implementation" |
> | scrcpy `SET_CLIPBOARD` + paste | ❌ no effect |
> | scrcpy `INJECT_TEXT` with **plain ASCII** | ❌ no effect |
> | Real `scrcpy` client, same pushed jar | ✅ works |
>
> Because even *ASCII* injection failed through a hand-rolled client while the real scrcpy client drives the same server fine, this is **not** an Android clipboard permission boundary — it is the control-protocol handshake. That protocol is explicitly internal and version-locked, making it v2-sized work.
>
> **v1 behaviour:** `type_text()` raises an actionable `HarnessError` on non-ASCII. It never silently no-ops, because the worst outcome is an agent believing it sent a message that never arrived. **Reading Georgian is unaffected** — it arrives as UTF-8 from the accessibility tree. The two v2 routes are a Unicode IME (what Appium/Maestro do; costs zero-install) or finishing the scrcpy client (preserves zero-install, unlocks the fast path too).

### 6.5 Repair ladder (strict order — never jump to `kill-server`)

`adb reconnect offline` → `adb reconnect device` → `detach`+`attach` → `kill-server && start-server` from the pinned path → prompt replug → PnP driver diagnosis.
**`unauthorized` is a human-in-the-loop state, not a retryable error** — surface *"tap 'Always allow from this computer' on the phone."*

---

## 7. Reversible session

At `device_prepare()`: read each value with `settings get` **before** writing, journal the inverse to the on-disk ledger, then normalize:

| Setting | Set to | Why |
|---|---|---|
| `window/transition/animator_animation_scale` | `0` | Determinism; unblocks `uiautomator` idle-state |
| stay-awake while plugged | on | Session survives idle |
| screen timeout | long | Screen doesn't sleep mid-task |
| (record only, do not force) `wm size` / `density` | — | Recorded in the session header for trace portability |

On exit — including Ctrl-C via a Windows console-control handler, and on next startup if the ledger shows an unclean shutdown — replay the inverse journal. **The phone is left exactly as found.**

The session header records `ro.build.fingerprint`, `ro.product.cpu.abilist`, screen geometry, and the harness version, so a recorded trace is self-describing.

---

## 8. Safety layer

The user drives their **daily-driver phone with real accounts**, so safety is core. Two halves.

### 8.1 Protect the user from the agent

- **Irreversible-action gate.** Before an action, classify it against (a) a danger lexicon over the current tree — *Pay, Send, Confirm, Buy, Transfer, Delete, Uninstall, Erase, Factory reset* — and (b) a **package allowlist/denylist** (money & comms apps default to "confirm"). A match **blocks** the agent and raises a **Windows toast (WinRT `ToastNotification`) with Approve / Deny buttons** in Action Center. The user approves from the laptop tray without touching the phone. Policy lives in a `policy.toml` (see §8.4).
- **OTP / PII redaction by default.** Values matching OTP/PII patterns are redacted in logs and in the HTML replay, and are **not** included in what the model sees unless the user explicitly asks in that moment.
- **Kill switch.** Ctrl-C aborts the current action, runs session restore, and flushes the replay.

### 8.2 Respect the phone's security model (never defeat it)

- **FLAG_SECURE stays secure.** The black-frame detector (unique-color count < 16 **or** Shannon entropy < 1.0 bit, cross-checked with `dumpsys window | grep FLAG_SECURE`) marks the frame `CAPTURE_PROTECTED`, **does not send the image**, and returns the tree + a hint ("likely a banking/OTP/DRM screen; use the tree or ask the human"). We never select a capture path *because* it evades FLAG_SECURE.
- **No anti-detection.** We never hide `adb_enabled`, never spoof Play Integrity / SafetyNet, never evade an app's own debugging checks. If an app declines to be automated, that is respected.

> These two rules are the project's public posture and are non-negotiable: **android-harness respects the phone's security boundaries.** This is what makes it safe to open-source.

### 8.3 Ghost-tap verification

After every tap, diff the tree/frame hash. No change ⇒ the tap didn't land; auto-diagnose in order: (a) OEM "USB debugging (Security settings)" off, (b) coordinate-space mismatch, (c) node was a merged Compose parent. Report the **cause**, not "tap failed."

### 8.4 `policy.toml` (enforced in the core, not the prompt)

```toml
[gate]
mode = "confirm"                       # off | confirm | dry-run
danger_lexicon = ["pay","send","confirm","buy","transfer",
                  "delete","uninstall","erase","factory reset"]
[packages]
confirm = ["*bank*","com.*.wallet","*.messaging","com.android.vending"]
deny    = []                           # never touch
[redaction]
patterns = ["\\b\\d{4,8}\\b otp", "email", "iban", "card"]
```

Enforcement points: every `tap`/`type`/`launch` passes through the gate; every perception result passes through redaction; every step passes through the replay recorder.

---

## 9. Differentiators

1. **Coordinate-space passthrough** — model coordinates sent verbatim with the image dimensions; the harness (Tier 0: recorded scale factor) does the rescale. Kills the rotation/downscaling bug class.
2. **A perception ladder with a published price list** — every observation reports `{rung, ms, est_tokens}` and a per-step token ceiling is enforced. No other Android agent does this.
3. **The floor is provably enough** — no verb exists only in the fast path; CI proves the full task suite passes with accelerators forced off. An Android release that revokes shell hidden-API privileges costs latency, not function.
4. **Windows is a first-class host** — PS byte corruption, pty `0x0d`, MSYS path rewriting, adb server-ownership race, PnP→serial mapping, USB selective suspend: each a silent unreproducible failure elsewhere, each a one-line `doctor` check here.
5. **A reversible session with a rollback ledger** — nothing else leaves the phone the way it found it.

---

## 10. Out-of-the-box ideas (v1 unless marked)

1. **Windows-native OCR, zero deps** — `Windows.Media.Ocr`, offline, in-box: rung 4 with no Tesseract, no model download, no cloud call, no license question. Where phone-harness needed macOS Vision, Windows hands us the equivalent for free. **English-only on this host (measured — see §5);** Georgian arrives via the tree, not OCR. **(v1)**
2. **Black-frame / capture-protection as a first-class outcome** — §8.2. **(v1)**
3. **The coordinate contract** — geometry normalized + recorded so a trace recorded on one phone replays on another. **(v1 records; replay-portability v2)**
4. **Agent-extensible deep-link cookbook** (`links.toml`) — the agent appends every working deep link it discovers; next session starts there. phone-harness's editable-helper idea applied to *knowledge*. **(v1)**
5. **Screen-settled detection instead of `sleep()`** — §5 rule 3. **(v1)**
6. **Ghost-tap verification** — §8.3. **(v1)**
7. **Windows toast as the human-in-the-loop channel** — §8.1. **(v1)**
8. **Two-display safe mode** — agent gets its own virtual display; the human keeps using the phone. **(v2, needs scrcpy sidecar)**
9. **Self-contained HTML session replay** — one scrubbable HTML file per run (frames base64-inlined + action + tree-delta); the artifact you open when the agent did something inexplicable, and the eval substrate for free. **(v1)**
10. **Physical topology naming via Windows PnP** — map `InstanceId`→serial and hub port so `doctor` says "hub-1 port-9 has no driver bound," not "no devices." **(v1 doctor)**

---

## 11. What NOT to build, and why (YAGNI)

- **No Tier-1 dependency in v1** (except §6.4 ephemeral clipboard) — ship the honest floor first.
- **No AccessibilityService APK** — Android 17 Advanced Protection blocks non-a11y apps from that API; Play's `isAccessibilityTool` gate; the one privilege you can't restore from `adb shell`.
- **No MediaProjection** — per-session consent, mandatory foreground service, status-bar kill chip, and it **stops when the screen locks**.
- **No Appium / uiautomator2-server / instrumentation** — supervisor-less on-device process; the canonical "instrumentation process is not running (probably crashed)" is the exact unattended failure that hurts most.
- **No minicap/minitouch/STF** — native binaries against AOSP internals + a helper APK; dominated for a Windows/Python harness.
- **No root/Magisk** — Play Store images can't `adb root` anyway; rooting trades away the Play Integrity real tasks need.
- **No emulator gRPC** — `adb -s emulator emu <cmd>` covers geo/sms/gsm/power/rotate/snapshot with no auth dance.
- **No raw-framebuffer capture** — measured 3× slower than PNG on USB 2.0.
- **No multi-device orchestration / scheduler / web UI** — one phone, one serial, one session. Multi-device is `for serial in serials: harness(serial)` when someone needs it.
- **No cloud farms** — metered per-device-minute against LLM think-time is the wrong direction.
- **No WSA / Waydroid-on-WSL2 / redroid-on-WSL2 / WSL2 control plane** — dead or dependent on a custom WSL kernel Windows Update will silently replace; it will look like our bug.
- **No `scrcpy-client` (PyPI) or Python scrcpy binding** — frozen at server 1.20 (Nov 2022). When Tier 1 lands, vendor the exact `scrcpy-server` jar + SHA-256 and write ~150 lines of `struct.pack` for the handful of opcodes.

---

## 12. Repo hygiene (private now → OSS later)

Clean from commit #1 so nothing must be scrubbed before going public:

- **Never committed:** device serials, package names of the user's apps, screenshots, captured trees, `policy.toml` with real allowlists, the reversible-session ledger, run/replay folders, the vendored `adb.exe`/`AdbWinApi.dll` binaries. All gitignored; each has a committed `.example`.
- **Local device profile** (`config/device-profile.toml`, gitignored) holds the serial and pinned adb path; `config/device-profile.example.toml` is the template.
- **License:** MIT.
- **Attribution:** when Tier 1 lands, the vendored `scrcpy-server` (Apache-2.0) is attributed in a `THIRD_PARTY.md` with its pinned version and SHA-256.
- **Own implementation throughout** — inspiration from phone-harness is credited in the README; no code is copied.

---

## 13. Success criteria for v1

1. ✅ `doctor` verifies the entire chain (pinned adb, device authorized, path-rewrite canary, screencap signature, OCR availability) in one command.
2. ✅ On the reference device, the agent completes a full **read → decide → tap → verify** loop end to end. *(Typing is ASCII-only — see §6.4.)*
3. ✅ Every `observe()` returns a correct cost receipt; default step stays under the ceiling (measured: rung 1 = 834 tokens).
4. ✅ An irreversible action is correctly gated and blocks on human approval.
5. ✅ The session ledger restores every changed setting after a normal exit **and** after a simulated crash (verified `1.0 → 0 → 1.0`).
6. ✅ A run produces a self-contained HTML replay with OTP/PII redacted.
7. ✅ Every verb works on pure ADB with no accelerator (the floor is the whole product).

All seven verified by `tests/test_acceptance.py -m device` (8 passed).
```
