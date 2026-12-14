# Changelog

## Unreleased

## 0.2.5 (2026-12-14)

- tmux **Set up** in the setup window works on a fresh account. It failed with "No such file or directory:
  ~/.config/tabnap/tabnap.tmux" because that folder didn't exist yet.
- The installer puts ~/.local/bin on your PATH when it isn't (uv from Homebrew doesn't), so new terminals
  find `tabnap`.

## 0.2.4 (2026-12-14)

- Works with iTerm2 3.7.10. tabnap reconnects after iTerm2 restarts (an update, say). Before, it kept
  retrying over the old connection and stayed disconnected until it was restarted, so tabs lost their
  names in the meantime.
- Uses iTerm2's own Claude Code integration instead of doing the same thing twice. Where iTerm2 shows a
  tab's working / waiting / idle dot, tabnap no longer adds ● to the title. On iTerm2 3.7.10, which marks a
  collapsed group when a tab in it needs you, tabnap no longer blinks the group; tabs that need you still
  blink. After a reboot, tabs whose agent was killed still come back hibernated, but tabnap leaves the
  prompt empty when iTerm2 shows its own Resume banner (both would type a command); Wake still works.
- **Set up iTerm2** gives the full look: tabs show the folder and the agent's status under the title
  (iTerm2's rich tab content), and a narrower tab bar. It then opens iTerm2's setup for its Claude Code
  integration if that isn't installed; the setup window has a row for it too.
- The installer is one command with no questions and no PyPI: it installs uv if needed (no prompt), then
  tabnap and its dependencies from the release's wheelhouse on GitHub (`tabnap-wheelhouse.tar.gz`, built
  by `scripts/wheelhouse.sh` and attached to each release by CI), with a download progress bar. On some
  networks uv couldn't reach PyPI and the install failed after three timeouts. Updates use the wheelhouse
  too. It needs no git (a Mac without the developer tools has none, and its stand-in opens an "install the
  command line tools" dialog that looked like a hang), shows numbered steps, and waiting for tabnap to
  start shows a seconds counter. Python is pinned to 3.12.

## 0.2.3 (2026-12-10)

- Running the installer again while tabnap is running no longer leaves tabnap stopped. macOS was still
  unloading the old service when the installer started the new one ("Bootstrap failed: 5: Input/output
  error"); it now waits for the old one to go and retries.
- **Set up iTerm2** finishes the look: it brings iTerm2 to the front before opening the sidebar (iTerm2
  disables that menu while another app, like the setup window, is in front, and the error stopped the
  rest of the setup after the colours), opens a new window when the tab bar moved (open windows keep
  theirs until iTerm2 restarts), and keeps the tab bar visible with a single tab. If a part fails, the
  others still run and the setup window says which.
- Group suggestions work from the start and can start new groups. Before, they only ran once you had
  a group, and Claude could only pick an existing one. Now, for a session on a clearly separate topic,
  the session list asks "Start a new group “billing” with this session?"; later sessions on that topic are
  offered that group. Nothing is filed until you say yes.
## 0.2.2 (2026-12-10)

- iTerm2 connects on a fresh Mac. iTerm2 only gives out API access after macOS asks the user whether the
  asking program may control it, and macOS can't show that question for a background service, so the
  request just failed. The Tabnap app now asks ("Tabnap wants to control iTerm2", once) and hands the
  answer to the service.
- `tabnap doctor` and the setup window say why tabnap isn't connected to iTerm2 and what to do: iTerm2
  not running, its Python API off or needing a restart, macOS blocking it, or the permission question
  waiting for an answer.
- **Set up iTerm2** gives iTerm2 tabnap's look by default: the maintainer's setup, captured in
  `look.json` with `tabnap look export`: dark colours in light and dark mode, Monaco 16, the Minimal
  theme, tabs in a bar on the left, a status bar with CPU, memory, network, git, folder and the
  Wake/Hibernate button, and the sidebar with the session list and Notes. **Keep my look** (or
  `tabnap setup iterm --keep-look`) only adds the button and the sidebar.
- Hibernated tabs get a pixel-art sleeping icon (`sleeping.png`) instead of the drawn moon; `iterm.icon` still
  overrides it.
- New defaults, matching the maintainer's setup: auto-hibernate on (after 40 idle minutes), the session
  list called "Claude sessions" and showing your last prompt and reply, group suggestions on (asks before
  filing), and crash snapshots in `~/.local/state/tabnap/snapshots`. Settings you already chose stay.
- The Tabnap app is only rebuilt when the window itself changes, not on every update, so macOS doesn't ask
  about iTerm2 again after each one.
## 0.2.1 (2026-12-10)

- Setup window: **Install iTerm2** downloads it from iterm2.com and shows progress on the button
  (downloading %, unpacking, checking the signature) instead of running Homebrew, which could wait
  forever on a password or an update without saying so. The download must be signed by iTerm2's
  developer, and iTerm2 opens when it's done.
- Setup window: one **Set up iTerm2** step does what took several manual steps: it adds the
  Wake/Hibernate button to every profile with a status bar, turns the status bar on in the default
  profile when none has one, and opens the Toolbelt with the session list. `tabnap setup iterm` does
  the same from a terminal.
- Setup window: the checklist only redraws when something changes, so a click can't land on a button
  that's being replaced.

## 0.2.0 (2026-12-01)

- **Tabnap window** (macOS): setup, a walkthrough, updates and the session list in one native window. The
  installer opens it: it checks for Claude Code / Codex, installs iTerm2 with Homebrew, turns on the Python
  API, adds the status bar button and sets up tmux, then lets you pick features and walks through what
  tabnap does. Open it later from Spotlight or with `tabnap app`.
- **Updates**: tabnap checks GitHub for a new release once a day, shows its notes in the window and the
  session panel, and installs it with one click (or `tabnap update`). After an update the window shows
  what's new. `features.update_check` turns the check off.
- **Tab groups**: file related tabs into iTerm2 tab groups by rule or by hand, fold groups whose tabs
  are all asleep, restore them after a reboot, and (optionally) ask before filing a new session where
  Claude suggests.
- iTerm2: working tabs get a static ● instead of an animated spinner. Each spinner frame was a
  tab rename, and iTerm2 reloads the profile and redraws the whole tab bar on every rename, so with
  many tabs open the spinner alone kept iTerm2 and WindowServer busy.
- Snapshots: the last one written before a crash or reboot is always kept, and
  `tabnap snapshot --before-boot` prints it. Before, three new snapshots after the reboot pushed it out.
- Sessions that were running when the machine rebooted come back as hibernated tabs with their
  resume command pre-typed. Before, only hibernated tabs kept a resume command, so a running
  session's tab came back as a bare shell and Wake said "no agent in that tab".
- A conversation open in two tabs no longer pulls the second tab into the first one's group (the
  group restore treated it as the conversation moving to a new tab).
- Claude sessions started through a wrapper that launches from another folder with `--add-dir` now
  record the folder the conversation belongs to, so resuming finds it.
- `tabnap ungroup <tab>...` takes tabs out of their group for good.
- A new conversation in a tab no longer takes the name of the one before it. Until it had a title of
  its own, its title was read back from the tab name, which was still the earlier conversation's
  (or its "zz" mark).
- Hibernated tabs pick up their conversation's title once it has one, instead of keeping a
  placeholder such as "Claude" saved before the title existed.
- Waking resumes from the folder the conversation is filed under, which also fixes tabs hibernated
  before the `--add-dir` fix above.
- Starting a different conversation in a hibernated tab no longer counts as waking it: the
  hibernated one keeps its resume command in the closed list (the log says so) instead of vanishing.
- The status bar button answers at once. Hibernating takes several seconds and iTerm2 gave up on the
  button after about 5, so a click looked like it did nothing. The tab now says "… Hibernating" or
  "… Waking" straight away. When a click can't be done (busy, draft in the input box, background
  job), the bar shows why for a few seconds instead of only the log.
- Tab groups. `[groups]` rules (`name = regex` matched against the tab title or folder) file
  sessions into iTerm2 tab groups. A group collapses once all its tabs are hibernated and expands
  when one wakes (`features.collapse_groups`). The panel and `tabnap top` show group headings, and
  the panel has a "Sleep idle" button per group. `tabnap groups` suggests rules from the folders
  your tabs are in, and `tabnap hibernate --group <name>` puts one group's idle sessions to sleep.
  `tabnap group <name> <tab>...` (and `POST /api/groups`) files tabs into a group by hand.
  Groups get dark, muted tints; set your own with `iterm.group_colors`.
- Tab groups survive a reboot or restore: tabnap remembers each conversation's group and puts its
  new tab back in it. A tab you take out of a group stays out.
- A collapsed group blinks when a tab inside it needs you.
- Panel questions, nothing happens until you answer: "Put this session in <group>?" (opt-in
  `features.group_suggestions`, which asks Claude Haiku to pick the group) and "Still need this tab?"
  for tabs hibernated `stale_days` (7) days, with Keep / Close tab.
- iTerm2: a tab closing mid-scan (`SESSION_NOT_FOUND`) was treated as a lost connection, and the
  reconnect left the old socket open, so it kept the status-bar RPC and every retry failed with
  `DUPLICATE_SERVER_ORIGINATED_RPC` until the daemon was restarted. The scan now skips the closed
  tab, and a reconnect closes the old connection first.
- A terminal that accepts the connection but never answers (iTerm2 mid-restart) no longer freezes the
  daemon: connecting now times out after 20 s and retries.
- iTerm2: reconnect after iTerm2 restarts or updates. The iterm2 library kept the first auth cookie,
  which iTerm2 rejects once used, so the daemon stayed disconnected until restarted.
- iTerm2: a session resumed by hand (not through tabnap) keeps its title.
- iTerm2: a tab woken after a daemon restart could show just "claude" instead of its title. The
  title setting is now restored before the agent starts, so iTerm2's own title bits survive.
- iTerm2: a daemon restart could strip the title of an awake agent tab (it mistook the tab's title
  setting for a hibernated tab's).
- iTerm2: Codex tabs with an empty input box were treated as having a draft, so Sleep all idle and
  auto-hibernate skipped them (iTerm2 reports blank cells as NUL).

## 0.1.0 (2026-11-02)

First release.

- Hibernate, wake and refresh Claude Code and Codex CLI sessions in iTerm2 and tmux.
- Auto-hibernate after N idle minutes, with safety checks (working, waiting, drafts, dialogs,
  background shells, `/loop`, pinned, focused tab).
- "Needs you" pulse, `tabnap top`, iTerm2 Toolbelt panel and status-bar button, browser panel.
- Interactive installer with opt-in features; one-line install script.
