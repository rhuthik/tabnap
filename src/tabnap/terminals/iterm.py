"""iTerm2, through its Python API (Settings > General > Magic > Enable Python API).

Hibernated tabs get a "zz <title>" name, a sleeping icon and a purple status line; working tabs get a
spinner; tabs that need you blink. A Toolbelt panel (View > Toolbelt > Agent sessions) lists every session,
and `tabnap setup iterm` adds a Wake/Hibernate button to the status bar.
"""
import asyncio
import json
import os
import struct
import subprocess
import time
import zlib

import iterm2
try:
    from iterm2.capabilities import supports_tab_groups
except ImportError:  # iterm2 package from before tab groups
    def supports_tab_groups(_connection):
        return False

from tabnap.config import ICON_PATH, STATE_DIR
from tabnap.engine import log, strip_glyph
from tabnap.terminals.base import PLACEHOLDER_TITLES, Pane, Terminal, is_shell

TOGGLE_INVOCATION = "tabnap_toggle(session_id: id)"
BAR_VAR = "user.tabnap_bar"
TOOL_ID = "io.github.tabnap.panel"
WORKING_GLYPH = "●"
MARK_SECONDS = 1.0
PURPLE = "#a89de0"
PULSE_RGB = (196, 132, 40)


COOKIE_FILE = os.path.join(STATE_DIR, "iterm-cookie")


def cookie_problem(text):
    if "-1743" in text or "Not authorized" in text or "not allowed" in text:
        return ("macOS is blocking tabnap from controlling iTerm2. Turn it on in System Settings › Privacy & "
                "Security › Automation › Tabnap (or python) › iTerm2, then wait a few seconds.")
    if "-600" in text or "not running" in text:
        return "iTerm2 isn't running. Open it and tabnap connects within a few seconds."
    return f"iTerm2 refused the connection: {text.removeprefix('error:').strip()[:200]}"


def iterm_running():
    comms = subprocess.run(["ps", "-axo", "comm="], capture_output=True, text=True).stdout.splitlines()
    return any(c.endswith("/iTerm.app/Contents/MacOS/iTerm2") for c in comms)


def unfaint(line):
    """A screen line without its faint (dim) cells."""
    out, x = [], 0
    while True:
        try:
            ch = line.string_at(x)
        except IndexError:
            break
        style = line.style_at(x)
        if not (style and style.faint):
            out.append(ch)
        x += 1
    return "".join(out)


# Dark, desaturated tints: iTerm2's own picks are bright blocks in the tab bar.
GROUP_TINTS = ["#5c3a3a", "#5c4a32", "#33475c", "#3d3a5c", "#2f5250", "#4a4f36", "#4a4a4f", "#3a4f3c", "#523a4f"]


class ITerm(Terminal):
    kind = "iterm"
    has_panel = True

    def __init__(self, cfg):
        super().__init__(cfg)
        self.conn = None
        self.app = None
        self.applied = {}    # session id -> {what: value} already pushed to iTerm
        self.my_names = {}   # session id -> tab name we set last (spinner / zz)
        self.ttys = {}       # session id -> tty
        self.looks = {}      # session id -> last Look, for the spinner
        self.base_props = {} # (profile guid, key) -> value in the tab's own profile, to restore on wake
        self.icon = ICON_PATH
        # shortcut: iTerm2 reports group colors in Display P3, so a color we set never reads back equal;
        # we color each group once per run instead of comparing — revisit if iTerm2 returns sRGB.
        self.colored = set() # tab group ids whose color tabnap has set
        self.native = set()  # session ids iTerm2's Claude Code integration reports a status for
        self.native_group_attention = False  # iTerm2 marks collapsed groups that need you (3.7.10+)

    # --- connection ---

    async def start(self, engine):
        if not iterm_running():
            self.problem = "iTerm2 isn't running. Open it and tabnap connects within a few seconds."
            self.retry_in = 5
            return False  # don't let the API's AppleScript cookie request launch iTerm
        self.engine = engine
        if getattr(self, "conn", None):
            # Reconnecting (iTerm2 restarted or updated): the library keeps the first cookie in the
            # environment, and a used cookie is rejected, so drop it and let it ask iTerm2 for a new one.
            os.environ.pop("ITERM2_COOKIE", None)
            os.environ.pop("ITERM2_KEY", None)
            # If the old socket is still open, it still owns tabnap_toggle, and iTerm2 rejects the new
            # registration with DUPLICATE_SERVER_ORIGINATED_RPC on every retry.
            try:
                await self.conn.websocket.close()
            except Exception:  # pylint: disable=broad-except
                pass
            self.conn = None
        if not os.environ.get("ITERM2_COOKIE") and not self.cookie_via_app():
            return False
        try:
            self.conn = await iterm2.Connection.async_create()
        except Exception:
            os.environ.pop("ITERM2_COOKIE", None)  # unused or rejected: ask for a fresh one next time
            os.environ.pop("ITERM2_KEY", None)
            raise
        # The library caches the App singleton with the connection that built it and only drops it from
        # run_until_complete's disconnect callbacks, which async_create never runs. After iTerm2 restarts,
        # the cached App would refresh over the dead socket and every reconnect fails with ConnectionClosed.
        iterm2.app.invalidate_app()
        self.app = await iterm2.async_get_app(self.conn)
        from tabnap.wizard import iterm_version
        self.native_group_attention = iterm_version() >= (3, 7, 10)
        self.icon = self.cfg.iterm_icon if self.cfg.iterm_icon and os.path.exists(self.cfg.iterm_icon) else ICON_PATH
        install_icon(ICON_PATH)
        await self.adopt_existing_decorations()

        # The status bar button is a built-in "Custom Action" component (see `tabnap setup iterm`): iTerm
        # 3.7 doesn't list script-registered status bar components in its palette, but a Custom Action
        # can call this function, and its title can interpolate \(user.tabnap_bar).
        @iterm2.RPC
        async def tabnap_toggle(session_id=iterm2.Reference("id")):
            # Return at once: iTerm2 gives up on a button's function after ~5s, and a hibernate takes
            # longer. engine.click shows progress and any refusal in the tab's status bar.
            asyncio.ensure_future(engine.click(f"{self.prefix}:{session_id}"))

        await tabnap_toggle.async_register(self.conn)
        await iterm2.tool.async_register_web_view_tool(
            self.conn, self.cfg.panel_title, TOOL_ID, False, f"http://127.0.0.1:{engine.port}/panel?t={engine.token}")
        return True

    def cookie_via_app(self):
        """iTerm2 hands out API cookies over AppleScript, which macOS only allows after asking the user. A
        background service can't show that question, so Tabnap.app asks (tabnap://iterm-cookie) and writes
        the answer to COOKIE_FILE. True once ITERM2_COOKIE / ITERM2_KEY are set; without the app, True so the
        iterm2 library asks by itself (which works where macOS already allows this process)."""
        from tabnap import macapp
        if not os.path.isdir(macapp.APP):
            return True
        try:
            age = time.time() - os.path.getmtime(COOKIE_FILE)
            with open(COOKIE_FILE) as fh:
                text = fh.read().strip()
            os.remove(COOKIE_FILE)
        except OSError:
            text, age = "", 0
        if text.startswith("error:"):
            self.problem = cookie_problem(text)
            self.asked_app = 0
            return False
        if text and age < 120 and " " in text:
            os.environ["ITERM2_COOKIE"], os.environ["ITERM2_KEY"] = text.split(" ", 1)
            return True
        if time.time() - getattr(self, "asked_app", 0) > 60:
            self.asked_app = time.time()
            subprocess.run(["open", "-g", f"{macapp.SCHEME}://iterm-cookie"], capture_output=True)
        self.problem = "Waiting for macOS: if it asks whether Tabnap may control iTerm2, click OK."
        self.retry_in = 2
        return False

    def explain(self, e):
        """What a failed connect means and what to do about it."""
        text = f"{type(e).__name__}: {e}"
        if isinstance(e, (ConnectionRefusedError, FileNotFoundError)) or "Connect call failed" in text:
            return ("iTerm2 isn't accepting API connections. Turn its Python API on (tabnap app setup), then quit "
                    "iTerm2 with ⌘Q and open it again.")
        if isinstance(e, asyncio.TimeoutError):
            return "iTerm2 didn't answer in time. It may be showing a dialog: look at its windows."
        if "AuthenticationException" in text:
            return cookie_problem(str(e))
        return ""

    async def on_config(self, cfg, changed_keys):
        if "panel_title" in changed_keys:  # same tool id, new name in View > Toolbelt
            await iterm2.tool.async_register_web_view_tool(
                self.conn, cfg.panel_title, TOOL_ID, False, f"http://127.0.0.1:{self.engine.port}/panel?t={self.engine.token}")
        if "iterm.group_colors" in changed_keys:
            self.colored.clear()  # repaint every group on the next scan
        if "features.title_spinner" in changed_keys and not cfg.title_spinner:
            for sid, look in list(self.looks.items()):  # put plain titles back on marked tabs
                s = self.app.get_session_by_id(sid)
                if s and look.state == "working" and look.title:
                    await self.set_name(s, look.title)

    def session(self, pane):
        return self.app.get_session_by_id(pane.ref)

    def windows(self):
        return [w for w in self.app.terminal_windows if not self.cfg.iterm_window or w.window_id == self.cfg.iterm_window]

    def all_sessions(self):
        return [s for w in self.windows() for t in w.tabs for s in t.sessions]

    # --- reading ---

    async def panes(self):
        await self.app.async_refresh_focus()  # the App object doesn't track focus changes by itself
        current = None
        w = self.app.current_terminal_window
        if w and w.current_tab:
            current = w.current_tab.current_session.session_id
        out = []
        # Tabs outside the watched window still exist; their hibernated records must not be dropped.
        self.all_keys = {f"{self.prefix}:{s.session_id}" for w in self.app.terminal_windows for t in w.tabs for s in t.sessions}
        for wi, window in enumerate(self.windows()):
            for ti, tab in enumerate(window.tabs):
                for si, s in enumerate(tab.sessions):
                    sid = s.session_id
                    try:
                        if sid not in self.ttys:
                            self.ttys[sid] = await s.async_get_variable("tty")
                        name = await s.async_get_variable("autoName") or ""
                    except iterm2.RPCException as e:
                        if "SESSION_NOT_FOUND" not in str(e):
                            raise
                        continue  # closed since the App snapshot; not a lost connection
                    group = getattr(tab, "tab_group", None)  # None on iTerm2 / iterm2 versions without groups
                    if group and group.group_id not in self.colored and self.groups_supported():
                        self.colored.add(group.group_id)
                        await group.async_set_color(iterm2.Color.from_hex(self.group_color(group.name)))
                    out.append(Pane(key=f"{self.prefix}:{sid}", tty=self.ttys[sid], name=name,
                                    focused=sid == current, shell=False, order=(wi, ti, si), term=self, ref=sid,
                                    group=group.name if group else "", group_id=group.group_id if group else "",
                                    group_collapsed=bool(group and group.collapsed)))
        return out

    async def screen(self, pane, drop_faint=False):
        c = await self.session(pane).async_get_screen_contents()
        lines = [c.line(i) for i in range(c.number_of_lines)]
        # iTerm2 gives never-written cells as NUL; agents' checks expect spaces.
        return [(unfaint(l) if drop_faint else l.string).replace("\0", " ") for l in lines], c.cursor_coord.y

    async def shell_ready(self, pane):
        s = self.session(pane)
        return bool(s) and is_shell(await s.async_get_variable("jobName"))

    async def call(self, s, expr):
        try:
            r = await s.async_invoke_function(expr, timeout=5)
            return r if isinstance(r, dict) else {}
        except Exception:  # pylint: disable=broad-except
            return {}

    async def agent_status(self, pane):
        """iTerm 3.6+ tracks Claude Code's state itself (working / waiting / idle, with a detail line)."""
        s = self.session(pane)
        st = await self.call(s, f'iterm2.get_session_status(session_id: "{s.session_id}")')
        if (st.get("status") or "").startswith("hibernated "):  # ours, left over from before a wake
            await self.set_status(s, "", "")
            self.applied.get(s.session_id, {}).pop("status", None)
            return {}
        if st.get("status") in ("working", "waiting", "idle"):
            self.native.add(s.session_id)
        else:
            self.native.discard(s.session_id)
        return st

    # --- writing ---

    async def send(self, pane, text):
        await self.session(pane).async_send_text(text)

    async def push(self, s, key, value, setter):
        """Run setter only when value changed since the last push for this tab."""
        seen = self.applied.setdefault(s.session_id, {})
        if seen.get(key, object()) == value:
            return
        await setter()
        seen[key] = value

    async def set_status(self, s, text, color):
        q, c = json.dumps(text, ensure_ascii=False), json.dumps(color)
        await self.call(s, f'iterm2.set_session_status(session_id: "{s.session_id}", status: {q}, '
                           f'dot_color: {c}, text_color: {c})')

    async def set_title_mode(self, s, hibernated):
        """Hibernated tabs drop the job part so they read 'zz <title>' rather than 'zz <title> (-zsh)'.

        (A per-tab title function would be cleaner, but iTerm 3.7's per-session setter only accepts a
        string for "Title Function" while titles read it as a pair, so it never fires.)
        """
        async def setter():
            saved = self.applied.setdefault(s.session_id, {})
            if hibernated:
                if "title_before" not in saved:  # iTerm adds bits of its own at runtime; keep them
                    saved["title_before"] = (await s.async_get_profile()).all_properties.get("Title Components")
                value = iterm2.profile.TitleComponents.SESSION_NAME.value
            else:
                value = saved.pop("title_before", None) or await self.base_value(s, "Title Components", 3)
                # If the agent is already running, iTerm2 has added bits of its own (2048 and up); keep them.
                now = (await s.async_get_profile()).all_properties.get("Title Components") or 0
                value |= now & ~0x7FF
            await s.async_set_profile_properties(iterm2.LocalWriteOnlyProfile({"Title Components": value}))
        await self.push(s, "title_mode", hibernated, setter)

    async def base_value(self, s, key, default):
        """The value `key` has in the profile the tab came from (what to put back on wake)."""
        try:
            p = await s.async_get_profile()
            guid = p.original_guid or p.guid
            if (guid, key) not in self.base_props:
                found = await iterm2.PartialProfile.async_query(self.conn, guids=[guid], properties=[key])
                self.base_props[(guid, key)] = found[0].all_properties.get(key, default) if found else default
            return self.base_props[(guid, key)]
        except Exception:  # pylint: disable=broad-except
            return default

    async def set_icon(self, s, sleeping):
        async def setter():
            p = iterm2.LocalWriteOnlyProfile({"Icon": await self.base_value(s, "Icon", 1)})
            if sleeping:
                p.set_icon_mode(iterm2.profile.IconMode.CUSTOM)
                p.set_custom_icon_path(self.icon)
            await s.async_set_profile_properties(p)
        await self.push(s, "icon", sleeping, setter)

    async def set_name(self, s, name):
        """Agents overwrite the tab name on each status change; remember ours to tell them apart."""
        self.my_names[s.session_id] = name
        await s.async_set_name(name)

    async def set_var(self, s, name, value):
        await self.push(s, name, value, lambda: s.async_set_variable(name, value))

    async def apply(self, pane, look):
        s = self.session(pane)
        if not s:
            return
        sid = s.session_id
        seen = self.applied.get(sid, {})
        if look is None:
            self.looks.pop(sid, None)
            if seen.get("title_mode"):
                await self.set_title_mode(s, False)
            if seen.get("icon"):
                await self.set_icon(s, False)
            if seen.get("status"):
                await self.set_status(s, "", "")
                seen.pop("status")
            return
        self.looks[sid] = look
        if look.state in ("hibernated", "waking"):
            # Put the title setting back before the agent starts: iTerm2 adds its own title bits at
            # agent start and restores what it saw then on exit, so restoring later would wipe them.
            await self.set_title_mode(s, look.state == "hibernated")
            name = f"{'…' if look.state == 'waking' else 'zz'} {look.title}"
            if pane.name != name:
                await self.set_name(s, name)
            if self.cfg.tab_icon:
                await self.set_icon(s, True)
            elif seen.get("icon"):
                await self.set_icon(s, False)
            await self.push(s, "status", look.status_text, lambda: self.set_status(s, look.status_text, PURPLE))
            await self.set_var(s, BAR_VAR, look.bar)
            return
        if seen.get("title_mode"):
            await self.set_title_mode(s, False)
        if seen.get("icon"):
            await self.set_icon(s, False)
        if seen.get("status"):
            await self.set_status(s, "", "")
            seen.pop("status")
        await self.set_var(s, BAR_VAR, look.bar)
        if look.state == "idle" and look.title:
            stale = pane.name == self.my_names.get(sid) or strip_glyph(pane.name) in PLACEHOLDER_TITLES
            want = f"{look.idle_glyph} {look.title}".strip()
            if stale and pane.name != want:
                await self.set_name(s, want)  # our working mark outlived the turn, or iTerm reset the name

    async def pulse(self, pane, on):
        s = self.session(pane)
        if not s:
            return
        p = iterm2.LocalWriteOnlyProfile()
        if on:
            p.set_tab_color(iterm2.Color(*PULSE_RGB))
        p.set_use_tab_color(on)
        await s.async_set_profile_properties(p)
        self.applied.setdefault(s.session_id, {})["pulse"] = on

    async def focus(self, pane):
        if pane.group_id:
            await self.set_collapsed(pane.group_id, False)  # a collapsed group hides the tab
        await self.session(pane).async_activate(select_tab=True, order_window_front=True)

    def group_color(self, name):
        return self.cfg.iterm_group_colors.get(name) or GROUP_TINTS[zlib.crc32(name.encode()) % len(GROUP_TINTS)]

    async def close(self, pane):
        s = self.session(pane)
        if s:
            await s.async_close(force=True)

    def find_group(self, group_id):
        return next((g for w in self.app.terminal_windows for g in w.tab_groups if g.group_id == group_id), None)

    def offers_resume(self, agent):
        from tabnap.wizard import iterm_claude_integration
        return agent == "claude" and self.native_group_attention and iterm_claude_integration()

    async def pulse_group(self, group_id, name, on):
        if on and self.native_group_attention:
            return  # iTerm2 shows its own attention icon on the collapsed group
        group = self.find_group(group_id) if self.groups_supported() else None
        if group:
            await group.async_set_color(iterm2.Color(*PULSE_RGB) if on else iterm2.Color.from_hex(self.group_color(name)))

    def groups_supported(self):
        return bool(self.conn) and supports_tab_groups(self.conn)

    async def set_group(self, panes, name):
        if not self.groups_supported():
            return
        by_window = {}
        for pane in panes:
            s = self.session(pane)
            window, tab = self.app.get_window_and_tab_for_session(s) if s else (None, None)
            if tab and window:
                by_window.setdefault(window.window_id, (window, {}))[1][tab.tab_id] = tab
        for window, tabs in by_window.values():
            existing = next((g for g in window.tab_groups if g.name == name), None)
            if existing:
                for tab in tabs.values():
                    await tab.async_add_to_tab_group(existing)
            else:
                group = await window.async_create_tab_group(
                    name, list(tabs.values()), iterm2.Color.from_hex(self.group_color(name)))
                self.colored.add(group.group_id)

    async def ungroup(self, panes):
        if not self.groups_supported():
            return
        for pane in panes:
            s = self.session(pane)
            _, tab = self.app.get_window_and_tab_for_session(s) if s else (None, None)
            if tab and tab.tab_group:
                await tab.async_remove_from_tab_group()

    async def set_collapsed(self, group_id, collapsed):
        if not self.groups_supported():
            return
        group = self.find_group(group_id)
        if group and group.collapsed != collapsed:
            await group.async_set_collapsed(collapsed)

    async def revert_all(self):
        for s in self.all_sessions():
            pane = Pane(key=f"{self.prefix}:{s.session_id}", tty=None, name="", focused=False,
                        shell=False, order=(), term=self, ref=s.session_id)
            await self.apply(pane, None)
            if self.applied.get(s.session_id, {}).get("pulse"):
                await self.pulse(pane, False)

    async def adopt_existing_decorations(self):
        """After a daemon restart, remember which tabs still carry our title mode, icon or tab color."""
        for s in self.all_sessions():
            try:
                p = await s.async_get_profile()
            except Exception:  # pylint: disable=broad-except
                continue
            seen = self.applied.setdefault(s.session_id, {})
            # Raw value: the library's title_components getter rejects bits newer than it knows.
            # Only tabs we have asleep: an awake tab can hold this value too, and "restoring" it breaks its title.
            if p.all_properties.get("Title Components") == iterm2.profile.TitleComponents.SESSION_NAME.value and \
                    f"{self.prefix}:{s.session_id}" in self.engine.state["tabs"]:
                seen["title_mode"] = True
            if getattr(p, "custom_icon_path", None) in (ICON_PATH, self.icon) and \
                    p.icon_mode == iterm2.profile.IconMode.CUSTOM:
                seen["icon"] = True
            tab = p.all_properties.get("Tab Color") or {}
            if p.all_properties.get("Use Tab Color") and \
                    round(tab.get("Red Component", -1) * 255) == PULSE_RGB[0] and \
                    round(tab.get("Green Component", -1) * 255) == PULSE_RGB[1]:
                await self.pulse(Pane(key="", tty=None, name="", focused=False, shell=False, order=(),
                                      term=self, ref=s.session_id), False)

    # --- background ---

    async def run(self, engine):
        await asyncio.gather(self.run_spinner(), self.run_keystrokes())

    async def run_spinner(self):
        """Mark the title of working tabs. Claude titles itself '✳ <title>' when idle and plain
        '<title>' while working, so only working tabs need a glyph from us. The glyph is static and
        set only when the title differs: every rename makes iTerm2 reload the session's profile and
        redraw the whole tab bar, which an animated spinner did ~3 times a second per working tab."""
        while self.up:
            for sid, look in list(self.looks.items()):
                if look.state != "working" or not self.cfg.title_spinner or sid in self.native:
                    continue  # with iTerm2's Claude Code integration the tab already shows a working dot
                s = self.app.get_session_by_id(sid)
                if not s:
                    continue
                try:
                    current = await s.async_get_variable("autoName") or ""
                    if current != self.my_names.get(sid) and look.idle_glyph and current.startswith(look.idle_glyph):
                        look.state = "idle"  # the agent just went idle; leave its title alone
                        continue
                    want = f"{WORKING_GLYPH} {look.title}"
                    if look.title and current != want:
                        await self.set_name(s, want)
                except Exception:  # pylint: disable=broad-except
                    pass
            await asyncio.sleep(MARK_SECONDS)

    async def run_keystrokes(self):
        async with iterm2.KeystrokeMonitor(self.conn) as mon:
            while self.up:
                n = await mon.async_get()
                sid = getattr(n, "session", None)
                if sid:
                    self.keys[f"{self.prefix}:{sid}"] = time.time()


STATUS_BAR_ADVANCED = {"algorithm": 0, "remove empty components": False, "font": ".AppleSystemUIFont 12",
                       "auto-rainbow style": 2, "draw separator between status bar and terminal": False}


def button_component(advanced):
    return {
        "class": "iTermStatusBarActionComponent",
        "configuration": {
            "knobs": {
                "action": {"action": 60,  # KEY_ACTION_INVOKE_SCRIPT_FUNCTION
                           "title": "\\(" + BAR_VAR + ")", "parameter": TOGGLE_INVOCATION,
                           "version": 2, "escaping": 0, "applyMode": 0},
                "base: priority": 5,
                "base: compression resistance": 1,
            },
            "layout advanced configuration dictionary value": advanced,
        },
    }


def new_status_bar_layout():
    """A status bar holding only the tabnap button, pushed to the right by a spring."""
    spring = {"class": "iTermStatusBarSpringComponent",
              "configuration": {"knobs": {"base: priority": 5, "base: compression resistance": 1,
                                          "iTermStatusBarSpringComponentSpringConstantKey": 0.01,
                                          "iTermStatusBarSpringComponentSizeMultipleKey": 1},
                                "layout advanced configuration dictionary value": STATUS_BAR_ADVANCED}}
    return {"components": [spring, button_component(STATUS_BAR_ADVANCED)], "advanced configuration": STATUS_BAR_ADVANCED}


async def install_status_bar_button(connection, remove=False, enable_default=False):
    """Append (or remove) a Custom Action button (title \\(user.tabnap_bar), click -> tabnap_toggle) on each
    profile that shows a status bar. With enable_default, when no profile shows one, turn the status bar on in
    the default profile with just the button. Returns {"added", "had", "no_bar", "enabled"}: profile names."""
    result = {"added": [], "had": [], "no_bar": [], "enabled": []}
    for partial in await iterm2.PartialProfile.async_query(connection):
        profile = await partial.async_get_full_profile()
        props = profile.all_properties
        layout = props.get("Status Bar Layout")
        if not layout or not props.get("Show Status Bar"):
            result["no_bar"].append(profile.name)
            continue
        components = layout.setdefault("components", [])

        def ours(c):
            return c.get("configuration", {}).get("knobs", {}).get("action", {}).get("parameter") == TOGGLE_INVOCATION

        if remove:
            kept = [c for c in components if not ours(c)]
            if len(kept) != len(components):
                layout["components"] = kept
                await profile._async_simple_set("Status Bar Layout", layout)  # pylint: disable=protected-access
                print(f"  {profile.name}: removed the tabnap button")
            continue
        if any(ours(c) for c in components):
            print(f"  {profile.name}: already has the button")
            result["had"].append(profile.name)
            continue
        components.append(button_component(layout.get("advanced configuration", {})))
        await profile._async_simple_set("Status Bar Layout", layout)  # pylint: disable=protected-access
        print(f"  {profile.name}: added the tabnap button to the status bar")
        result["added"].append(profile.name)
    if enable_default and not remove and not result["added"] and not result["had"]:
        profile = await iterm2.Profile.async_get_default(connection)
        await profile._async_simple_set("Status Bar Layout", new_status_bar_layout())  # pylint: disable=protected-access
        await profile._async_simple_set("Show Status Bar", True)  # pylint: disable=protected-access
        print(f"  {profile.name}: turned the status bar on, with the tabnap button")
        result["enabled"].append(profile.name)
    return result


# "tabnap's look": the maintainer's iTerm2 setup, captured with `tabnap look export` into look.json and applied
# by the setup window. Global preferences (theme, tab bar on the left, ...), the default profile's colours,
# font and status bar, and which Toolbelt tools are open.
LOOK_PREFS = ["TabStyleWithAutomaticOption", "TabViewType", "LeftTabBarWidth", "HideTab", "StatusBarPosition",
              "HideTabNumber", "HideTabCloseButton", "HideActivityIndicator", "ShowNewOutputIndicator",
              "StretchTabsToFillBar", "HideScrollbar", "SplitPaneDimmingAmount", "DimInactiveSplitPanes",
              "ShowPaneTitles", "HTMLTabTitles"]
LOOK_PROFILE = ["Normal Font", "Non Ascii Font", "Use Non-ASCII Font", "Horizontal Spacing", "Vertical Spacing",
                "Use Bold Font", "Use Italic Font", "Thin Strokes", "ASCII Anti Aliased", "Non-ASCII Anti Aliased",
                "Transparency", "Blur", "Blur Radius", "Cursor Type", "Blinking Cursor", "Minimum Contrast",
                "Show Status Bar", "Status Bar Layout",
                # 3.7.10: tabs show lines under the title (directory, job, the agent's status).
                "Show Rich Tab Content", "Tab Content Lines", "Tab Content Maximum Lines"]
# Profile settings that only reach windows created after the change.
NEW_WINDOW_PROFILE = ["Show Rich Tab Content", "Tab Content Lines", "Tab Content Maximum Lines"]
TOOLS = ["Notes", "Profiles", "Jobs", "Command History", "Recent Directories", "Captured Output",
         "Paste History", "Actions", "Snippets", "Named Marks"]


def is_color(value):
    return isinstance(value, dict) and "Red Component" in value


def read_prefs():
    import plistlib
    out = subprocess.run(["defaults", "export", "com.googlecode.iterm2", "-"], capture_output=True)
    try:
        return plistlib.loads(out.stdout) if out.returncode == 0 else {}
    except Exception:  # pylint: disable=broad-except
        return {}


async def export_look(connection):
    """The current iTerm2 setup as a look (see LOOK_PREFS). Colours are taken as they show in dark mode."""
    prefs = read_prefs()
    props = (await iterm2.Profile.async_get_default(connection)).all_properties
    dark = props.get("Use Separate Colors for Light and Dark Mode")
    colors = {}
    for key, value in props.items():
        if not is_color(value) or key.endswith(" (Light)"):
            continue
        if key.endswith(" (Dark)"):
            if dark:
                colors[key[:-len(" (Dark)")]] = value
        elif not dark or f"{key} (Dark)" not in props:
            colors.setdefault(key, value)
    tools = []
    for name in TOOLS:
        try:
            if (await iterm2.MainMenu.async_get_menu_item_state(connection, f"Toolbelt.{name}")).checked:
                tools.append(name)
        except Exception:  # pylint: disable=broad-except
            pass
    return {"prefs": {k: prefs[k] for k in LOOK_PREFS if k in prefs},
            "profile": {k: props[k] for k in LOOK_PROFILE if k in props},
            "colors": colors, "tools": tools}


def load_look():
    from importlib import resources
    return json.loads(resources.files("tabnap").joinpath("look.json").read_text("utf-8"))


# Applied on top of the exported look: with tabs in a bar on the left, hiding the bar while a window has one
# tab (the maintainer's setting, harmless with many tabs) leaves a fresh install with no tab bar at all.
LOOK_OVERRIDES = {"HideTab": False}


async def apply_look(connection, title, look=None):
    """Apply a look (default: the one shipped with tabnap) to iTerm2 and its default profile, and open the
    Toolbelt on the session list and the look's tools. Each part is tried even if another fails. Returns
    {"new_window": bool, "errors": [...]}."""
    look = look or load_look()
    result = {"new_window": False, "errors": []}
    prefs = {**look["prefs"], **LOOK_OVERRIDES}
    before = read_prefs()
    profile_before = {}
    try:
        for key, value in prefs.items():
            await iterm2.async_set_preference(connection, key, value)
    except Exception as e:  # pylint: disable=broad-except
        result["errors"].append(f"preferences: {e}")
    try:
        profile = await iterm2.Profile.async_get_default(connection)
        profile_before = profile.all_properties
        await profile.async_set_use_separate_colors_for_light_and_dark_mode(False)
        for key, value in {**look["colors"], **look["profile"]}.items():
            await profile._async_simple_set(key, value)  # pylint: disable=protected-access
    except Exception as e:  # pylint: disable=broad-except
        result["errors"].append(f"colours and font: {e}")
    # Open windows keep their tab bar where it was until iTerm2 restarts; a new window has the new one.
    if any(before.get(k) != prefs[k] for k in ("TabViewType", "TabStyleWithAutomaticOption") if k in prefs) or \
            any(profile_before.get(k) != look["profile"][k] for k in NEW_WINDOW_PROFILE if k in look["profile"]):
        try:
            await iterm2.Window.async_create(connection)
            result["new_window"] = True
        except Exception as e:  # pylint: disable=broad-except
            result["errors"].append(f"new window: {e}")
    try:
        await show_panel(connection, title, extra=look.get("tools", ()))
    except Exception as e:  # pylint: disable=broad-except
        result["errors"].append(f"sidebar: {e}")
    return result


CLAUDE_INTEGRATION_MENU = "Install Claude Code Integration"


async def open_claude_integration(connection):
    """Open iTerm2's own setup for its Claude Code integration (iTerm2 > Install Claude Code Integration):
    it asks a few questions, then installs the hooks that show each session as working / waiting / idle.
    Returns False when this iTerm2 doesn't have it (older than 3.7)."""
    try:
        state = await iterm2.MainMenu.async_get_menu_item_state(connection, CLAUDE_INTEGRATION_MENU)
    except Exception:  # pylint: disable=broad-except
        return False
    app = await iterm2.async_get_app(connection)
    await app.async_activate(raise_all_windows=False, ignoring_other_apps=True)
    if not state.enabled:
        await asyncio.sleep(0.5)
    await iterm2.MainMenu.async_select_menu_item(connection, CLAUDE_INTEGRATION_MENU)
    return True


async def show_panel(connection, title, extra=()):
    """Open the Toolbelt (View > Toolbelt > Show Toolbelt) with tabnap's panel and `extra` tools ticked, in
    the front window. iTerm2 disables its window menu items while another app is in front (the setup window,
    say), so it brings iTerm2 forward first. Returns whether anything had to change."""
    app = await iterm2.async_get_app(connection)
    await app.async_activate(raise_all_windows=False, ignoring_other_apps=True)
    changed = False
    for ident in ("Show Toolbelt", f"Toolbelt.{title}", *(f"Toolbelt.{t}" for t in extra)):
        for _ in range(20):  # activation takes a moment to reach the menu
            state = await iterm2.MainMenu.async_get_menu_item_state(connection, ident)
            if state.enabled:
                break
            await asyncio.sleep(0.15)
        if not state.checked:
            await iterm2.MainMenu.async_select_menu_item(connection, ident)
            changed = True
    return changed


SLEEPING_ICON = [  # a crescent moon with z's, for hibernated tabs
    "................",
    "..........zzz...",
    "............z...",
    "....mmm....z....",
    "..mmmm....zzz...",
    ".mmmm...........",
    ".mmm............",
    "mmmm............",
    "mmmm............",
    "mmmm..........m.",
    ".mmmm........mm.",
    ".mmmmm.....mmm..",
    "..mmmmmmmmmmmm..",
    "...mmmmmmmmmm...",
    ".....mmmmmm.....",
    "................",
]


def install_icon(path):
    """The sleeping-tab icon shipped with tabnap (sleeping.png), or the drawn moon if it's missing."""
    from importlib import resources
    src = resources.files("tabnap").joinpath("sleeping.png")
    if src.is_file():
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(src.read_bytes())
    else:
        write_icon(path)


def write_icon(path, scale=4):
    colors = {".": (0, 0, 0, 0), "m": (168, 157, 224, 255), "z": (197, 189, 242, 255)}
    raw = b""
    for row in SLEEPING_ICON:
        raw += (b"\x00" + b"".join(bytes(colors[ch]) * scale for ch in row)) * scale
    w, h = len(SLEEPING_ICON[0]) * scale, len(SLEEPING_ICON) * scale

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)

    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(png)
