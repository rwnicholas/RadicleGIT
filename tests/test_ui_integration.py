"""Real interactive UI integration tests driving RadicleGIT inside GTK4 + WebKitGTK 6.0.

Runs against a private Xwayland display (so no window appears on the user's desktop)
and a hermetic isolated RAD_HOME + Git repository. Every test clicks real DOM controls,
fills real inputs/modals, asserts rendered UI state AND real on-disk Git/Radicle state,
and fails if any JavaScript runtime error or unhandled rejection occurs.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path
from typing import Any, Optional

from radiclegit_app.server import start_server
from tests.rad_fixture import IsolatedRadicleEnv, has_rad_cli


def _can_run_webkit_ui_tests() -> bool:
    if shutil.which("Xwayland") is None and not os.environ.get("DISPLAY"):
        return False
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("WebKit", "6.0")
        from gi.repository import Gtk, WebKit  # noqa: F401
        return True
    except Exception:
        return False


def _pick_free_x_display() -> int:
    for d in range(91, 99):
        if not os.path.exists(f"/tmp/.X{d}-lock") and not os.path.exists(f"/tmp/.X11-unix/X{d}"):
            return d
    return 97


class WebKitUIDriver:
    """In-process GTK4 + WebKitGTK 6.0 browser driver using evaluate_javascript."""

    def __init__(self) -> None:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("WebKit", "6.0")
        from gi.repository import GLib, Gtk, WebKit

        self.GLib = GLib
        self.Gtk = Gtk
        self.WebKit = WebKit

        Gtk.init()
        self.win = Gtk.Window(title="RadicleGIT-UITest")
        self.win.set_default_size(1360, 860)

        settings = WebKit.Settings()
        settings.set_enable_javascript(True)
        self.wv = WebKit.WebView(settings=settings)
        self.wv.set_vexpand(True)
        self.wv.set_hexpand(True)
        self.win.set_child(self.wv)
        self.win.present()

    def close(self) -> None:
        try:
            self.win.close()
        except Exception:
            pass
        self._pump(0.1)

    def _pump(self, seconds: float = 0.05) -> None:
        ctx = self.GLib.MainContext.default()
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            while ctx.pending():
                ctx.iteration(False)
            time.sleep(0.01)

    def load(self, url: str, timeout: float = 15.0) -> None:
        loop = self.GLib.MainLoop()
        state = {"done": False}

        def on_changed(_wv, evt) -> None:
            if evt == self.WebKit.LoadEvent.FINISHED:
                state["done"] = True
                if loop.is_running():
                    loop.quit()

        hid = self.wv.connect("load-changed", on_changed)
        tid = self.GLib.timeout_add(int(timeout * 1000), lambda: (loop.quit(), False)[1])
        self.wv.load_uri(url)
        loop.run()
        self.wv.disconnect(hid)
        self.GLib.source_remove(tid)
        if not state["done"]:
            raise TimeoutError(f"Timed out loading {url}")

        # Install JS runtime error trap
        self.exec_js("""
            window.__rgErrors = window.__rgErrors || [];
            if (!window.__rgTrapInstalled) {
                window.__rgTrapInstalled = true;
                window.addEventListener('error', (e) => {
                    window.__rgErrors.push('error: ' + (e.message || String(e)));
                });
                window.addEventListener('unhandledrejection', (e) => {
                    window.__rgErrors.push('unhandledrejection: ' + String(e.reason));
                });
                const origErr = console.error.bind(console);
                console.error = (...args) => {
                    window.__rgErrors.push('console.error: ' + args.map(String).join(' '));
                    origErr(...args);
                };
            }
            return true;
        """)

    def eval_js(self, expr: str, timeout: float = 10.0) -> Any:
        wrapped = f"JSON.stringify((() => {{ return ({expr}); }})())"
        loop = self.GLib.MainLoop()
        out: dict[str, Any] = {"ok": False, "val": None, "err": None}

        def on_done(webview, res) -> None:
            try:
                js_val = webview.evaluate_javascript_finish(res)
                if js_val is None or js_val.is_undefined() or js_val.is_null():
                    out["val"] = None
                else:
                    s = js_val.to_string()
                    out["val"] = json.loads(s) if s and s != "undefined" else None
                out["ok"] = True
            except Exception as exc:
                out["err"] = str(exc)
            finally:
                if loop.is_running():
                    loop.quit()

        tid = self.GLib.timeout_add(int(timeout * 1000), lambda: (loop.quit(), False)[1])
        self.wv.evaluate_javascript(wrapped, -1, None, None, None, on_done)
        loop.run()
        self.GLib.source_remove(tid)
        if not out["ok"]:
            raise RuntimeError(f"JS eval failed for `{expr[:140]}`: {out['err']}")
        return out["val"]

    def exec_js(self, statements: str, timeout: float = 10.0) -> Any:
        return self.eval_js(f"(() => {{ {statements} }})()", timeout=timeout)

    def wait_for(self, predicate_js: str, timeout: float = 12.0, desc: str = "") -> Any:
        deadline = time.monotonic() + timeout
        last_val = None
        while time.monotonic() < deadline:
            last_val = self.eval_js(predicate_js)
            if last_val:
                return last_val
            self._pump(0.08)
        raise AssertionError(f"Timed out waiting for UI condition ({desc or predicate_js}): last={last_val!r}")

    def click(self, selector: str, timeout: float = 8.0) -> None:
        sel = json.dumps(selector)
        self.wait_for(
            f"(() => {{ const el = document.querySelector({sel}); return Boolean(el && !el.disabled && el.offsetParent !== null); }})()",
            timeout=timeout,
            desc=f"clickable {selector}",
        )
        self.exec_js(f"document.querySelector({sel}).click(); return true;")
        self._pump(0.08)

    def fill(self, selector: str, value: str, timeout: float = 8.0) -> None:
        sel = json.dumps(selector)
        val = json.dumps(value)
        self.wait_for(f"Boolean(document.querySelector({sel}))", timeout=timeout, desc=f"input {selector}")
        self.exec_js(f"""
            const el = document.querySelector({sel});
            el.focus();
            el.value = {val};
            el.dispatchEvent(new Event('input', {{ bubbles: true }}));
            el.dispatchEvent(new Event('change', {{ bubbles: true }}));
            return true;
        """)
        self._pump(0.05)

    def text(self, selector: str) -> str:
        sel = json.dumps(selector)
        return self.eval_js(f"(document.querySelector({sel})?.textContent || '').trim()") or ""

    def assert_no_errors(self, tc: unittest.TestCase) -> None:
        errs = self.eval_js("window.__rgErrors || []") or []
        tc.assertEqual(errs, [], f"JavaScript runtime errors detected in UI: {errs}")


@unittest.skipUnless(_can_run_webkit_ui_tests(), "GTK4 + WebKitGTK 6.0 + Xwayland required for UI integration tests")
class TestWebKitUIIntegration(unittest.TestCase):
    """End-to-end interactive UI tests running the live app inside WebKitGTK 6.0."""

    _xwayland_proc: Optional[subprocess.Popen] = None
    _orig_display: Optional[str] = None
    _orig_gdk_backend: Optional[str] = None
    driver: WebKitUIDriver
    env: IsolatedRadicleEnv
    server: Any
    port: int
    base_url: str

    @classmethod
    def setUpClass(cls) -> None:
        cls._orig_display = os.environ.get("DISPLAY")
        cls._orig_gdk_backend = os.environ.get("GDK_BACKEND")

        # On a live Wayland desktop, launch a private Xwayland display so test windows
        # never appear on the user's screen. Under xvfb-run / headless X11, reuse DISPLAY.
        if os.environ.get("WAYLAND_DISPLAY") and shutil.which("Xwayland"):
            disp = _pick_free_x_display()
            cls._xwayland_proc = subprocess.Popen(
                ["Xwayland", f":{disp}", "-geometry", "1360x860"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            os.environ["DISPLAY"] = f":{disp}"
            os.environ["GDK_BACKEND"] = "x11"
            time.sleep(1.0)

        cls.env = IsolatedRadicleEnv(init_rad_repo=has_rad_cli(), passphrase="ui-test-pass")
        cls.server, cls.port = start_server(cls.env.ctx, host="127.0.0.1", port=0)
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.driver = WebKitUIDriver()
        cls.driver.load(cls.server.launch_url)
        cls.driver.wait_for(
            "document.getElementById('tb-repo-name')?.textContent.includes('demo-project')",
            timeout=15.0,
            desc="initial bootstrap render",
        )
        # Verify ?token= was scrubbed from URL bar and meta tag was removed from DOM
        assert "token=" not in (cls.driver.eval_js("window.location.search") or "")
        assert cls.driver.eval_js("document.querySelector('meta[name=\"radiclegit-token\"]') === null")

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            cls.driver.close()
        except Exception:
            pass
        try:
            cls.server.shutdown()
            cls.server.server_close()
        except Exception:
            pass
        try:
            cls.env.cleanup()
        except Exception:
            pass
        if cls._xwayland_proc and cls._xwayland_proc.poll() is None:
            cls._xwayland_proc.terminate()
            try:
                cls._xwayland_proc.wait(timeout=3)
            except Exception:
                cls._xwayland_proc.kill()
        if cls._orig_display is not None:
            os.environ["DISPLAY"] = cls._orig_display
        elif "DISPLAY" in os.environ:
            del os.environ["DISPLAY"]
        if cls._orig_gdk_backend is not None:
            os.environ["GDK_BACKEND"] = cls._orig_gdk_backend
        elif "GDK_BACKEND" in os.environ:
            del os.environ["GDK_BACKEND"]

    def setUp(self) -> None:
        self.driver.exec_js("window.__rgErrors = []; return true;")

    def tearDown(self) -> None:
        self.driver.assert_no_errors(self)

    def test_01_topbar_chrome_theme_and_dark_select_regression(self) -> None:
        d = self.driver
        self.assertEqual(d.text("#tb-repo-name"), "demo-project")
        self.assertEqual(d.text("#tb-branch-name"), "main")
        if has_rad_cli():
            self.assertEqual(d.text("#tb-repo-rad-badge"), "RAD")

        # Verify dark theme is active and <select> elements have dark background (regression test!)
        self.assertEqual(d.eval_js("document.documentElement.getAttribute('data-theme')"), "dark")
        d.click(".nav-item[data-tab='settings']")
        d.wait_for("Boolean(document.getElementById('gi-mode'))", desc="settings select visible")
        select_style = d.eval_js("""(() => {
            const el = document.getElementById('gi-mode');
            const cs = getComputedStyle(el);
            return { bg: cs.backgroundColor, color: cs.color, appearance: cs.appearance || cs.webkitAppearance };
        })()""")
        # Must NOT be white rgb(255, 255, 255)
        self.assertNotEqual(select_style["bg"], "rgb(255, 255, 255)")
        self.assertEqual(select_style["bg"], "rgb(10, 14, 20)")

        # Toggle theme dark -> light -> dark
        d.click("#btn-theme-toggle")
        self.assertEqual(d.eval_js("document.documentElement.getAttribute('data-theme')"), "light")
        d.click("#btn-theme-toggle")

        # Verify toast notification popup has a working close button
        d.exec_js("RG.toast('Dismissible notice', 'info', 'extra detail'); return true;")
        d.wait_for("Boolean(document.querySelector('#toast-stack .toast .toast-close'))", desc="toast close button rendered")
        d.click("#toast-stack .toast .toast-close")
        d.wait_for("document.querySelectorAll('#toast-stack .toast').length === 0", desc="toast dismissed via close button")

        # Verify Open dialog includes "Open Webpage on Radicle (Browser)" with resolved explorer URL
        if has_rad_cli():
            d.click("#btn-open-external")
            d.wait_for("Boolean(document.getElementById('ext-rad-web'))", desc="Open Webpage on Radicle button rendered")
            d.wait_for("document.getElementById('ext-rad-url')?.textContent.startsWith('https://')", desc="Radicle explorer URL resolved")
            d.click("#modal-close")
        self.assertEqual(d.eval_js("document.documentElement.getAttribute('data-theme')"), "dark")

    def test_02_changes_diff_hunk_stage_commit_undo_and_discard_selected(self) -> None:
        d = self.driver
        d.click(".nav-item[data-tab='changes']")
        d.wait_for("document.querySelector('#workspace')?.textContent.includes('Working tree clean')", desc="clean tree")

        # Modify app.py and create an untracked file on disk
        (self.env.repo_dir / "app.py").write_text("def greet():\n    return 'hello ui test'\n", encoding="utf-8")
        (self.env.repo_dir / "temp_note.txt").write_text("temporary note\n", encoding="utf-8")
        d.click("#btn-refresh-all")

        d.wait_for("document.querySelectorAll('#changes-file-list .file-row').length === 2", desc="2 changed files")
        self.assertEqual(d.text("#nav-changes-badge"), "2")

        # Click app.py row and verify unified & split diff render
        d.exec_js("""
            const rows = [...document.querySelectorAll('#changes-file-list .file-row')];
            const target = rows.find(r => r.textContent.includes('app.py'));
            target.click();
            return true;
        """)
        d.wait_for("document.querySelector('#changes-diff-container')?.textContent.includes('hello ui test')", desc="diff rendered")

        # Toggle Split diff mode and back to Unified
        d.click("#btn-diff-split")
        d.wait_for("document.querySelector('#btn-diff-split')?.classList.contains('btn-primary')", desc="split active")
        d.click("#btn-diff-unified")
        d.wait_for("document.querySelector('#btn-diff-unified')?.classList.contains('btn-primary')", desc="unified active")

        # Click Stage Hunk button inside the diff viewer!
        d.click("[data-act='stage-hunk']")
        d.wait_for("document.querySelector('#changes-file-list input[type=checkbox]:checked') !== null", desc="hunk staged")

        # Commit staged change via UI
        d.fill("#commit-summary", "UI test commit")
        d.fill("#commit-desc", "Committed directly through WebKitGTK UI test")
        d.click("#btn-do-commit")

        d.wait_for("document.querySelectorAll('#changes-file-list .file-row').length === 1", desc="only temp_note remains")
        self.assertEqual(self.env.ctx.git.get_commit_detail(str(self.env.repo_dir), "HEAD")["subject"], "UI test commit")

        # Undo last commit via UI Undo button
        d.click("#btn-undo-commit")
        d.wait_for("document.querySelectorAll('#changes-file-list .file-row').length === 2", desc="undone commit restored app.py")

        # Stage All, then click Discard Selected (2) and confirm modal!
        d.click("#btn-stage-all")
        d.wait_for("document.getElementById('btn-discard-selected')?.textContent.includes('(2)')", desc="2 selected for discard")
        d.click("#btn-discard-selected")
        d.wait_for("!document.getElementById('modal-backdrop').classList.contains('hidden')", desc="discard confirm modal")
        d.click("#modal-footer .btn-danger")

        d.wait_for("document.querySelector('#workspace')?.textContent.includes('Working tree clean')", desc="discarded all selected")
        self.assertFalse((self.env.repo_dir / "temp_note.txt").exists())
        self.assertIn("return 'hello'", (self.env.repo_dir / "app.py").read_text(encoding="utf-8"))

    def test_03_history_branches_tags_remotes_and_stash_ui(self) -> None:
        d = self.driver
        # Switch to History tab, verify commit renders, create branch via "Branch Here" modal
        d.click(".nav-item[data-tab='history']")
        d.wait_for("document.querySelectorAll('#hist-list .commit-row').length >= 1", desc="history commits loaded")
        d.wait_for("document.querySelector('#hist-detail')?.textContent.includes('Initial commit')", desc="commit detail loaded")

        d.click("#btn-c-branch")
        d.wait_for("Boolean(document.getElementById('new-br-name'))", desc="branch modal")
        d.fill("#new-br-name", "feat/ui-branch")
        d.click("#modal-footer .btn-primary")
        d.wait_for("document.getElementById('tb-branch-name')?.textContent === 'feat/ui-branch'", desc="switched to feat/ui-branch")

        # Switch to Branches tab -> Tags subtab -> create tag via modal
        d.click(".nav-item[data-tab='branches']")
        d.wait_for("document.querySelector('#br-content')?.textContent.includes('feat/ui-branch')", desc="branches listed")
        d.click(".subtab[data-st='tags']")
        d.click("#btn-create-tag")
        d.fill("#t-name", "v0.0.1-ui")
        d.fill("#t-msg", "UI created tag")
        d.click("#modal-footer .btn-primary")
        d.wait_for("document.querySelector('#br-content')?.textContent.includes('v0.0.1-ui')", desc="tag appears in table")

        # Switch to Remotes subtab
        d.click(".subtab[data-st='remotes']")
        d.wait_for("document.querySelector('#br-content')?.textContent.includes('Git Remotes')", desc="remotes tab rendered")
        if has_rad_cli():
            self.assertIn("Radicle", d.text("#br-content"))

            # Verify Remote & Radicle Peer Branches has Rebase onto action and works on rad/main
            d.click(".subtab[data-st='branches']")
            d.wait_for("Boolean(document.querySelector('#br-content [data-ba=\"rebase\"][data-n=\"rad/main\"]'))", desc="remote rad/main rebase button rendered")
            d.click('#br-content [data-ba="rebase"][data-n="rad/main"]')
            d.wait_for("document.getElementById('toast-stack')?.textContent.includes('Rebased onto rad/main')", desc="rebased onto rad/main toast")
            d.wait_for("Boolean(document.querySelector('#br-content [data-ba=\"rebase\"][data-n=\"rad/main\"]'))", desc="branches refreshed after rebase")

        # Switch back to main via Topbar Branch Popover!
        d.click("#btn-branch-picker")
        d.wait_for("!document.getElementById('branch-popover').classList.contains('hidden')", desc="branch popover open")
        d.click("#branch-popover [data-co='main']")
        d.wait_for("document.getElementById('tb-branch-name')?.textContent === 'main'", desc="switched back to main")

    @unittest.skipUnless(has_rad_cli(), "rad CLI not installed")
    def test_04_radicle_patches_full_ui_workflow(self) -> None:
        d = self.driver
        # Create a commit on a feature branch to open as a Radicle patch
        self.assertTrue(self.env.ctx.git.create_branch(str(self.env.repo_dir), "feat/ui-patch", checkout=True).ok)
        (self.env.repo_dir / "app.py").write_text("def greet():\n    return 'hello from patch'\n", encoding="utf-8")
        self.assertTrue(self.env.ctx.git.stage_files(str(self.env.repo_dir), ["app.py"]).ok)
        self.assertTrue(self.env.ctx.git.commit(str(self.env.repo_dir), "Patch commit from UI test").ok)

        d.click(".nav-item[data-tab='patches']")
        d.wait_for("Boolean(document.getElementById('btn-new-patch'))", desc="patches view loaded")

        # Open New Patch modal (draft + no-sync)
        d.click("#btn-new-patch")
        d.fill("#np-title", "UI Draft Patch")
        d.fill("#np-desc", "Opened end-to-end through the WebKitGTK UI.")
        d.fill("#np-sync", "nosync")
        d.exec_js("document.getElementById('np-draft').checked = true; return true;")
        d.click("#modal-footer .btn-primary")

        d.wait_for("document.querySelector('#patch-list')?.textContent.includes('UI Draft Patch')", timeout=15.0, desc="patch listed")
        d.wait_for("Boolean(document.getElementById('pa-announce'))", timeout=10.0, desc="patch detail loaded")
        # Turn off announce checkbox for offline isolated test
        d.exec_js("document.getElementById('pa-announce').checked = false; return true;")

        # Mark Ready (draft -> open)
        d.click("#pa-ready")
        d.wait_for("document.querySelector('#patch-detail')?.textContent.includes('OPEN')", desc="patch marked open")
        d.wait_for("Boolean(document.getElementById('pa-announce'))", desc="patch detail reloaded")

        # Post comment on patch revision
        d.exec_js("document.getElementById('pa-announce').checked = false; return true;")
        d.fill("#pc-new-msg", "UI review comment on revision")
        d.click("#pc-submit")
        d.wait_for("document.querySelector('#patch-tab-body')?.textContent.includes('UI review comment on revision')", desc="comment visible")
        d.wait_for("Boolean(document.getElementById('pa-announce'))", desc="patch detail reloaded after comment")

        # Submit Accept Review via modal
        d.exec_js("document.getElementById('pa-announce').checked = false; return true;")
        d.click("#pa-review")
        d.fill("#rv-verdict", "accept")
        d.fill("#rv-msg", "Looks great from UI test")
        d.click("#modal-footer .btn-primary")
        d.wait_for("document.querySelector('#patch-tab-body')?.textContent.includes('Looks great from UI test')", desc="review visible")
        d.wait_for("Boolean(document.getElementById('pa-announce'))", desc="patch detail reloaded after review")

        # Add Label via modal
        d.exec_js("document.getElementById('pa-announce').checked = false; return true;")
        d.click("#pa-labels")
        d.fill("#pl-add", "ui-verified")
        d.click("#modal-footer .btn-primary")
        d.wait_for("document.querySelector('#patch-detail')?.textContent.includes('ui-verified')", desc="label visible")

        # Switch to Diff subtab and verify diff renders
        d.click("[data-ptab='diff']")
        d.wait_for("document.querySelector('#patch-tab-body')?.textContent.includes('hello from patch')", desc="patch diff rendered")

        # Switch to Raw CLI & COB JSON subtab
        d.click("[data-ptab='raw']")
        d.wait_for("document.querySelector('#patch-tab-body')?.textContent.includes('xyz.radicle.patch')", desc="patch raw json rendered")
        d.click("[data-ptab='discussion']")
        d.wait_for("Boolean(document.getElementById('pa-announce'))", desc="patch discussion reloaded")

        # Edit patch title, react, archive & unarchive via UI
        d.exec_js("document.getElementById('pa-announce').checked = false; return true;")
        d.click("#pa-edit")
        d.fill("#pe-title", "UI Patch Edited")
        d.fill("#pe-msg", "Edited description via UI")
        d.click("#modal-footer .btn-primary")
        d.wait_for("document.querySelector('#patch-detail')?.textContent.includes('UI Patch Edited')", desc="patch title edited")

        d.wait_for("Boolean(document.getElementById('pa-announce'))", desc="patch detail ready")
        d.exec_js("document.getElementById('pa-announce').checked = false; return true;")
        d.click("#pa-react")
        d.fill("#pr-emoji", "🚀")
        d.click("#modal-footer .btn-primary")
        d.wait_for("Boolean(document.getElementById('pa-archive'))", desc="patch detail ready after react")

        d.exec_js("document.getElementById('pa-announce').checked = false; return true;")
        d.click("#pa-archive")
        d.wait_for("document.querySelector('#patch-detail')?.textContent.includes('ARCHIVED')", desc="patch archived")
        d.wait_for("Boolean(document.getElementById('pa-unarchive'))", desc="unarchive button ready")
        d.exec_js("document.getElementById('pa-announce').checked = false; return true;")
        d.click("#pa-unarchive")
        d.wait_for("document.querySelector('#patch-detail')?.textContent.includes('OPEN')", desc="patch unarchived")

        # Switch back to main branch cleanly
        self.assertTrue(self.env.ctx.git.checkout(str(self.env.repo_dir), "main").ok)

    @unittest.skipUnless(has_rad_cli(), "rad CLI not installed")
    def test_05_radicle_issues_full_ui_workflow(self) -> None:
        d = self.driver
        d.click(".nav-item[data-tab='issues']")
        d.wait_for("Boolean(document.getElementById('btn-open-issue'))", desc="issues tab loaded")

        # Open new issue via modal
        d.click("#btn-open-issue")
        d.fill("#ni-title", "UI Integration Issue")
        d.fill("#ni-desc", "Testing issue creation and comments from UI.")
        d.fill("#ni-labels", "e2e, verified")
        d.click("#modal-footer .btn-primary")

        d.wait_for("document.querySelector('#issue-list')?.textContent.includes('UI Integration Issue')", timeout=15.0, desc="issue listed")
        d.wait_for("Boolean(document.getElementById('ia-no-announce'))", timeout=10.0, desc="issue detail loaded")
        d.exec_js("document.getElementById('ia-no-announce').checked = true; return true;")

        # Post comment, reply to comment, react to issue, edit title, and transition state to solved
        d.fill("#ic-new-msg", "Comment posted via WebKitGTK UI")
        d.click("#ic-post")
        d.wait_for("document.querySelector('#issue-detail')?.textContent.includes('Comment posted via WebKitGTK UI')", desc="issue comment visible")
        d.wait_for("Boolean(document.getElementById('ia-no-announce'))", desc="issue detail reloaded after comment")

        d.exec_js("document.getElementById('ia-no-announce').checked = true; return true;")
        d.click("[data-ic='reply']")
        d.fill("#ic-txt", "Threaded reply via UI")
        d.click("#modal-footer .btn-primary")
        d.wait_for("document.querySelector('#issue-detail')?.textContent.includes('Threaded reply via UI')", desc="issue reply visible")
        d.wait_for("Boolean(document.getElementById('ia-no-announce'))", desc="issue detail reloaded after reply")

        d.exec_js("document.getElementById('ia-no-announce').checked = true; return true;")
        d.click("#ia-react")
        d.fill("#ir-em", "🎉")
        d.click("#modal-footer .btn-primary")
        d.wait_for("Boolean(document.getElementById('ia-edit'))", desc="issue detail reloaded after react")

        d.exec_js("document.getElementById('ia-no-announce').checked = true; return true;")
        d.click("#ia-edit")
        d.fill("#ie-title", "UI Integration Issue (Edited)")
        d.click("#modal-footer .btn-primary")
        d.wait_for("document.querySelector('#issue-detail')?.textContent.includes('UI Integration Issue (Edited)')", desc="issue title edited")
        d.wait_for("Boolean(document.getElementById('ia-no-announce'))", desc="issue detail reloaded after edit")

        # Transition state to solved
        d.exec_js("document.getElementById('ia-no-announce').checked = true; return true;")
        d.fill("#ia-state", "solved")
        d.wait_for("document.querySelector('#issue-detail')?.textContent.includes('SOLVED')", desc="issue marked solved")

        # Verify persisted in real Radicle storage
        solved = self.env.ctx.rad.list_issues(rid=self.env.rid, state="solved")
        self.assertEqual(len(solved["issues"]), 1)
        self.assertEqual(solved["issues"][0]["title"], "UI Integration Issue (Edited)")

    @unittest.skipUnless(has_rad_cli(), "rad CLI not installed")
    def test_06_identity_network_settings_anonymous_git_and_cob_ui(self) -> None:
        d = self.driver

        # 1. Identity tab: overview, propose update modal, inspect modes, sync status, watch start & stop
        d.click(".nav-item[data-tab='identity']")
        d.wait_for("document.querySelector('#id-body')?.textContent.includes('demo-project')", desc="identity loaded")
        d.click("#id-propose")
        d.fill("#idu-title", "Update description via UI")
        d.fill("#idu-p-type", "xyz.radicle.project")
        d.fill("#idu-p-key", "description")
        d.fill("#idu-p-val", '"Updated from WebKit UI"')
        d.click("#modal-footer .btn-primary")
        d.wait_for("document.querySelector('#id-body')?.textContent.includes('Updated from WebKit UI')", desc="identity payload updated")

        d.click("[data-it='inspect']")
        d.wait_for("Boolean(document.querySelector('[data-im=\"visibility\"]'))", desc="inspect loaded")
        d.click("[data-im='visibility']")
        d.wait_for("document.querySelector('#id-body pre')?.textContent.includes('public')", desc="inspect visibility")
        d.click("[data-it='sync']")
        d.wait_for("document.querySelector('#id-body')?.textContent.includes('Sync Status')", desc="sync status rendered")
        d.click("[data-it='watch']")
        d.click("#btn-start-watch")
        d.wait_for("document.querySelector('#id-body')?.textContent.includes('watching')", desc="watch started")
        d.click("[data-wstop]")
        d.wait_for("document.querySelector('#id-body')?.textContent.includes('stopped')", desc="watch stopped")

        # 2. Network tab: Policies (seed + Switch Scope in-place + follow & unfollow peer via UI), Routing, Logs/Stats, DB, Inbox
        d.click(".nav-item[data-tab='network']")
        d.wait_for("Boolean(document.querySelector('[data-nt=\"policies\"]'))", desc="network loaded")
        d.click("[data-nt='policies']")
        d.wait_for("Boolean(document.getElementById('pol-nid'))", desc="policies loaded")

        # Seed active repo (prefilled in #pol-rid) with --no-fetch and toggle Switch Scope (all <-> followed)
        d.exec_js("document.getElementById('pol-nofetch').checked = true; return true;")
        d.click("#btn-seed-go")
        d.wait_for(f"Boolean(document.querySelector('[data-ps=\"scope-followed\"][data-id=\"{self.env.rid}\"]'))", desc="seeded repo with scope=all")
        d.click(f"[data-ps='scope-followed'][data-id='{self.env.rid}']")
        d.wait_for(f"Boolean(document.querySelector('[data-ps=\"scope-all\"][data-id=\"{self.env.rid}\"]'))", desc="switched scope to followed")
        d.click(f"[data-ps='scope-all'][data-id='{self.env.rid}']")
        d.wait_for(f"Boolean(document.querySelector('[data-ps=\"scope-followed\"][data-id=\"{self.env.rid}\"]'))", desc="switched scope back to all")

        peer_nid = "z6MkrLMMsiPWUcNPHcRajuMi9mDfYckSoJyPwwnknocNYPm7"
        d.fill("#pol-nid", peer_nid)
        d.fill("#pol-alias", "ui-peer")
        d.click("#btn-follow-go")
        d.wait_for("document.querySelector('#net-body')?.textContent.includes('ui-peer')", desc="peer followed in UI")
        d.click(f"[data-pf='unfollow'][data-id='{peer_nid}']")
        d.wait_for("!document.querySelector('#net-body')?.textContent.includes('ui-peer')", desc="peer unfollowed in UI")
        d.click("[data-nt='routing']")
        d.wait_for("document.querySelector('#net-body')?.textContent.includes('Routing Table')", desc="routing table rendered")
        d.click("[data-nt='logs']")
        d.wait_for("document.querySelector('#net-body')?.textContent.includes('Network & Local Metrics')", desc="logs & stats rendered")
        d.click("[data-nt='db']")
        d.wait_for("document.querySelector('#net-body')?.textContent.includes('Read-Only SQLite Inspector')", desc="node db rendered")
        d.click("[data-nt='inbox']")
        d.wait_for("document.querySelector('#net-body')?.textContent.includes('Radicle Inbox')", desc="inbox rendered")

        # 3. Settings tab: Configure Anonymous Git Identity via UI -> commit via UI -> verify zero leak!
        d.click(".nav-item[data-tab='settings']")
        d.wait_for("Boolean(document.getElementById('gi-fill-alias'))", desc="settings profile loaded")
        d.click("#gi-fill-alias")
        d.click("#gi-gen-email")
        d.fill("#gi-mode", "custom_radicle")
        d.click("#btn-save-git-identity")
        d.wait_for("document.querySelector('#set-body')?.textContent.includes('(radiclegit)')", desc="anonymous identity active")

        # Switch to Changes tab, verify live RAD ID badge, and commit a file through the UI
        d.click(".nav-item[data-tab='changes']")
        d.wait_for("document.querySelector('#btn-commit-identity')?.textContent.includes('RAD ID')", desc="RAD ID badge visible")
        self.assertIn("testbot", d.text("#btn-commit-identity"))
        self.assertIn("@users.noreply.radicle.local", d.text("#btn-commit-identity"))

        (self.env.repo_dir / "anon_ui.txt").write_text("anonymous commit from UI\n", encoding="utf-8")
        d.click("#btn-refresh-all")
        d.wait_for("document.querySelector('#changes-file-list')?.textContent.includes('anon_ui.txt')", desc="anon_ui.txt visible")
        d.fill("#commit-summary", "Anonymous UI commit")
        d.click("#btn-do-commit")
        d.wait_for("document.querySelector('#workspace')?.textContent.includes('Working tree clean')", desc="anon commit done")

        head_commit = self.env.ctx.git.get_commit_detail(str(self.env.repo_dir), "HEAD")
        self.assertEqual(head_commit["subject"], "Anonymous UI commit")
        self.assertEqual(head_commit["author_name"], "testbot")
        self.assertTrue(head_commit["author_email"].endswith("@users.noreply.radicle.local"))
        self.assertEqual(head_commit["committer_name"], "testbot")

        # 4. Settings -> Radicle Config (+ JSON Schema modal) + COB Explorer (+ Op Log)
        d.click(".nav-item[data-tab='settings']")
        d.click("[data-st='config']")
        d.wait_for("Boolean(document.getElementById('cf-raw'))", desc="config editor loaded")
        d.click("#cfg-schema-btn")
        d.wait_for("document.querySelector('#modal-body')?.textContent.includes('preferredSeeds')", desc="config schema modal rendered")
        d.click("#modal-close")
        d.click("[data-st='cob']")
        d.wait_for("Boolean(document.getElementById('cob-type'))", desc="cob explorer loaded")
        d.fill("#cob-type", "xyz.radicle.issue")
        d.click("#cob-load")
        d.wait_for("document.querySelectorAll('[data-ca=\"show\"]').length >= 1", desc="issue COB listed")
        d.click("[data-ca='show']")
        d.wait_for("document.getElementById('cob-out')?.textContent.includes('UI Integration Issue (Edited)')", desc="COB JSON shown")
        d.click("[data-ca='log']")
        d.wait_for("document.getElementById('cob-out-title')?.textContent.includes('rad cob log')", desc="COB op log shown")

        # 5. CLI Activity Drawer shows recorded commands
        d.click("#btn-cli-drawer")
        d.wait_for("!document.getElementById('cli-drawer').classList.contains('hidden')", desc="CLI drawer open")
        self.assertGreater(int(d.text("#cli-count") or "0"), 5)
        d.click("#btn-cli-close")

    def test_07_top_popovers_stash_modal_and_theme_persistence(self) -> None:
        d = self.driver
        # 1. Repository Switcher popover shows local repo + Radicle storage repo
        d.click("#btn-repo-picker")
        d.wait_for("!document.getElementById('repo-popover').classList.contains('hidden')", desc="repo popover open")
        d.wait_for("document.getElementById('repo-popover')?.textContent.includes('demo-project')", desc="repo listed in popover")
        d.click("#btn-repo-picker")  # close

        # 2. Sync Split Menu popover shows Git & Radicle sync actions
        d.click("#btn-sync-menu")
        d.wait_for("!document.getElementById('sync-popover').classList.contains('hidden')", desc="sync popover open")
        self.assertIn("Radicle Sync", d.text("#sync-popover"))
        d.click("#btn-sync-menu")  # close

        # 3. Stash Push & Pop via Changes -> Stash modal
        d.click(".nav-item[data-tab='changes']")
        (self.env.repo_dir / "stash_ui.txt").write_text("stash me via UI\n", encoding="utf-8")
        d.click("#btn-refresh-all")
        d.wait_for("document.querySelector('#changes-file-list')?.textContent.includes('stash_ui.txt')", desc="stash file visible")
        d.click("#btn-stash-menu")
        d.wait_for("Boolean(document.getElementById('stash-msg'))", desc="stash modal open")
        d.fill("#stash-msg", "UI stash test")
        d.click("#btn-stash-save")
        d.wait_for("document.querySelector('#workspace')?.textContent.includes('Working tree clean')", desc="working tree clean after stash")
        self.assertFalse((self.env.repo_dir / "stash_ui.txt").exists())

        # Reopen stash modal and pop stash back
        d.click("#btn-stash-menu")
        d.wait_for("Boolean(document.querySelector('[data-st=\"pop\"]'))", desc="pop button visible")
        d.click("[data-st='pop']")
        d.wait_for("document.querySelector('#changes-file-list')?.textContent.includes('stash_ui.txt')", desc="stash file restored")
        # Clean up untracked file via Discard File button
        d.click("#btn-discard-file")
        d.click("#modal-footer .btn-danger")
        d.wait_for("document.querySelector('#workspace')?.textContent.includes('Working tree clean')", desc="stash file discarded")

        # 4. Theme toggle persists across a full WebKit page reload
        d.click("#btn-theme-toggle")
        self.assertEqual(d.eval_js("document.documentElement.getAttribute('data-theme')"), "light")
        d.load(self.base_url)
        d.wait_for("document.getElementById('tb-repo-name')?.textContent.includes('demo-project')", desc="reloaded app")
        self.assertEqual(d.eval_js("document.documentElement.getAttribute('data-theme')"), "light")
        d.click("#btn-theme-toggle")
        self.assertEqual(d.eval_js("document.documentElement.getAttribute('data-theme')"), "dark")

    @unittest.skipUnless(has_rad_cli(), "rad CLI not installed")
    def test_08_key_locked_topbar_indicator_and_unlock_modal(self) -> None:
        d = self.driver
        # 1. When Radicle key is unlocked in ssh-agent, topbar Key Locked pill stays hidden
        d.click("#btn-refresh-all")
        d.wait_for(
            "document.getElementById('btn-auth-pill')?.classList.contains('hidden')",
            desc="auth pill hidden while key unlocked",
        )

        # 2. Clear isolated ssh-agent -> topbar shows "Key Locked — Unlock" pill
        self.env.runner.run(["ssh-add", "-D"], record=False)
        d.click("#btn-refresh-all")
        d.wait_for(
            "!document.getElementById('btn-auth-pill')?.classList.contains('hidden')",
            desc="auth pill visible when key locked",
        )
        self.assertIn("Key Locked", d.text("#btn-auth-pill"))

        # 3. Clicking the topbar pill opens Unlock modal and unlocking hides the pill again
        d.click("#btn-auth-pill")
        d.wait_for("document.getElementById('modal-title')?.textContent.includes('Unlock Radicle Key')", desc="unlock modal open")
        d.fill("#au-pass", "ui-test-pass")
        d.click("#modal-footer .btn-primary")
        d.wait_for(
            "document.getElementById('btn-auth-pill')?.classList.contains('hidden') && document.getElementById('modal-backdrop')?.classList.contains('hidden')",
            desc="auth pill hidden and modal closed after unlock",
        )

        # 4. Command failure with 'not found in agent' auto-opens the Unlock modal
        self.env.runner.run(["ssh-add", "-D"], record=False)
        d.exec_js("""
            RG.handleCmdResult({
                ok: false,
                stderr: "error: Identity z6MkoaVhVm5LB9HGbbqqKx3hde65QKuH8jfyRDdoD6BK6R4c not found in agent."
            });
            return true;
        """)
        d.wait_for(
            "!document.getElementById('modal-backdrop')?.classList.contains('hidden') && document.getElementById('modal-body')?.textContent.includes('not loaded in ssh-agent')",
            desc="auto-prompt unlock modal opened on agent error",
        )
        d.fill("#au-pass", "ui-test-pass")
        d.click("#modal-footer .btn-primary")
        d.wait_for(
            "document.getElementById('modal-backdrop')?.classList.contains('hidden')",
            desc="unlock modal closed after re-unlocking",
        )
        self.assertTrue(self.env.ctx.rad.agent_status()["key_loaded"])


if __name__ == "__main__":
    unittest.main()
