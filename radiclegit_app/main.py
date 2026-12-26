"""Main entrypoint for RadicleGIT desktop & web modes."""

from __future__ import annotations

import argparse
import os
import signal
import sys
import webbrowser

from .server import AppContext, start_server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="radiclegit",
        description="RadicleGIT — GitHub Desktop-style client with complete Git & Radicle CLI parity",
    )
    parser.add_argument("--web", action="store_true", help="Run in browser/HTTP server mode instead of native GTK4 window")
    parser.add_argument("--no-browser", action="store_true", help="In --web mode, do not automatically open a browser tab")
    parser.add_argument("--port", type=int, default=0, help="Local port to bind (default: ephemeral free port, or 8788 in --web)")
    parser.add_argument("--repo", type=str, default=None, help="Initial local Git/Radicle repository path to open")
    args = parser.parse_args(argv)

    ctx = AppContext()

    # If --repo was given, or cwd is a Git repo and no repo is active yet, register it
    initial_repo = args.repo
    if not initial_repo and not ctx.state.get().get("active_repo"):
        cwd = os.getcwd()
        if ctx.git.is_git_repo(cwd):
            initial_repo = cwd
    if initial_repo:
        root = ctx.git.repo_root(os.path.abspath(os.path.expanduser(initial_repo)))
        if root:
            ctx.state.add_repository(root)

    port = args.port or (8788 if args.web else 0)
    server, actual_port = start_server(ctx, host="127.0.0.1", port=port)
    url = f"http://127.0.0.1:{actual_port}"

    if args.web:
        print(f"RadicleGIT running at {url}", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        stop = False

        def _sig(_signum, _frame):
            nonlocal stop
            stop = True
            server.shutdown()

        signal.signal(signal.SIGINT, _sig)
        signal.signal(signal.SIGTERM, _sig)
        try:
            while not stop:
                signal.pause()
        except (KeyboardInterrupt, AttributeError):
            server.shutdown()
        return 0

    try:
        from .desktop import run_desktop_window

        def _set_picker(fn):
            ctx.folder_picker = fn

        rc = run_desktop_window(url, _set_picker)
        server.shutdown()
        return rc
    except Exception as exc:
        print(f"Native GTK4/WebKit6 window unavailable ({exc}); falling back to browser at {url}", file=sys.stderr)
        webbrowser.open(url)
        try:
            signal.pause()
        except KeyboardInterrupt:
            pass
        server.shutdown()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
