"""Agent-editable helpers, auto-loaded into every script's namespace.

Write functions you wish existed here. They persist across runs and are
available by name in the next script with no import.

Everything from the harness namespace (observe, tap_text, launch, wait_stable,
...) is already in scope when this file runs, so helpers can call them directly.

Example — delete or replace freely:

    def open_and_read(package, uri=None):
        launch(package, uri)
        wait_stable()
        return observe(rung=2).compact
"""
