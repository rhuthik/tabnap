# tabnap

**Put idle Claude Code and Codex sessions to sleep and get the memory back, without losing the tab.**

You keep a dozen agent tabs open, and each idle one still holds 150–500 MB (more once MCP servers and slow leaks pile up). tabnap quits an idle agent cleanly. The tab stays where it was, with the resume command already typed at the prompt. Press Enter, or click Wake, and you're back in the same conversation.

![tabnap in iTerm2: one session put to sleep from the panel, then Sleep all idle, then one woken with Enter](docs/hero.gif)

On the author's machine, 17 hibernated Claude Code tabs freed **6.2 GB**.

## What you get

- **Hibernate / wake / refresh** a session from a session list, the CLI, or (in iTerm2) a status-bar button.
  - **Refresh** quits and resumes in one step: same conversation, fresh process, any leaked memory gone.
- **Auto-hibernate** after N idle minutes (opt-in). It never touches a session that is working, waiting for you, running a background shell or `/loop`, has a draft in its input box, is pinned, or is the tab you're looking at.
- **"Needs you" pulse**: a tab blinks when its agent finishes or asks for something while you're in another tab (opt-in).
- **Session list**, everywhere:
  - `tabnap top` in any terminal, or as a tmux popup;
  - a sidebar panel in iTerm2;
  - `tabnap panel` in a browser.
- **Optional context**: your last prompt and the agent's last reply under each session, read from local transcripts.
- **Tab decorations**:
  - tmux: state labels (`●` working, `!` waiting, `zz` asleep) in the status line.
  - iTerm2: a ● on working tabs, a sleeping icon and a purple status line.

<img src="docs/panel.png" width="420" alt="The tabnap panel: three sessions awake with their last prompt and reply, one hibernated">

## Install

```sh
curl -fsSL https://raw.githubusercontent.com/rhuthik/tabnap/main/install.sh | sh
```

This installs the `tabnap` command with [uv](https://docs.astral.sh/uv) (or pipx), starts the daemon at login, and on a Mac opens the **Tabnap window** (`~/Applications/Tabnap.app`):

- **Set up**: checks for Claude Code / Codex, downloads iTerm2 from iterm2.com if you don't have it (checking it's signed by iTerm2's developer), turns on its Python API before iTerm2's first start, then in one click adds the Wake/Hibernate button to the status bar (turning the status bar on if no profile shows one) and opens the sidebar with the session list. Also sets up tmux.
- **Features**: switch each one on or off.
- **Walkthrough**: what tabnap does and how to use it. Reopen it any time from the window.

The first time tabnap connects to iTerm2, macOS asks whether **Tabnap may control iTerm2**: click OK. **Set up iTerm2** then gives iTerm2 tabnap's look (dark colours, tabs on the left with the folder and status under each, a status bar with the Wake/Hibernate button, the sidebar with the session list and Notes); **Keep my look** only adds the button and the sidebar. It then opens iTerm2's own setup for its Claude Code integration (iTerm2 3.7.10+), which shows each Claude tab as working, waiting or idle; tabnap reads that status and leaves the working dot and group attention marks to iTerm2. Maintainers change the look by setting up their own iTerm2 and running `tabnap look export`.

Over SSH, on Linux, or with `TABNAP_CLI=1`, the same questions are asked in the terminal (`tabnap install`). Nothing is installed system-wide.

The window is a small native app showing a page from the daemon. Its prebuilt binary ships in the package (source in [`macos/`](macos/)), and tabnap assembles and ad-hoc signs the app on your Mac, so Gatekeeper doesn't block it. Open it from Spotlight, or with `tabnap app`.

<details><summary>Manual install</summary>

```sh
uv tool install "tabnap[iterm] @ https://github.com/rhuthik/tabnap/archive/refs/heads/main.tar.gz"   # or: pipx install ...
tabnap install          # interactive; `tabnap install --yes` takes the defaults
```

Drop `[iterm]` on Linux or if you only use tmux.
</details>

**Requirements:**
- macOS or Linux, Python 3.11+ (uv fetches it for you).
- Claude Code and/or Codex CLI.
- One of:
  - **tmux**, which works inside any terminal emulator (Ghostty, Alacritty, Kitty, WezTerm, Terminal.app…);
  - **iTerm2** with the Python API enabled (tested on 3.7). The installer offers to turn it on.

## Use

| | |
|---|---|
| `tabnap top` | the session list: `h` hibernate · `w` wake · `r` refresh · `p` pin · `a` auto · `⏎` jump to the tab |
| `tabnap status` | the same, printed once |
| `tabnap hibernate <tab>` / `wake` / `refresh` | `<tab>` is part of the title, an agent name, or a tab id |
| `tabnap hibernate --idle` | put every idle session to sleep now (also **Sleep all idle** in the panel, `H` in `top`) |
| `tabnap pin <tab>` | never auto-hibernate this one (`unpin` to undo) |
| `tabnap groups` | your tab groups, plus suggested rules from the folders your tabs are in (`--apply` saves them) |
| `tabnap hibernate --group <name>` | put a group's idle sessions to sleep |
| `tabnap group <name> <tab>...` | put tabs in a group by hand (moves them out of any other group) |
| `tabnap ungroup <tab>...` | take tabs out of their group; they stay out |
| `tabnap auto on\|off` | auto-hibernate switch |
| `tabnap panel` | the session panel in your browser |
| `tabnap start` / `stop` / `restart` | run the daemon now and at login / stop it / restart after a config edit |
| `tabnap doctor` | what tabnap can see, if something looks off |
| `tabnap snapshot` | the latest crash snapshot as paste-able `cd … && claude --resume …` lines (`--before-boot`: the last one before a crash or reboot, which is always kept) |

**tmux:** `prefix + N` opens the session list in a popup. Hibernated windows show `zz <title>` in the status line.

![tabnap in tmux: two sessions put to sleep, one woken again](docs/demo.gif)

**iTerm2:** View → Toolbelt → **Agent sessions** for the sidebar (rename it with `panel_title`). The status-bar button reads `✳ Idle 12m · Hibernate` or `zz Hibernated · ▶ Wake`; click it to toggle.

## Configure

Settings apply without a restart:

- the **gear** in the session panel has the common ones (auto-hibernate rules, features, title);
- `tabnap config` lists every setting, and `tabnap config set <key> <value>` changes one;
- editing `~/.config/tabnap/config.toml` (or `tabnap config edit`).

```sh
tabnap config set idle_minutes 30
tabnap config set auto.max_awake 6                   # cap: the longest-idle sessions sleep first
tabnap config set auto.agents claude                 # only auto-hibernate Claude Code
tabnap config set auto.skip_dirs "~/work/infra, ~/work/live-*"   # never auto-hibernate here
tabnap config set features.context on               # show your last prompt and the reply
tabnap auto on                                       # the auto-hibernate switch itself
```

| Setting | Default | |
|---|---|---|
| `idle_minutes` | 40 | auto-hibernate after this many idle minutes |
| `auto.max_awake` | 0 | keep at most N awake; idle ones (5+ min) sleep longest-idle first. 0 = no cap |
| `auto.agents` | claude, codex | which agents auto-hibernate may touch |
| `auto.skip_dirs` | – | folders auto-hibernate leaves alone (manual still works) |
| `features.context` | off | your last prompt + the agent's reply in the session list |
| `features.needs_pulse` | on | blink tabs that finish or wait for you |
| `features.title_spinner` / `tab_icon` | on | iTerm2 tab decorations |
| `groups` | – | file sessions into tab groups: `oncall = "CSTFP-\\d+\|^~/work/oncall(/\|$)"`, a regex searched in the tab title and folder; first match wins |
| `iterm.group_colors` | – | tab group colors, e.g. `oncall = "#5c3a3a"`. Groups not listed get a dark, muted tint picked from their name, not iTerm2's bright default |
| `features.group_suggestions` | off | when a new session isn't in a group, ask Claude (Haiku, via `claude -p`) which group fits, and ask **you** in the panel before moving it. Sends the session's title, folder and last prompt |
| `stale_days` | 7 | the panel asks whether you still need a tab that has been hibernated this many days: **Keep** (ask again after another stretch) or **Close tab** (its resume command is kept in the state file). 0 = never |
| `features.collapse_groups` | on | iTerm2: collapse a group once every tab in it is hibernated, expand it when one wakes |
| `panel_title` | Agent sessions | heading of the session list |
| `claude.resume_by_dir` | – | how each Claude config dir resumes, e.g. `"~/.claude-profiles/*" = "claude-{profile} --resume {id}"` |
| `snapshot.dir` | – | crash insurance: every 15 min, write every session and its resume command here (private files). After a crash, `tabnap snapshot` prints them ready to paste |

**Tab groups** (iTerm2 3.7+, which has named, collapsible tab groups): a `[groups]` rule files a matching session into that group the first time tabnap sees it. A tab you've already put in a group by hand stays in that group. The panel and `tabnap top` list sessions group by group, and on tmux this is the only grouping.

tabnap remembers each conversation's group, so after a reboot or a restore its tab goes back into that group. A session that was still running when the machine went down comes back hibernated, with its resume command pre-typed. If you take a tab out of its group, it stays out. When a tab inside a collapsed group needs you, the group itself blinks.

```toml
[groups]
oncall = "CSTFP-\\d+|^~/work/oncall(/|$)"
infra = "^~/work/infra(/|$)"
```

Per session: **pin** a session (📌 in the panel, `tabnap pin <tab>`) to keep it awake.

Flags such as `--model`, `--permission-mode`, `--dangerously-skip-permissions` and `--add-dir` (Claude), and `-m`, `--profile`, `--sandbox` and `-c` (Codex), are carried over to the resume command.

## How it works

1. **Find agents.** Every 3 seconds the daemon matches terminal panes (iTerm2 sessions, tmux panes) to agent processes by tty.
2. **Read state, not screens.**
   - Claude Code: its session file (`~/.claude/sessions/<pid>.json`) gives the session id and busy/idle.
   - Codex: its thread database and rollout file give the same.
   - The screen is read only to make sure there's no draft or open dialog before quitting.
3. **Quit cleanly.** Claude Code gets SIGINT; its MCP servers exit with it. Codex gets Ctrl-C typed into the pane. Leftover children are stopped only if they're still the same processes.
4. **Leave the tab ready.** A banner replaces the agent's exit line, and `cd <dir> && claude --resume <id> …` is typed at the prompt but not run.
5. **Wake** runs that command. When the agent shows up on the tty again, the tab is marked awake.

Everything stays on your machine. The panel and API listen on `127.0.0.1` only and need a per-install token.

## Caveats

- **Codex frees less.** Recent Codex versions keep threads in a shared `codex app-server` daemon, so hibernating a Codex tab frees the TUI (~100–450 MB) but not the shared daemon.
- **Codex session matching is a best guess.** Codex doesn't link a TUI process to its thread on disk, so tabnap matches by working directory and start time. Auto-hibernate skips a Codex tab when the match is ambiguous. A manual hibernate reads the real id from Codex's exit message.
- **Undocumented internals.** tabnap relies on internal files of both agents, tested with Claude Code 2.1.3xx and Codex 0.16x. A format change can break detection; `tabnap doctor` shows what it sees.
- **Shared tmux windows.** tmux labels are per window, so two agents split in one window share a label.

## Updates

Once a day tabnap asks GitHub for its newest release (one request that carries only tabnap's version; turn it off with `tabnap config set features.update_check off`). When there's a new one, the Tabnap window and the session panel say so and show the release notes. **Update** installs it with uv or pipx, the same way you installed tabnap, and restarts the daemon. After an update, the window shows what changed. From a terminal: `tabnap update` (`--check` only looks).

An install from a git checkout (`uv tool install -e .`) is left alone; update it with `git pull`.

**Releasing** (maintainers): bump the version in `pyproject.toml` and `src/tabnap/__init__.py`, move the changelog's Unreleased notes under the version, then tag and publish a GitHub release named `vX.Y.Z` with those notes as its body. CI (`.github/workflows/release.yml`) attaches `tabnap-wheelhouse.tar.gz` (`scripts/wheelhouse.sh`), which the installer and updates install from, so neither needs PyPI. Everyone's tabnap picks it up within a day. If `macos/` changed, run `macos/build.sh` and commit its output first.

## Uninstall

```sh
tabnap uninstall      # stops the daemon, removes tab decorations, the tmux.conf line and Tabnap.app
uv tool uninstall tabnap
```

## Contributing

Adding a terminal or an agent means writing one class:
- a terminal implements `tabnap/terminals/base.py` (list panes, read the screen, send keys, decorate);
- an agent implements `tabnap/agents/base.py` (detect, find the session, status, resume command).

Run the tests with `python -m unittest discover -s tests`.

## License

MIT
