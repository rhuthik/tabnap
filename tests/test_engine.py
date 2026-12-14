import asyncio
import os
import tempfile
import unittest
from unittest import mock

from tabnap import procs
from tabnap.agents.base import Agent, Live
from tabnap.config import Config
from tabnap.engine import ActionError, Engine
from tabnap.service import systemd_quote
from tabnap.terminals.base import Pane, Terminal

RULE = "─" * 20


def setUpModule():
    # Never touch the real state file: point it at a temp dir for the whole module.
    global _patch
    _patch = mock.patch("tabnap.engine.STATE_FILE", os.path.join(tempfile.mkdtemp(), "state.json"))
    _patch.start()


def tearDownModule():
    _patch.stop()


class FakeAgent(Agent):
    name, label, quit_with = "fake", "Fake", "signal"

    def __init__(self, status_now="idle", screen_blocker=None):
        self.status_now = status_now
        self.screen_blocker = screen_blocker

    def inspect(self, pid, cfg, claimed=frozenset()):
        return Live(self, pid, session_id="s1", transcript="/t", status=self.status_now)

    def input_blocker(self, lines):
        return self.screen_blocker


class FakeTerm(Terminal):
    kind = "fake"

    def __init__(self):
        super().__init__(Config())
        self.sent = []

    async def screen(self, pane, drop_faint=False):
        return [RULE, "> ", RULE], 1

    async def send(self, pane, text):
        self.sent.append(text)


def engine_with(agent, background=False):
    e = Engine(Config(), [FakeTerm()])
    term = e.terminals[0]
    pane = Pane(key="fake:1", tty=None, name="t", focused=False, shell=False, order=(), term=term)
    pid = os.getpid()  # a real, live process that must never be signalled by these tests
    info = Live(agent, pid, session_id="s1", transcript="/t", status="idle")
    facts = {"status": "idle", "background": background}
    e.live[pane.key] = (pane, info, facts)
    e.panes[pane.key] = pane
    e.mem = {pid: 100}
    return e, term


class HibernateSafety(unittest.TestCase):
    def run_hibernate(self, agent, background=False):
        e, term = engine_with(agent, background)
        with mock.patch("os.kill") as kill:
            with self.assertRaises(ActionError) as err:
                asyncio.run(e.hibernate("fake:1"))
            kill.assert_not_called()
        self.assertEqual(term.sent, [])
        self.assertNotIn("fake:1", e.acting)
        return str(err.exception)

    def test_turned_busy_between_tick_and_quit(self):
        self.assertIn("just became working", self.run_hibernate(FakeAgent(status_now="working")))

    def test_any_screen_blocker_stops_it(self):
        self.assertIn("dialog or menu open", self.run_hibernate(FakeAgent(screen_blocker="dialog or menu open")))

    def test_background_job_stops_it(self):
        self.assertIn("background job", self.run_hibernate(FakeAgent(), background=True))


class AdoptAndSnapshot(unittest.TestCase):
    def test_adopt_validates_and_fills_defaults(self):
        e, _ = engine_with(FakeAgent())
        with mock.patch("tabnap.engine.save_state"):
            e.adopt({"iterm:abc": {"agent": "claude", "session_id": "s9", "command": "claude --resume s9"}})
            with self.assertRaises(ActionError):
                e.adopt({"iterm:x": {"agent": "nope", "command": "rm -rf /"}})
        rec = e.state["tabs"]["iterm:abc"]
        self.assertEqual((rec["title"], rec["reason"], rec["freed_mb"]), ("s9", "adopted", 0))
        self.assertNotIn("iterm:x", e.state["tabs"])

    def test_snapshot_writes_and_prunes(self):
        e, _ = engine_with(FakeAgent())
        e.cfg.snapshot_dir = tempfile.mkdtemp()
        e.cfg.snapshot_keep = 2
        for n in ("snap-20260101-0000.json", "snap-20260101-0001.json", "snap-20260101-0002.json"):
            open(os.path.join(e.cfg.snapshot_dir, n), "w").write("[]")
        e.cfg.snapshot_name = "snap-%Y%m%d-%H%M.json"
        e.state["tabs"]["fake:2"] = {"agent": "claude", "session_id": "s2", "cwd": "/w", "command": "claude --resume s2",
                                     "title": "Asleep"}
        e.write_snapshot()
        files = sorted(os.listdir(e.cfg.snapshot_dir))
        self.assertEqual(len(files), 2)
        import json
        newest = os.path.join(e.cfg.snapshot_dir, files[-1])
        self.assertEqual(os.stat(newest).st_mode & 0o777, 0o600)
        rows = json.load(open(newest))
        self.assertEqual({r["session_id"] for r in rows}, {"s1", "s2"})

    def test_prune_keeps_the_last_snapshot_before_boot(self):
        e, _ = engine_with(FakeAgent())
        d = e.cfg.snapshot_dir = tempfile.mkdtemp()
        e.cfg.snapshot_keep, e.cfg.snapshot_name = 2, "snap-%Y%m%d-%H%M.json"
        names = ["snap-20260101-0000.json", "snap-20260101-0001.json", "snap-20260101-0002.json", "snap-20260101-0003.json"]
        for i, n in enumerate(names):
            open(os.path.join(d, n), "w").write("[]")
            os.utime(os.path.join(d, n), (1000 + i, 1000 + i))
        with mock.patch("tabnap.engine.procs.boot_time", return_value=1001.5):  # booted after the 2nd file
            e.write_snapshot()
        left = sorted(os.listdir(d))
        self.assertIn(names[1], left)       # newest from before boot: kept
        self.assertNotIn(names[0], left)    # older pre-boot ones still pruned
        self.assertEqual(len(left), 3)      # 2 newest + the pre-boot one


class AwakeCap(unittest.TestCase):
    def test_longest_idle_go_first_and_blocked_ones_stay(self):
        e, _ = engine_with(FakeAgent())
        e.cfg.max_awake = 2
        e.rows = [
            {"id": "a", "state": "working", "idle_min": None},
            {"id": "b", "state": "idle", "idle_min": 5},
            {"id": "c", "state": "idle", "idle_min": 50},
            {"id": "d", "state": "idle", "idle_min": 90, "blocker": "kept awake"},
            {"id": "e", "state": "idle", "idle_min": 20},
            {"id": "z", "state": "hibernated"},
        ]
        self.assertEqual([r["id"] for r in e.over_cap()], ["c", "e", "b"][:3])
        e.cfg.max_awake = 4
        self.assertEqual([r["id"] for r in e.over_cap()], ["c"])
        e.cfg.max_awake = 0
        self.assertEqual(e.over_cap(), [])


class SleepAllIdle(unittest.TestCase):
    def test_only_unblocked_idle_rows(self):
        e, _ = engine_with(FakeAgent())
        e.rows = [{"id": "a", "title": "A", "state": "idle"}, {"id": "b", "title": "B", "state": "idle", "blocker": "kept awake"},
                  {"id": "c", "title": "C", "state": "working"}]
        tried = []

        async def fake_hibernate(key, reason="manual", strict=False):
            tried.append((key, strict))
        e.hibernate = fake_hibernate
        slept, skipped = asyncio.run(e.hibernate_idle())
        self.assertEqual((slept, skipped, tried), (["A"], {"B": "kept awake"}, [("a", True)]))


class ConfigFile(unittest.TestCase):
    def test_set_value_round_trips_and_validates(self):
        from tabnap import config
        path = os.path.join(tempfile.mkdtemp(), "config.toml")
        config.set_value("auto.max_awake", "6", path)
        config.set_value("auto.agents", "claude", path)
        config.set_value("features.context", "on", path)
        config.set_value("claude.resume_by_dir", '{"~/p/*": "claude-{profile} --resume {id}"}', path)
        c = config.load(path)
        self.assertEqual((c.max_awake, c.auto_agents, c.context), (6, ["claude"], True))
        self.assertEqual(c.claude_resume_by_dir, {"~/p/*": "claude-{profile} --resume {id}"})
        for key, bad in (("idle_minutes", "0"), ("auto.agents", "claude,gemini"), ("features.context", "maybe"),
                         ("snapshot.every_minutes", "0")):
            with self.assertRaises(ValueError):
                config.set_value(key, bad, path)
        with self.assertRaises(KeyError):
            config.set_value("nope", "1", path)


class Connect(unittest.TestCase):
    def test_hanging_terminal_start_times_out_and_retries_later(self):
        class Hangs(FakeTerm):
            async def start(self, engine):
                await asyncio.sleep(3600)
        e = Engine(Config(), [Hangs()])
        with mock.patch("tabnap.engine.CONNECT_TIMEOUT", 0.05), mock.patch("tabnap.engine.log"):
            asyncio.run(asyncio.wait_for(e.connect(), 2))
        term = e.terminals[0]
        self.assertFalse(term.up)
        self.assertIn(term, e.retry_at)


class ProcessIdentity(unittest.TestCase):
    def test_identity_is_stable_and_specific(self):
        me = procs.proc_start(os.getpid())
        self.assertTrue(me)
        self.assertEqual(me, procs.proc_start(os.getpid()))
        self.assertEqual(procs.proc_start(999999), "")


class Service(unittest.TestCase):
    def test_systemd_quote(self):
        self.assertEqual(systemd_quote('/opt/my apps/py "x" 100%$HOME'), '"/opt/my apps/py \\"x\\" 100%%$$HOME"')



class GroupTerm(FakeTerm):
    def __init__(self):
        super().__init__()
        self.filed, self.collapsed = [], []

    async def set_group(self, panes, name):
        self.filed.append((name, sorted(p.key for p in panes)))

    async def set_collapsed(self, group_id, collapsed):
        self.collapsed.append((group_id, collapsed))

    def groups_supported(self):
        return True

    async def close(self, pane):
        self.closed = getattr(self, "closed", []) + [pane.key]

    async def ungroup(self, panes):
        self.filed.append(("", sorted(p.key for p in panes)))


class TabGroups(unittest.TestCase):
    def setUp(self):
        cfg = Config()
        cfg.groups = {"oncall": r"CSTFP-\d+"}
        self.e = Engine(cfg, [GroupTerm()])
        self.term = self.e.terminals[0]
        self.e.state.update(groups={}, suggested={}, keep={}, closed=[], tabs={})  # the module shares one state file

    def pane(self, key, group="", gid="", focused=False):
        return Pane(key=key, tty=None, name="", focused=focused, shell=False, order=(), term=self.term,
                    group=group, group_id=gid)

    def test_files_matching_ungrouped_tabs_once(self):
        panes = {k: self.pane(k) for k in ("fake:1", "fake:2", "fake:3")}
        panes["fake:3"].group = "mine"
        rows = [{"id": "fake:1", "state": "idle", "group": "oncall", "title": "CSTFP-1 x", "session_id": "s1"},
                {"id": "fake:2", "state": "idle", "group": "", "title": "other", "session_id": "s2"},
                {"id": "fake:3", "state": "idle", "group": "mine", "title": "CSTFP-3", "session_id": "s3"}]
        asyncio.run(self.e.sync_groups(panes, rows))
        asyncio.run(self.e.sync_groups(panes, rows))  # pane.group not refreshed yet: still not filed twice
        self.assertEqual(self.term.filed, [("oncall", ["fake:1"])])
        self.assertEqual(self.e.state["groups"]["s3"]["group"], "mine")
        self.assertEqual(self.e.group_for(self.pane("x"), "zz CSTFP-1821 Jira", "/tmp"), "oncall")
        self.assertEqual(self.e.group_for(self.pane("x", group="mine"), "CSTFP-1", "/tmp"), "mine")

    def test_collapse_on_changes_only(self):
        panes = {k: self.pane(k, "oncall", "g1") for k in ("fake:1", "fake:2")}

        def tick(*states):
            rows = [{"id": k, "state": st, "group": "oncall"} for k, st in zip(panes, states)]
            asyncio.run(self.e.sync_groups(panes, rows))
        tick("idle", "hibernated")        # start-up with an awake tab: leave the group as you left it
        self.assertEqual(self.term.collapsed, [])
        tick("hibernated", "hibernated")  # last one fell asleep
        tick("hibernated", "hibernated")  # no change: don't fight a manual expand
        tick("idle", "hibernated")        # woke
        self.assertEqual(self.term.collapsed, [("g1", True), ("g1", False)])

    def test_restores_group_in_a_new_tab_and_respects_removal(self):
        self.e.state["groups"] = {"s1": {"group": "firequest", "pane": "fake:old", "at": 0},
                                  "s2": {"group": "router", "pane": "fake:2", "at": 0},
                                  "s3": {"group": "", "pane": "fake:3", "at": 0}}
        panes = {k: self.pane(k) for k in ("fake:1", "fake:2", "fake:3")}
        rows = [{"id": f"fake:{i}", "state": "hibernated", "title": "CSTFP-9", "session_id": f"s{i}"} for i in (1, 2, 3)]
        asyncio.run(self.e.sync_groups(panes, rows))
        # s1: same conversation in a new tab (after a reboot) goes back; s2: you took it out of router in
        # this very tab, so it stays out; s3: already out, and the oncall rule doesn't pull it back in.
        self.assertEqual(self.term.filed, [("firequest", ["fake:1"])])
        self.assertEqual(self.e.state["groups"]["s1"]["pane"], "fake:1")
        self.assertEqual(self.e.state["groups"]["s2"]["group"], "")
        self.assertEqual(self.e.group_for(panes["fake:3"], "CSTFP-9", "/", "s3"), "")

    def test_just_filed_tab_is_not_mistaken_for_removed(self):
        panes = {"fake:1": self.pane("fake:1")}
        rows = [{"id": "fake:1", "state": "idle", "title": "CSTFP-1", "session_id": "s1"}]
        asyncio.run(self.e.sync_groups(panes, rows))
        asyncio.run(self.e.sync_groups(panes, rows))  # iTerm2 hasn't reported the group yet
        self.assertEqual(self.e.state["groups"]["s1"]["group"], "oncall")

    def test_asks_stale_keep_and_close(self):
        self.e.cfg.stale_days = 7
        self.e.panes = {"fake:1": self.pane("fake:1")}
        self.e.state["tabs"]["fake:1"] = {"session_id": "s1", "title": "old", "command": "claude --resume s1",
                                          "agent": "claude", "cwd": "/"}
        rows = [{"id": "fake:1", "state": "hibernated", "title": "old", "session_id": "s1", "asleep_min": 8 * 1440},
                {"id": "fake:2", "state": "hibernated", "title": "new", "session_id": "s2", "asleep_min": 60}]
        self.e.asks = self.e.build_asks(rows)
        self.assertEqual([a["id"] for a in self.e.asks], ["stale:s1"])
        asyncio.run(self.e.answer("stale:s1", "keep"))
        self.assertEqual(self.e.build_asks(rows), [])
        self.e.state["keep"] = {}
        self.e.asks = self.e.build_asks(rows)
        asyncio.run(self.e.answer("stale:s1", "close"))
        self.assertEqual(self.term.closed, ["fake:1"])
        self.assertNotIn("fake:1", self.e.state["tabs"])
        self.assertEqual(self.e.state["closed"][-1]["command"], "claude --resume s1")

    def test_group_suggestion_only_files_on_yes(self):
        self.e.panes = {"fake:1": self.pane("fake:1")}
        self.e.rows = [{"id": "fake:1", "session_id": "s1"}]
        self.e.state["suggested"] = {"s1": {"group": "firequest", "answer": None}}
        rows = [{"id": "fake:1", "state": "idle", "title": "pipeline", "session_id": "s1", "group": ""}]
        self.e.asks = self.e.build_asks(rows)
        self.assertEqual(self.term.filed, [])
        asyncio.run(self.e.answer("group:s1", "no"))
        self.assertEqual((self.term.filed, self.e.build_asks(rows)), ([], []))
        self.e.state["suggested"]["s1"]["answer"] = None
        self.e.asks = self.e.build_asks(rows)
        asyncio.run(self.e.answer("group:s1", "yes"))
        self.assertEqual(self.term.filed, [("firequest", ["fake:1"])])
        self.assertEqual(self.e.state["groups"]["s1"]["group"], "firequest")

    def test_new_group_is_proposed_even_with_no_groups_yet(self):
        self.e.panes = {"fake:1": self.pane("fake:1")}
        self.e.rows = [{"id": "fake:1", "session_id": "s1", "title": "Billing export", "group": ""}]
        self.assertEqual([r["id"] for r in self.e.suggestion_candidates()], ["fake:1"])
        self.e.state["suggested"] = {"s1": {"group": "billing", "new": True, "answer": None}}
        rows = [{"id": "fake:1", "state": "idle", "title": "Billing export", "session_id": "s1", "group": ""}]
        self.e.asks = self.e.build_asks(rows)
        self.assertIn("new group", self.e.asks[0]["text"])
        self.assertEqual(self.e.asks[0]["choices"][0], ["yes", "Create billing"])
        asyncio.run(self.e.answer("group:s1", "yes"))
        self.assertEqual(self.term.filed, [("billing", ["fake:1"])])

    def test_same_conversation_in_two_open_tabs_is_not_a_move(self):
        # Resuming one conversation in a second tab must not pull that tab into the first tab's group.
        panes = {"fake:1": self.pane("fake:1", "personal", "g1"), "fake:2": self.pane("fake:2")}
        rows = [{"id": k, "state": "idle", "title": "OneApp", "session_id": "s1"} for k in panes]
        for _ in range(2):
            asyncio.run(self.e.sync_groups(panes, rows))
        self.assertEqual(self.term.filed, [])
        self.assertEqual(self.e.state["groups"]["s1"], {"group": "personal", "pane": "fake:1",
                                                         "at": self.e.state["groups"]["s1"]["at"]})

    def test_assign_groups_one_call_per_group_and_validates(self):
        self.e.panes = {k: self.pane(k, group="old" if k == "fake:2" else "") for k in ("fake:1", "fake:2")}
        asyncio.run(self.e.assign_groups({"firequest": ["fake:1", "fake:2"]}))
        self.assertEqual(self.term.filed, [("firequest", ["fake:1", "fake:2"])])
        self.assertEqual(self.e.grouped, {"fake:1", "fake:2"})
        with self.assertRaises(ActionError):
            asyncio.run(self.e.assign_groups({"x": ["fake:404"]}))
        with self.assertRaises(ActionError):
            asyncio.run(self.e.assign_groups(["fake:1"]))

    def test_ungroup_by_hand_is_remembered(self):
        self.e.panes = {"fake:1": self.pane("fake:1", "personal", "g1")}
        self.e.rows = [{"id": "fake:1", "session_id": "s1"}]
        asyncio.run(self.e.assign_groups({"": ["fake:1"]}))
        self.assertEqual(self.term.filed, [("", ["fake:1"])])
        self.assertEqual(self.e.state["groups"]["s1"]["group"], "")
        self.assertEqual(self.e.group_for(self.pane("fake:1"), "CSTFP-1", "/", "s1"), "")  # the rule doesn't win

    def test_tab_without_agent_keeps_group_open(self):
        panes = {"fake:1": self.pane("fake:1", "oncall", "g1"), "fake:9": self.pane("fake:9", "oncall", "g1")}
        asyncio.run(self.e.sync_groups(panes, [{"id": "fake:1", "state": "hibernated", "group": "oncall"}]))
        self.assertEqual(self.term.collapsed, [])

class SurviveReboot(unittest.TestCase):
    def setUp(self):
        self.e = Engine(Config(), [GroupTerm()])
        self.term = self.e.terminals[0]
        self.e.state.update(groups={}, suggested={}, keep={}, closed=[], tabs={}, awake={})
        self.pane = Pane(key="fake:1", tty=None, name="", focused=False, shell=True, order=(), term=self.term)
        self.rec = {"agent": "claude", "session_id": "s1", "cwd": "/w", "command": "claude --resume s1",
                    "title": "trial speed", "config_dir": None, "transcript": None}

    def test_remembers_awake_sessions_but_writes_rarely(self):
        self.e.remember_awake(self.pane, dict(self.rec), now=1000)
        self.assertEqual(self.e.state["awake"]["fake:1"]["seen_at"], 1000)
        self.e.remember_awake(self.pane, dict(self.rec), now=1030)  # same session, under a minute later
        self.assertEqual(self.e.state["awake"]["fake:1"]["seen_at"], 1000)
        self.e.remember_awake(self.pane, dict(self.rec, title="renamed"), now=1031)  # something changed: write
        self.assertEqual(self.e.state["awake"]["fake:1"]["title"], "renamed")

    def test_agent_killed_by_a_reboot_comes_back_hibernated(self):
        self.e.state["awake"]["fake:1"] = dict(self.rec, seen_at=1000)
        with mock.patch("tabnap.engine.procs.boot_time", return_value=2000):
            asyncio.run(self.e.agent_gone(self.pane))
        hib = self.e.state["tabs"]["fake:1"]
        self.assertEqual((hib["session_id"], hib["command"], hib["reason"]), ("s1", "claude --resume s1", "reboot"))
        self.assertNotIn("fake:1", self.e.state["awake"])

    def test_after_a_reboot_the_resume_command_is_pretyped_unless_the_terminal_offers_resume(self):
        for offers, typed in ((False, True), (True, False)):
            self.e.state["awake"]["fake:1"] = dict(self.rec, seen_at=1000)
            self.term.sent = []
            with mock.patch("tabnap.engine.procs.boot_time", return_value=2000), \
                    mock.patch.object(self.term, "shell_ready", mock.AsyncMock(return_value=True), create=True), \
                    mock.patch.object(self.term, "offers_resume", return_value=offers, create=True):
                asyncio.run(self.e.agent_gone(self.pane))
            self.assertEqual(any("claude --resume s1" in t for t in self.term.sent), typed)
            self.assertEqual(self.e.state["tabs"]["fake:1"]["reason"], "reboot")  # Wake works either way

    def test_agent_quit_while_machine_stayed_up_is_forgotten(self):
        self.e.state["awake"]["fake:1"] = dict(self.rec, seen_at=3000)
        with mock.patch("tabnap.engine.procs.boot_time", return_value=2000):
            asyncio.run(self.e.agent_gone(self.pane))
        self.assertNotIn("fake:1", self.e.state["tabs"])
        self.assertNotIn("fake:1", self.e.state["awake"])


if __name__ == "__main__":
    unittest.main()


class ReadyTerm(FakeTerm):
    async def shell_ready(self, pane):
        return True


class SessionIdentity(unittest.TestCase):
    """A tab outlives the conversations run in it: nothing of an earlier one may stick to a later one."""

    def setUp(self):
        self.e = Engine(Config(), [ReadyTerm()])
        self.term = self.e.terminals[0]
        self.e.state.update(groups={}, suggested={}, keep={}, closed=[], tabs={}, awake={})

    def pane(self, name=""):
        p = Pane(key="fake:1", tty=None, name=name, focused=False, shell=False, order=(), term=self.term)
        self.e.panes[p.key] = p
        return p

    def live(self, sid, cwd="/w/proj"):
        return Live(FakeAgent(), os.getpid(), session_id=sid, transcript=None, cwd=cwd, status="idle")

    def test_new_session_does_not_take_the_previous_sessions_tab_name(self):
        pane = self.pane("✳ Old conversation")
        self.e.titled[pane.key] = ("s0", "Old conversation")  # we named this tab for s0
        self.assertEqual(self.e.title_for(pane, self.live("s1")), "proj")

    def test_hibernate_and_wake_decorations_are_never_a_title(self):
        for name in ("zz Old conversation", "… Old conversation"):
            self.assertEqual(self.e.title_for(self.pane(name), self.live("s1")), "proj", name)

    def test_same_sessions_own_tab_name_still_counts(self):
        pane = self.pane("✳ Renamed by hand")
        self.e.titled[pane.key] = ("s1", "Something older")
        self.assertEqual(self.e.title_for(pane, self.live("s1")), "Renamed by hand")

    def test_hibernated_title_follows_the_transcript(self):
        d = tempfile.mkdtemp()
        t = os.path.join(d, "s1.jsonl")
        with open(t, "w") as fh:
            fh.write('{"type":"ai-title","aiTitle":"Storage capacity expansion","sessionId":"s1"}\n')
        hib = {"agent": "claude", "session_id": "s1", "cwd": "/w", "command": "claude --resume s1",
               "transcript": t, "title": "Claude", "hibernated_at": 0, "freed_mb": 0, "reason": "reboot"}
        self.e.state["tabs"]["fake:1"] = hib
        with mock.patch("tabnap.engine.save_state"):
            row = asyncio.run(self.e.hibernated_row(self.pane("zz Claude"), hib, 100))
        self.assertEqual((row["title"], hib["title"]), ("Storage capacity expansion",) * 2)

    def test_wake_cds_into_the_folder_the_conversation_is_filed_under(self):
        self.pane()
        self.e.state["tabs"]["fake:1"] = {
            "agent": "claude", "session_id": "s1", "cwd": "/Users/x",
            "command": "claude --resume s1 --add-dir /Users/x/personal",
            "transcript": "/cfg/projects/-Users-x-personal/s1.jsonl",
            "title": "Cat litter box", "hibernated_at": 0, "freed_mb": 0, "reason": "auto"}
        with mock.patch("tabnap.engine.save_state"):
            asyncio.run(self.e.wake("fake:1"))
        self.assertIn("cd /Users/x/personal && claude --resume s1", self.term.sent[-1])

    def hib(self, sid="s1"):
        return {"agent": "claude", "session_id": sid, "cwd": "/w", "command": f"claude --resume {sid}",
                "title": "Data fetches", "hibernated_at": 0, "freed_mb": 0, "reason": "auto"}

    def test_its_own_session_starting_is_a_wake(self):
        pane = self.pane()
        self.e.state["tabs"]["fake:1"] = self.hib()
        with mock.patch("tabnap.engine.save_state"):
            asyncio.run(self.e.agent_started(pane, self.live("s1")))
        self.assertNotIn("fake:1", self.e.state["tabs"])
        self.assertEqual(self.e.state["closed"], [])

    def test_a_different_session_starting_keeps_the_hibernated_one_resumable(self):
        pane = self.pane()
        self.e.state["tabs"]["fake:1"] = self.hib()
        with mock.patch("tabnap.engine.save_state"):
            asyncio.run(self.e.agent_started(pane, self.live("s2")))
        self.assertNotIn("fake:1", self.e.state["tabs"])
        self.assertEqual([(c["session_id"], c["command"], c["reason"]) for c in self.e.state["closed"]],
                         [("s1", "claude --resume s1", "replaced")])

    def test_unknown_session_yet_leaves_the_record_alone(self):
        pane = self.pane()
        self.e.state["tabs"]["fake:1"] = self.hib()
        with mock.patch("tabnap.engine.save_state"):
            asyncio.run(self.e.agent_started(pane, self.live(None)))
        self.assertIn("fake:1", self.e.state["tabs"])


class ClickFeedback(unittest.TestCase):
    def test_refusal_shows_in_the_bar_instead_of_only_the_log(self):
        e, _ = engine_with(FakeAgent(status_now="working"))
        e.live["fake:1"][2]["status"] = "working"
        asyncio.run(e.click("fake:1"))
        self.assertIn("wait until it's idle", e.bar("fake:1", "✳ Idle"))

    def test_click_marks_the_tab_before_the_slow_part(self):
        e, _ = engine_with(FakeAgent())
        seen = []

        async def slow_hibernate(key, **kw):
            seen.append(e.bar(key, "✳ Idle"))
        e.hibernate = slow_hibernate
        asyncio.run(e.click("fake:1"))
        self.assertEqual(seen, ["… Hibernating"])

    def test_bar_falls_back_once_the_notice_expires(self):
        e, _ = engine_with(FakeAgent())
        e.notice["fake:1"] = ("⚠ old", 0)
        self.assertEqual(e.bar("fake:1", "✳ Idle"), "✳ Idle")


class Updates(unittest.TestCase):
    def setUp(self):
        self.e = Engine(Config(), [FakeTerm()])
        self.e.state.update(update={}, seen_version="", just_updated=None)
        self.e.state.pop("just_updated")

    def test_note_version_says_what_changed_after_an_update(self):
        self.e.state["seen_version"] = "0.0.1"
        self.e.note_version()
        self.assertEqual(self.e.state["just_updated"]["from"], "0.0.1")
        self.e.state.pop("just_updated")
        self.e.note_version()  # the next start is not an update
        self.assertNotIn("just_updated", self.e.state)

    def test_newer_release_respects_the_switch(self):
        self.e.state["update"] = {"checked": 1, "latest": {"version": "99.0.0", "tag": "v99.0.0"}}
        self.assertEqual(self.e.newer_release(), "99.0.0")
        self.e.cfg.update_check = False
        self.assertEqual(self.e.newer_release(), "")

    def test_install_refuses_without_a_newer_release(self):
        self.e.state["update"] = {"checked": 1, "latest": {"version": "0.0.1", "tag": "v0.0.1"}}
        with self.assertRaises(ActionError):
            asyncio.run(self.e.install_update())

    def test_failed_check_keeps_the_last_answer(self):
        self.e.state["update"] = {"checked": 5, "latest": {"version": "99.0.0", "tag": "v99.0.0"}}
        with mock.patch("tabnap.updates.fetch_latest", side_effect=OSError("offline")):
            info = asyncio.run(self.e.check_update())
        self.assertTrue(info["error"])
        self.assertEqual(self.e.state["update"]["checked"], 5)
