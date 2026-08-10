from android_harness import toast


def test_approve_fails_closed_when_nobody_can_answer(monkeypatch):
    """Unattended runs must refuse irreversible actions, never auto-approve."""
    monkeypatch.setattr(toast, "notify", lambda *a, **k: True)

    class NotATty:
        def isatty(self):
            return False

    monkeypatch.setattr(toast.sys, "stdin", NotATty())
    assert toast.approve("t", "b") is False


def test_approve_returns_true_only_on_explicit_yes(monkeypatch):
    monkeypatch.setattr(toast, "notify", lambda *a, **k: True)

    class Tty:
        def isatty(self):
            return True

    monkeypatch.setattr(toast.sys, "stdin", Tty())

    for reply, expected in [("y", True), ("yes", True), ("YES", True),
                            ("", False), ("n", False), ("maybe", False)]:
        monkeypatch.setattr("builtins.input", lambda _p, _r=reply: _r)
        assert toast.approve("t", "b") is expected, reply


def test_approve_treats_interrupt_as_refusal(monkeypatch):
    monkeypatch.setattr(toast, "notify", lambda *a, **k: True)

    class Tty:
        def isatty(self):
            return True

    monkeypatch.setattr(toast.sys, "stdin", Tty())

    def boom(_prompt):
        raise KeyboardInterrupt

    monkeypatch.setattr("builtins.input", boom)
    assert toast.approve("t", "b") is False


def test_toast_body_is_xml_escaped():
    assert toast._escape_xml('a & b <c> "d"') == "a &amp; b &lt;c&gt; &quot;d&quot;"
