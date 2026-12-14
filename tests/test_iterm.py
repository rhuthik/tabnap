import asyncio
import unittest
from types import SimpleNamespace
from unittest import mock

try:
    import iterm2
except ImportError:  # the iterm extra isn't installed (Linux CI)
    raise unittest.SkipTest("iterm2 not installed")

from tabnap.config import Config
from tabnap.terminals import iterm as iterm_mod
from tabnap.terminals.iterm import ITerm


class FakeSession:
    def __init__(self, sid, gone=False):
        self.session_id, self.gone = sid, gone

    async def async_get_variable(self, name):
        if self.gone:
            raise iterm2.RPCException("SESSION_NOT_FOUND")
        return {"tty": f"/dev/tty-{self.session_id}", "autoName": self.session_id}[name]


def fake_app(sessions):
    tab = SimpleNamespace(sessions=sessions)
    window = SimpleNamespace(window_id="w1", tabs=[tab], current_tab=None)

    async def refresh():
        pass
    return SimpleNamespace(terminal_windows=[window], current_terminal_window=window, async_refresh_focus=refresh)


class ITermTest(unittest.TestCase):
    def test_tab_closed_mid_scan_is_skipped_not_lost(self):
        t = ITerm(Config())
        t.app = fake_app([FakeSession("a"), FakeSession("b", gone=True)])
        panes = asyncio.run(t.panes())
        self.assertEqual([p.ref for p in panes], ["a"])

    def test_reconnect_closes_the_old_connection(self):
        # The old connection keeps its RPC registration while open, so a new one fails with
        # DUPLICATE_SERVER_ORIGINATED_RPC until the old socket is closed.
        t = ITerm(Config())
        old_ws = mock.AsyncMock()
        t.conn = SimpleNamespace(websocket=old_ws)
        boom = RuntimeError("stop after close")
        with mock.patch.object(iterm_mod, "iterm_running", return_value=True), \
                mock.patch.object(ITerm, "cookie_via_app", return_value=True), \
                mock.patch.object(iterm2.Connection, "async_create", side_effect=boom):
            with self.assertRaises(RuntimeError):
                asyncio.run(t.start(SimpleNamespace()))
        old_ws.close.assert_awaited_once()

    def test_reconnect_drops_the_cached_app(self):
        # iterm2 caches App with the connection that built it; reused after iTerm2 restarts, it refreshes
        # over the dead socket and every reconnect fails.
        t = ITerm(Config())
        iterm2.app.App.instance = SimpleNamespace(stale=True)
        got = {}

        async def get_app(conn):
            got["cached"] = iterm2.app.App.instance
            raise RuntimeError("stop")
        try:
            with mock.patch.object(iterm_mod, "iterm_running", return_value=True), \
                    mock.patch.object(ITerm, "cookie_via_app", return_value=True), \
                    mock.patch.object(iterm2.Connection, "async_create", mock.AsyncMock()), \
                    mock.patch.object(iterm2, "async_get_app", get_app):
                with self.assertRaises(RuntimeError):
                    asyncio.run(t.start(SimpleNamespace()))
        finally:
            iterm2.app.App.instance = None
        self.assertIsNone(got["cached"])

    def test_native_status_replaces_the_working_glyph(self):
        # With iTerm2's Claude Code integration the tab already shows a working dot: no ● from us.
        from tabnap.terminals.base import Look
        t = ITerm(Config())
        s = SimpleNamespace(session_id="s1")
        t.session = lambda pane: s
        t.call = mock.AsyncMock(return_value={"status": "working", "detail": "x"})
        asyncio.run(t.agent_status(SimpleNamespace()))
        self.assertIn("s1", t.native)
        t.looks = {"s1": Look(state="working", title="Fix it")}
        t.app = SimpleNamespace(get_session_by_id=lambda sid: s)
        t.set_name = mock.AsyncMock()

        async def one_pass():
            t.up = True
            task = asyncio.ensure_future(t.run_spinner())
            await asyncio.sleep(0.05)
            t.up = False
            task.cancel()
        asyncio.run(one_pass())
        t.set_name.assert_not_awaited()
        t.call = mock.AsyncMock(return_value={})  # integration gone: the glyph comes back
        asyncio.run(t.agent_status(SimpleNamespace()))
        self.assertNotIn("s1", t.native)

    def test_group_blink_left_to_iterm_when_it_marks_groups(self):
        t = ITerm(Config())
        t.native_group_attention = True
        t.find_group = mock.Mock()
        asyncio.run(t.pulse_group("g1", "oncall", True))
        t.find_group.assert_not_called()

    def test_cookie_comes_from_the_app_and_waits_for_the_prompt(self):
        import os
        import tempfile
        t = ITerm(Config())
        d = tempfile.mkdtemp()
        cookie = os.path.join(d, "iterm-cookie")
        with mock.patch.object(iterm_mod, "COOKIE_FILE", cookie), mock.patch("os.path.isdir", return_value=True), \
                mock.patch("subprocess.run") as run, mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ITERM2_COOKIE", None)
            self.assertFalse(t.cookie_via_app())          # asks the app, then waits
            self.assertIn("iterm-cookie", run.call_args[0][0][-1])
            self.assertIn("click OK", t.problem)
            self.assertEqual(t.retry_in, 2)
            with open(cookie, "w") as fh:
                fh.write("error: -1743 Not authorized to send Apple events to iTerm2.")
            self.assertFalse(t.cookie_via_app())
            self.assertIn("Privacy & Security", t.problem)
            with open(cookie, "w") as fh:
                fh.write("abc def")
            self.assertTrue(t.cookie_via_app())
            self.assertEqual((os.environ["ITERM2_COOKIE"], os.environ["ITERM2_KEY"]), ("abc", "def"))
            self.assertFalse(os.path.exists(cookie))      # single use

    def test_explain_refused_connection(self):
        t = ITerm(Config())
        self.assertIn("⌘Q", t.explain(ConnectionRefusedError(61, "Connect call failed")))


    def test_set_group_creates_once_per_window_then_joins(self):
        cfg = Config()
        cfg.iterm_group_colors = {"oncall": "#5c3a3a"}
        t = ITerm(cfg)
        s1, s2, s3 = FakeSession("a"), FakeSession("b"), FakeSession("c")
        tabs = [SimpleNamespace(tab_id=str(i), joined=[]) for i in range(3)]
        for tab in tabs:
            async def add(group, tab=tab):
                tab.joined.append(group)
            tab.async_add_to_tab_group = add
        window = SimpleNamespace(window_id="w1", tab_groups=[], created=[])

        async def create(name, tabs_, color=None):
            window.created.append((name, [x.tab_id for x in tabs_], color.hex))
            window.tab_groups.append(SimpleNamespace(name=name, group_id="g1"))
            return window.tab_groups[-1]
        window.async_create_tab_group = create
        where = {"a": tabs[0], "b": tabs[0], "c": tabs[1]}  # a and b are split panes of one tab
        t.app = SimpleNamespace(get_session_by_id=lambda sid: {"a": s1, "b": s2, "c": s3}[sid],
                                get_window_and_tab_for_session=lambda s: (window, where[s.session_id]))
        t.conn = object()
        pane = lambda sid: SimpleNamespace(ref=sid)
        with mock.patch.object(iterm_mod, "supports_tab_groups", return_value=True):
            asyncio.run(t.set_group([pane("a"), pane("b")], "oncall"))
            asyncio.run(t.set_group([pane("c")], "oncall"))
        self.assertEqual(window.created, [("oncall", ["0"], "#5c3a3a")])
        self.assertEqual(t.colored, {"g1"})
        self.assertEqual([g.group_id for g in tabs[1].joined], ["g1"])


if __name__ == "__main__":
    unittest.main()
