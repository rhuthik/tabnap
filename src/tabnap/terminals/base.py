"""What a terminal integration provides."""
from dataclasses import dataclass, field

SHELLS = {"zsh", "bash", "fish", "sh", "dash", "ksh", "tcsh", "nu", "login", "xonsh", "elvish"}
PLACEHOLDER_TITLES = {"", "Chat", "Default", "claude", "Claude Code", "codex", "node"}


def is_shell(command):
    return (command or "").lstrip("-").split("/")[-1] in SHELLS


@dataclass
class Pane:
    key: str                 # globally unique: "<terminal>:<id>"
    tty: str | None
    name: str                # the tab / pane title as the terminal shows it
    focused: bool
    shell: bool              # a shell is in the foreground (a prompt is showing)
    order: tuple
    group: str = ""          # name of the tab group the pane is in ("" if none or unsupported)
    group_id: str = ""       # the terminal's id for that group (names can repeat across windows)
    group_collapsed: bool = False
    term: "Terminal" = field(repr=False, default=None)
    ref: object = field(repr=False, default=None)


@dataclass
class Look:
    """How the engine wants a pane to look. Adapters apply what they can and skip the rest."""
    state: str               # working | waiting | idle | hibernated | waking
    title: str = ""
    agent: str = ""
    idle_glyph: str = ""
    sets_title: bool = True
    status_text: str = ""    # the line shown for a hibernated tab ("hibernated 2h · 340 MB freed")
    bar: str = ""            # the clickable status bar text ("✳ Idle 12m · Hibernate")


class Terminal:
    kind = ""
    has_panel = False        # can host the web panel in its own UI
    problem = ""             # why the last connect attempt failed, with what to do about it (doctor, setup page)
    retry_in = 30            # seconds until the next connect attempt after one fails

    @property
    def prefix(self):
        return self.kind

    def __init__(self, cfg):
        self.cfg = cfg
        self.up = False
        self.keys = {}       # pane key -> last keystroke time, if the terminal can tell us
        self.all_keys = None # every pane key that exists, watched or not (None: same as panes())

    async def start(self, engine):
        """Connect. Return False if this terminal isn't running or usable here."""
        return False

    async def panes(self):
        return []

    async def screen(self, pane, drop_faint=False):
        """(lines, cursor_row) of the visible screen. drop_faint: leave out dim text, which is what
        agents use for placeholders and suggested prompts (so they don't look like a typed draft)."""
        return [], 0

    async def shell_ready(self, pane):
        return False

    def offers_resume(self, agent):
        """Whether the terminal itself offers to resume `agent`'s conversation in a tab a reboot emptied."""
        return False

    async def send(self, pane, text):
        """Type text into the pane. \\x03 (Ctrl-C), \\x15 (Ctrl-U) and \\r (Enter) are keys."""

    async def apply(self, pane, look):
        """Decorate the pane for `look`, or take our decorations off when look is None."""

    async def pulse(self, pane, on):
        """Light up (or not) a tab that needs you."""

    async def focus(self, pane):
        pass

    def groups_supported(self):
        """Can this terminal put tabs in named groups?"""
        return False

    async def close(self, pane):
        """Close the pane (its tab, if it is the only pane)."""
        raise NotImplementedError

    async def pulse_group(self, group_id, name, on):
        """Light up (or not) a collapsed group that hides a tab needing you."""

    async def set_group(self, panes, name):
        """Put the tabs of `panes` into the tab group `name` (created if needed). No-op without groups."""

    async def ungroup(self, panes):
        """Take the tabs of `panes` out of whatever group they're in."""

    async def set_collapsed(self, group_id, collapsed):
        """Collapse or expand a tab group."""

    async def agent_status(self, pane):
        """The terminal's own idea of the agent's state, if it has one ({status, detail})."""
        return {}

    async def run(self, engine):
        """Background work of this terminal (keystroke monitor, title spinner); runs while up."""

    async def revert_all(self):
        pass

    async def on_config(self, cfg, changed_keys):
        """Settings changed while running (cfg is already updated)."""
