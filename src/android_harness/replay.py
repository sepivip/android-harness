"""One self-contained HTML file per run: what the agent saw, did, and changed.

This is the artifact you open when the agent did something inexplicable, and it
doubles as the evaluation substrate. Everything is inlined -- no external URLs,
no network at view time -- so it opens offline and survives being emailed as a
single file.

Everything passing through here is redacted first: a replay is exactly the
place an OTP would otherwise be preserved forever.
"""

from __future__ import annotations

import base64
import html
import json
import pathlib
from dataclasses import dataclass, field

from .safety import Policy, redact

_HEAD = """<!doctype html>
<meta charset="utf-8">
<title>android-harness replay</title>
<style>
 :root{color-scheme:dark}
 body{font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;margin:0;
      background:#111;color:#eee}
 header{padding:16px 20px;background:#1b1b1b;border-bottom:1px solid #333;
        position:sticky;top:0}
 header b{color:#7fd1ff}
 .step{display:flex;gap:16px;padding:16px 20px;border-bottom:1px solid #222}
 .step img{max-width:240px;border:1px solid #333;border-radius:6px;
           align-self:flex-start}
 .meta{flex:1;min-width:0}
 .action{font-weight:600;color:#7fd1ff}
 .detail{white-space:pre-wrap;word-break:break-word;margin-top:2px}
 .receipt{color:#8a8a8a;font-size:12px;margin-top:6px;font-family:ui-monospace,
          Consolas,monospace}
 .flag{color:#ffb454}
</style>
"""


@dataclass
class Step:
    index: int
    action: str
    detail: str
    receipt: dict = field(default_factory=dict)
    png_b64: str | None = None
    flag: str = ""


class Recorder:
    def __init__(self, run_dir: pathlib.Path, policy: Policy) -> None:
        self.run_dir = pathlib.Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.policy = policy
        self.steps: list[Step] = []

    def record(
        self,
        action: str,
        detail: str,
        observation=None,
        png: bytes | None = None,
    ) -> None:
        receipt: dict = {}
        flag = ""
        frame_png = png
        if observation is not None:
            r = observation.receipt
            receipt = {
                "rung": r.rung,
                "ms": r.ms,
                "est_tokens": r.est_tokens,
                "degraded_from": r.degraded_from,
            }
            if observation.capture_protected:
                flag = "CAPTURE_PROTECTED — screen is FLAG_SECURE, image withheld"
            elif frame_png is None and observation.frame is not None:
                frame_png = observation.marked_png or observation.frame.png
        self.steps.append(
            Step(
                index=len(self.steps),
                action=action,
                detail=redact(self.policy, detail),
                receipt=receipt,
                png_b64=base64.b64encode(frame_png).decode() if frame_png else None,
                flag=flag,
            )
        )

    def write_html(self, name: str = "replay.html") -> pathlib.Path:
        total = sum(s.receipt.get("est_tokens", 0) for s in self.steps)
        parts = [
            _HEAD,
            f"<header><b>android-harness replay</b> — {len(self.steps)} steps, "
            f"~{total} perception tokens</header>",
        ]
        for step in self.steps:
            img = (
                f'<img src="data:image/png;base64,{step.png_b64}" '
                f'alt="step {step.index}">'
                if step.png_b64
                else ""
            )
            receipt = (
                f'<div class="receipt">{html.escape(json.dumps(step.receipt))}</div>'
                if step.receipt
                else ""
            )
            flag = f'<div class="flag">{html.escape(step.flag)}</div>' if step.flag else ""
            parts.append(
                f'<div class="step">{img}<div class="meta">'
                f'<div class="action">{step.index}. {html.escape(step.action)}</div>'
                f'<div class="detail">{html.escape(step.detail)}</div>'
                f"{flag}{receipt}</div></div>"
            )
        out = self.run_dir / name
        out.write_text("\n".join(parts), encoding="utf-8")
        return out
