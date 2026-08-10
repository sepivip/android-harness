import pytest

pytest.importorskip("mcp", reason="mcp extra not installed")

from android_harness.mcp_server import TOOL_NAMES, build_server  # noqa: E402


@pytest.fixture
def sandbox(monkeypatch, tmp_path):
    """A throwaway cwd with a valid device profile and no real device."""
    config = tmp_path / "config"
    config.mkdir()
    fake_adb = tmp_path / "adb.exe"
    fake_adb.write_bytes(b"")
    (config / "device-profile.toml").write_text(
        f"""
[adb]
exe = {str(fake_adb)!r}
[device]
serial = "TESTSERIAL"
name = "test"
[capture]
long_edge = 1092
""",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_exposes_the_documented_verb_surface():
    for expected in (
        "observe",
        "tap",
        "tap_text",
        "type_text",
        "launch",
        "swipe",
        "key",
        "back",
        "home",
        "doctor",
    ):
        assert expected in TOOL_NAMES, f"{expected} missing from MCP tools"


def test_tool_names_are_unique():
    assert len(TOOL_NAMES) == len(set(TOOL_NAMES))


def _tools(server):
    import anyio

    return anyio.run(server.list_tools)


def test_build_server_registers_every_declared_tool(sandbox):
    """The declared surface and the registered surface must not drift apart."""
    registered = {t.name for t in _tools(build_server(prepare_device=False))}
    assert set(TOOL_NAMES) == registered


def test_every_tool_is_documented(sandbox):
    """Descriptions are the model's only guide to a verb; none may be blank."""
    for tool in _tools(build_server(prepare_device=False)):
        assert tool.description and tool.description.strip(), tool.name


def test_teardown_is_exposed(sandbox):
    server = build_server(prepare_device=False)
    assert callable(server.android_harness_teardown)


def test_build_server_touches_no_device_when_not_preparing(sandbox):
    """prepare_device=False must not run adb: the fake adb.exe cannot execute."""
    build_server(prepare_device=False)  # would raise if adb were invoked
