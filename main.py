"""Entry point for ExposureTracer (PyQt5 desktop GUI by default, CLI when args provided)."""

from __future__ import annotations

import os
import sys


def _attach_parent_console_if_needed() -> None:
    """When frozen with --noconsole and invoked from PowerShell/cmd with CLI args, attach stdout."""
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        import ctypes

        if ctypes.windll.kernel32.AttachConsole(-1):
            sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace")
            sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace")
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    # No arguments or explicit --gui launches the real-time PyQt5 Desktop GUI
    if not args or args[0] == "--gui":
        initial_repo = args[1] if (len(args) >= 2 and not args[1].startswith("-")) else ""
        from exposuretracer.gui import launch_gui

        return launch_gui(initial_repo=initial_repo)

    _attach_parent_console_if_needed()
    from exposuretracer.cli import main as cli_main

    return cli_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
