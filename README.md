# Claude AutoShutdown — shut down Windows or Linux only after every Claude Code session has really finished

A small desktop app for people who leave Claude Code (or Cowork) agents working and walk away: it
turns the computer off, or locks it, hibernates or puts it to sleep, only once **every** session and
subagent has stopped working. Python + Tkinter, no third-party packages at runtime.

![Claude AutoShutdown monitoring live Claude Code sessions](docs/monitor.png)

**It starts disarmed and in dry-run mode: nothing is switched off until you change both.**

Ubuntu / Debian:

<!-- ci: readme-linux -->
```bash
sudo apt-get update
sudo apt-get install -y git python3 python3-tk
git clone https://github.com/kamiljan11/claude-autoshutdown.git ~/src/claude-autoshutdown
cd ~/src/claude-autoshutdown
./install-linux.sh
```

Then open **Claude AutoShutdown** from the app menu (or run `python3 autoshutdown.py`). Within a
minute you see the list of your running Claude Code sessions, each marked WORKING or IDLE, and the
checklist of everything that still blocks the action. Windows: [Install](#install).

[![Python](https://img.shields.io/badge/python-3.12%2B-blue)](#requirements)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-lightgrey)](#requirements)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

UI in **English and Polish** (the `PL` / `EN` button in the header). Code comments are mostly Polish.
Adding another language is one dictionary in [`i18n.py`](i18n.py).

## Read this before the first start

**How to stop it, at any moment:**

- during the countdown: **CANCEL**, `Esc`, or close the countdown window;
- any time: **DISARM**, or close the program;
- without touching the program: create a file named `STOP` in the program folder
  (Linux `touch STOP`, Windows PowerShell `New-Item STOP`, `cmd` `type nul > STOP`).

**What it costs when you let it act:** the default action is *shut down*, and on Windows it closes
programs by force (`/f`), so unsaved work in other programs is lost ("Force close apps" in Settings).
To act for real you have to untick **Dry run** in Settings and click **ARM**.

**Try it without risk:** leave Dry run ticked; at the end of the countdown it only writes a log line.
To see the whole chain on made-up sessions, without Claude Code and without your own projects:

<!-- ci: readme-linux -->
```bash
python3 ultimate_test.py
```

It builds a temporary fake `~/.claude`, starts stand-in processes, and runs the program through 13
stages in under a minute. In the last stage a window opens and arms itself with the action set to
*do nothing*. Nothing on your computer is switched off. Expected end of the output:

```
[..] PASS  the whole chain reached the action
[..]           | [..] ACTION EXECUTED: Do nothing (log only) - nothing executed
[..] RESULT: 13/13 stages passed
```

---

## Why this exists

Claude Code has no built-in "turn the computer off when you're done". So you set up a long task —
an audit, a refactor, a batch of agents in a loop — and then you have two bad options:

- **Leave the PC on all night.** The agents finish at 2 AM; the machine hums until you wake up,
  doing nothing. The same when you go out: tasks finish in an hour, the computer idles for six.
- **Use a timer or Windows' own idle sleep.** Both fire on a clock, not on *work*. A timer cuts an
  agent off mid-edit. Windows' idle sleep counts *your* mouse and keyboard, not the agent's
  activity — so people disable it entirely, and we're back to option one.

This tool replaces "off at 3 AM" with **"off when the work is actually done"** — and it is
deliberately paranoid about what "done" means, because getting it wrong destroys an hour of
agent work at the worst possible moment.

## Why the obvious signals don't work

| Naive signal | Why it fails |
|---|---|
| "No CPU usage" | An idle Claude Code session and a working one occupy the *same* CPU range — measured below |
| "Log file hasn't changed in N minutes" | During `/compact` or an API rate-limit wait the transcript is frozen for minutes while the agent is very much alive |
| "The process exited" | Sessions stay resident between turns; the process living tells you nothing |
| "Window title / focus" | Says nothing about background subagents |

One rule underneath everything: **not knowing is never permission to shut down.**

---

## How it decides a session is finished

It reads the same on-disk state Claude Code writes, rather than guessing from system metrics:

| Source | What it gives |
|---|---|
| `~/.claude/sessions/<PID>.json` | registry of live sessions: PID, session id, cwd, `procStart`, name |
| `~/.claude/projects/<slug>/<sessionId>.jsonl` | transcript — `mtime` advances on every write |
| `.../<sessionId>/subagents/**/*.jsonl` | subagents, **including Workflow fan-outs in nested folders** |
| last transcript record | **turn state** — the single most important signal |

Every scan (default: every 10 s) re-reads the registry, so a session started a minute ago is
picked up on the next cycle. A session file whose process is gone is discarded. There is no
"list of known sessions" that could go stale.

### Turn state beats file silence

| Record | State | Meaning |
|---|---|---|
| `assistant` + `stop_reason: end_turn` | **CLOSED** | model answered, waiting for a human |
| `assistant` + `stop_reason: tool_use` | **OPEN** | tool call in flight |
| `user` (tool result or prompt) | **OPEN** | model is thinking / compacting / waiting on a rate limit |
| `isCompactSummary` | **OPEN** | context compaction in progress |
| anything else | **UNKNOWN** | **blocks shutdown** |

A session counts as idle only when its turn is closed **and** the transcript has been quiet
longer than the threshold **and** no subagent has written recently.

### Two failure modes that had to be engineered around

Both were found by an adversarial audit against real transcripts, not imagined:

- **The tail read window is adaptive.** A single JSONL record can be larger than the whole tail.
  On the development machine there were **494 records over 256 KB, the largest 5.1 MB** — almost
  all of them `user` records carrying tool results, i.e. exactly the "model just got a result and
  is still working" moment. With a fixed window the tail contained *no complete line at all*, and
  the session read as UNKNOWN. The reader now starts at 256 KB and grows (up to 16 MB) until it
  finds a conversation record.
- **An allow-list, not a noise-list.** Only `assistant` and `user` records decide turn state.
  Real transcripts also contain `frame-link` (946 occurrences), `pr-link` (155), `artifact-*` (30)
  and `permission-mode` — record types added *after* this program was written. With a noise-list,
  every new record type would silently erase a detected open turn.

### Why CPU usage is ignored

Measured on the development machine (6 samples, 5 s apart): sessions with a **closed** turn ran
at 0.9–2.0 % with peaks to **5.0 %**; a session actually working ran at 2.7 % peaking at 5.3 %.
The distributions overlap, so CPU carries no information. It stays as a column in the monitor —
to look at, not to decide with. At the original 3 % threshold every idle session falsely reported
"working" and the machine would never have shut down.

### Dead sessions and the process list

A session file survives its process. Stale entries are rejected in two steps: the PID must be
alive **and** the process start time must match `procStart` from the file (1 s tolerance). That
defeats Windows PID recycling — the same check Task Manager can't do for you.

The registry is the source of truth, but it is **cross-checked against the OS process list**: a
live Claude Code process (`claude-code\...\claude.exe`) with no registry entry blocks shutdown.
The desktop app's helper processes (renderer, GPU, crashpad — also named `claude.exe`) are
filtered out by path, so they don't cause false alarms.

---

## Safety — seventeen independent gates

Shutting down a machine is irreversible enough to deserve paranoia.

1. **Always starts disarmed.** Armed state is never inherited from the config file.
2. Arming requires a click and a confirmation listing every rule that will apply.
3. Every condition must be green **N polls in a row** (default 3). One flicker resets the counter.
4. **Countdown** (default 90 s) with a large CANCEL and `Esc`. Any session returning to work
   aborts it automatically. The "Execute now" button refuses keyboard focus, so a stray space bar
   cancels — never accelerates.
5. Requires the user to be idle (default 10 minutes without mouse or keyboard).
6. A **`STOP` file** in the program directory blocks the action unconditionally
   (`STOP`, `STOP.txt` or `stop.txt` — Explorer likes to append the extension silently).
7. **Guard processes** — while a process matching your pattern lives (e.g. `ffmpeg`), nothing happens.
8. **Single instance** — a second copy detects the first (PID + process start time) and exits
   instead of running the action twice. A lock file left by a crash blocks nothing.
9. **Scanner failure blocks.** "I can't see anything" does not mean "nothing is running".
10. **Cross-check against the OS process list** (see above).
11. **The last session disappearing still requires silence** — closing your last Claude window
    doesn't kill the machine 30 seconds later.
12. **Disarming aborts a running countdown**, and the executor re-checks armed state, the `STOP`
    file and scanner freshness immediately before acting.
13. **The watchdog watches itself.** The GUI loop cannot die silently on an exception, and if the
    scanner stops delivering data the header switches to `MONITOR SILENT` / `MONITOR DEAD`.
14. Every decision is logged, **including why it is still waiting** — the log records each change
    in the set of blockers, so "why is the machine still on this morning" has an answer.
15. **A broken `config.json` cannot turn into "shut down".** Every value is validated on load:
    `"false"` as a string stays false (Python's `bool("false")` is `True`), an unknown action
    becomes `nothing` rather than `shutdown`, a countdown of 0 is raised to 5 s, and every
    correction is written to the log. Saves are atomic, so a crash mid-write cannot leave
    half a file that parses as defaults.
16. **Failures are loud, not silent.** A crash under `pythonw` (no console) is written to
    `crash.log` and shown in a dialog instead of vanishing; a failed process scan for guard
    patterns blocks rather than reading as "clean"; a power command that hangs past its
    timeout is reported as a failure, because `subprocess` kills it — reporting success there
    was a lie.
17. **Countdown hygiene.** After any cancellation there is a 60 s cooldown before a new
    countdown may start, the action and mode are frozen when the countdown begins (changing
    settings mid-countdown cancels it), and the bell rings at the start and in the last 5 s,
    not every second.

---

## No dialogs — neither UAC nor "an app is preventing shutdown"

The program must turn the machine off with nobody at the keyboard, so no step may wait for a click.

- **No UAC prompt.** Shutting down your own machine needs only `SeShutdownPrivilege`, which a
  normal account has — not administrator rights. Verified: `shutdown /s /t 600 /f` returned
  **exit 0** from a non-elevated account (then immediately aborted). The app self-checks this
  privilege and **refuses to arm** if the chosen action isn't available.
- **No blocking screen.** Without `/f`, Windows can display "This app is preventing shutdown" and
  wait. The shutdown action uses `shutdown /s /t 0 /f`. The cost: unsaved work in other programs is
  lost. Switchable off in Settings.
- **Silent failure is detected.** The exit code is checked. If `shutdown.exe` rejects the command,
  the app logs `ACTION FAILED` with the full message, disarms and shows an error — instead of
  reporting success and leaving the machine on.

---

## Requirements — and will it work on your machine?

| | |
|---|---|
| **OS** | **Windows**, or **Linux with systemd**. Linux was used on Ubuntu 26.04 (GNOME, Wayland); the install commands above are run on a clean Ubuntu 24.04 container. Fedora, Arch and other desktops than GNOME are untried. macOS is not supported. |
| **Python** | **3.12 or newer**, with Tkinter. Tested: 3.12 (Ubuntu 24.04) and 3.14 (CI, Windows and Ubuntu). |
| **Packages** | None at runtime. `pytest` and `ruff` only for the tests. |
| **Claude Code** | Reads `~/.claude` and `~/.claude-*` (or only `CLAUDE_CONFIG_DIR` when set). Developed against Claude Code **2.1.24x–2.1.26x**. The session files are internal and undocumented, so a future release could change them; unknown formats block shutdown, they never permit it. |
| **Rights** | A normal user account. No administrator, no `sudo` at runtime. |

## Install

### Windows

The commands in this part were checked against the documentation of Python and PowerShell, **not run
on a Windows computer for this README**. CI runs the tests and builds the `.exe` on Windows.

1. Install [Python](https://www.python.org/downloads/) (the Python install manager gives you
   `python` and `pythonw`) and [Git](https://git-scm.com/downloads/win).
2. In PowerShell:

```powershell
git clone https://github.com/kamiljan11/claude-autoshutdown.git
cd claude-autoshutdown
python -c "import tkinter"      # no output = Tkinter is there
python ultimate_test.py         # optional: the no-risk run described above
pythonw autoshutdown.py         # start, without a console window
```

You can also double-click `Claude AutoShutdown.vbs`. VBScript is deprecated: Microsoft has announced
that Windows releases from 2027 ship it switched off, and then `pythonw autoshutdown.py` is the way
to start it. `Uruchom z konsola (diagnostyka).bat` starts it with a console that shows errors.

**Start at login** (starts disarmed): run in the program folder

```powershell
$s = (New-Object -ComObject WScript.Shell).CreateShortcut(
  (Join-Path ([Environment]::GetFolderPath('Startup')) 'Claude AutoShutdown.lnk'))
$s.TargetPath = (Get-Command pythonw).Source
$s.Arguments  = "`"$PWD\autoshutdown.py`""
$s.Save()
```

**Without Python:** `ClaudeAutoShutdown.exe` on the
[Releases](https://github.com/kamiljan11/claude-autoshutdown/releases) page is **version 1.1.0 (6
September 2026), older than this code**: it lacks later safety changes (for example, unknown user
idle time now blocks the action) and Linux support. It is not code-signed, so SmartScreen warns
("More info" → "Run anyway"). Prefer the source, or build your own: `pip install pyinstaller`, then
`python build_exe.py`.

### Linux

The block at the top is the whole installation. On Fedora the packages are `git python3-tkinter`
(untried). Options:

```bash
./install-linux.sh --autostart  # also start at login (it starts DISARMED)
./install-linux.sh --uninstall  # remove the shortcuts
```

Shutdown, suspend and lock go through logind, which lets the logged-in user do them without a
password. On a HiDPI screen the window size comes from `Xft.dpi` (`xrdb`, package
`x11-xserver-utils`), falling back to `~/.config/monitors.xml`; `CLAUDE_AUTOSHUTDOWN_SCALE=2` forces it.

## First run

The window shows **DISARMED**, and the Log tab starts like this:

```
[..] Program started (DISARMED, dry run, action: Shut down the computer, quiet 300s, user idle 600s)
[..] Screen scale 1 (source: ...)
```

With Claude Code running, its sessions appear within 10 seconds. If Claude Code has never run on
this computer, the log says `Scanner warning: .claude: folder not found: .../sessions` and nothing
can be shut down, which is intended.

## Update and remove

- Update: `git pull --ff-only` in the program folder, then restart the program.
- Remove on Linux: `./install-linux.sh --uninstall`, delete the program folder and
  `~/.cache/claude-autoshutdown`.
- Remove on Windows: delete `Claude AutoShutdown.lnk` from the Startup folder (`shell:startup`), the
  program folder and `%USERPROFILE%\.cache\claude-autoshutdown`.

## What it reads, keeps and sends

- **Reads:** Claude Code session files and transcripts, and the list of running processes. The
  Preview tab shows transcript text on screen.
- **Keeps,** in the program folder: `config.json`, `autoshutdown.log` (and `.log.1`; it contains
  session and folder names), `crash.log`, `instance.lock`, your `STOP` file, and
  `ultimate_test_report.log` after the test run. Outside it: `~/.cache/claude-autoshutdown/state.json`
  (armed or not, for other programs to read).
- **Sends:** nothing. The program has no network code.

## If something goes wrong

| You see | Way out |
|---|---|
| `git: command not found` | Install Git (the first two commands above). |
| `python3 not found` or `Tkinter is missing` from the installer | `sudo apt install python3 python3-tk` |
| `python: command not found` on Linux | The command is `python3`. |
| `Python 3.12 or newer is needed` | Your distribution is too old for this program; install a newer Python or distribution. |
| `Scanner warning: ... folder not found` | Claude Code has not run under this user. Start it once, or set `CLAUDE_CONFIG_DIR`. |
| Arming is refused | The dialog says why: the system does not allow the chosen action, or it cannot measure your idle time (install `xprintidle`, or untick "Require user to be idle" knowing what that means). |

**Report a problem:** open an [issue](https://github.com/kamiljan11/claude-autoshutdown/issues) with
your system, Python version and the last lines of `autoshutdown.log` (check them for private folder
names first), or write to hello@kamiljan.com.

## Configuration

`config.json` next to the program (see [`config.example.json`](config.example.json)):

| Key | Default | Meaning |
|---|---|---|
| `quiet_seconds` | 300 | silence per session before it counts as finished |
| `poll_seconds` | 10 | scan interval |
| `required_polls` | 3 | consecutive clean cycles required |
| `countdown_seconds` | 90 | time to cancel |
| `human_idle_required` | 600 | seconds without mouse/keyboard |
| `action` | `shutdown` | `shutdown` / `hibernate` / `sleep` / `lock` / `nothing` |
| `force_close_apps` | `true` | append `/f` so Windows shows no blocking screen |
| `arm_on_start` | `false` | arm automatically at launch (no clicking after a reboot) |
| `dry_run` | `true` | **turn off to actually shut down** |
| `language` | `auto` | `auto` = Windows display language if supported, else English; or `en` / `pl` |
| `guard_patterns` | `[]` | substring / glob / regex process names that block shutdown |

The state directory (config, log, `STOP` file) can be moved with `CLAUDE_AUTOSHUTDOWN_HOME`.

## Tests

On Ubuntu: `sudo apt install python3-pytest` first. On Windows: `pip install pytest`, and `python`
instead of `python3`.

```bash
python3 -m pytest -q      # unit tests
python3 ultimate_test.py  # 13-stage end-to-end run
```

`ultimate_test.py` builds a **synthetic** `~/.claude` in a temp directory, spawns real processes
named `claude.exe`, and drives the program through 13 stages — open turn, context compaction, two
sessions, everything finished, dead PID, a record larger than the read window, an unknown record
type, scanner failure, a session missing from the registry, the last session disappearing, and a
full GUI end-to-end run in live mode with the action set to `nothing`. It never touches the real
machine.

## How this was built

After the first working version, the code was put through a five-round adversarial audit: 146
agents raised 131 findings, of which **89 were confirmed** by a skeptic pass that had to reproduce
each one against real data (8 critical, 24 high, 37 medium, 20 low). Every critical and high
finding is fixed. The full anonymised finding list is in
[`docs/audit-findings.json`](docs/audit-findings.json) — including the ones that would have shut
the machine down mid-run.

## Limitations

- A session waiting for **your** answer to a permission prompt has an open turn, so it blocks
  shutdown. Intentional — but a pending approval keeps the machine on.
- A turn interrupted with `Esc` mid-tool-call stays OPEN in the transcript. The monitor shows how
  long it has been blocking, but does not guess that it was abandoned.
- The program knows nothing about work **outside** Claude Code: a running `git push`, a render, an
  upload. Use `guard_patterns` for those.
- `sleep` on a machine with hibernation enabled usually hibernates — that's Windows behaviour.
- Linux: hibernation is off on most distributions (logind answers `CanHibernate = no`); the
  Settings tab shows what logind allows and arming refuses an action it would reject.
- Linux: on a desktop other than GNOME, user idle time needs `xprintidle` (X11). Without it the
  idle time is unknown, which blocks the action (and arming) while "Require user to be idle" is
  on — untick it deliberately if you accept that the action may run while you work.
- No installer on Windows; a shortcut script on Linux.

## Keywords

Claude Code auto shutdown · shut down Windows PC when AI agents finish · unattended overnight
agent runs · Claude Code session monitor · AI coding agent idle detection · Windows power
automation · Tkinter desktop utility · agent transcript turn state · subagent activity monitor

## License

[MIT](LICENSE)

---

🇵🇱 Polska wersja dokumentacji: [README.pl.md](README.pl.md)
