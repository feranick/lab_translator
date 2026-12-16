# Starting a new translator

A translator lets a chat (Claude, or any app that runs MCP servers) run studies on one instrument: the chat writes
`{name: study}`, the translator checks it against limits a person set, runs it one request at a time with a person's
go-ahead before anything moves, and reports what it read back from the instrument. ls6t (a Raman), phnt (an SEM) and
dsxt (an optical microscope) are translators; [labt](https://github.com/feranick/lab_translator) is what they share, and its template starts a new
one.

This guide takes you from an empty repository to a released translator. Follow it in order. It is written for anyone
starting a translator, not only its author.

| Document | What it is for |
|---|---|
| this guide, `NEW_TRANSLATOR.md` | the process, from an empty repository to a release: copied into the translator's repository first (step 1) |
| `GUIDE.md` (generated with the project, step 4) | building the instrument's part: finding its control surface, safety, the study format, the pitfalls the other translators met |
| `planning.md` (generated) | the translator's own record: what you found at the instrument, what you decided, with dates and request ids |
| labt's [USER_GUIDE.md](https://github.com/feranick/lab_translator/blob/main/USER_GUIDE.md) | for the people who will use the instrument from their chat (labt-client, sessions, pairing) |

---

## 0. What you need

- **A GitHub repository for the translator.** Empty, or with a `.gitignore` and the instrument's documents in it:
  both are fine.
- **On your computer:** git; **Python 3.14 or later** (a generated project refuses older ones); Copier
  (`python -m pip install copier`); network access to GitHub. Node.js is not needed.
- **What is known about the instrument's control:** its SDK or API documents, the scripting its software offers,
  example programs, notes on its user interface. Keep them in the translator's repository (step 8).
- **Later, at the instrument:** the instrument PC (usually Windows), an account there with Administrator rights for
  the installation, and time at the instrument with a person who knows it.

## 1. Copy this guide into the translator's repository

The first thing in the new repository is this guide, at the labt version you will build on, so everyone working on
the translator (people and chats) follows the same steps.

1. Find labt's newest tag (`YYYY.MM.DD.N`): the [releases page](https://github.com/feranick/lab_translator/releases),
   or
   ```
   git ls-remote --tags --sort=-v:refname https://github.com/feranick/lab_translator.git | head -1 | sed 's|.*refs/tags/||'
   ```
   Use that same tag in every step below (written `<labt tag>`).
2. Clone the repository and copy the guide into it (on Windows, `curl.exe` does the same):
   ```
   git clone git@github.com:<owner>/<repo>.git ~/Software/<repo>
   cd ~/Software/<repo>
   curl -fsSLO https://raw.githubusercontent.com/feranick/lab_translator/<labt tag>/NEW_TRANSLATOR.md
   git add NEW_TRANSLATOR.md && git commit -m "The setup guide (labt <labt tag>)" && git push
   ```

From here on, work from the copy in the translator's repository.

## 2. Decide the names

Copier asks these questions in step 3. Decide them first: the tool name and the port are hard to change later.

| Question | What it is | Rule | The existing translators |
|---|---|---|---|
| `tool` | the translator's short name: its commands (`<tool>`, `<tool>-mcp`), its chat entry, its labt-client (`labt-client-<tool>`) | 2-16 lowercase letters and digits, a letter first; **not used by any other translator** | `ls6t`, `phnt`, `dsxt` |
| `title` | what people call the instrument, with "the" | short | "the Raman", "the Phenom", "the DSX" |
| `instrument_name` | the instrument's own name, as on its label or in its software | | `DSX10-UZH` |
| `software` | the instrument's own software, as people call it: the installer and the bridge name it | | `DSX-BSW`, `OMNIC`, `Bluehill` |
| `package` | the Python package | default `<tool>_translator`; it need not match the repository's name | `dsx_translator` in `olympusDSX10_translator` |
| `prefix` | the environment variables' prefix (`<PREFIX>_MODE`, `<PREFIX>_HOME`...) | default the tool name in capitals | `LS6T`, `PHNT`, `DSXT` |
| `port` | the HTTPS port of the facility session on the instrument PC | **one no other translator uses**, even on another PC | taken: 8643 (ls6t), 8773 (phnt), 8873 (dsxt), 8913 (ftirt), 8923 (instront), 8933 (innot), 8943 (psat), 8953 (duettat) |
| `repo` | the repository's address: its releases hold the translator's labt-client | `https://github.com/<owner>/<repo>` | |
| `author` | for `pyproject.toml` | | |
| `labt_version` | the labt the translator pins | default: the tag you generate from; keep it | |
| `version` | the translator's first version | `YYYY.MM.DD.N`, today's date | |

## 3. Generate the project

In a terminal (Copier asks its questions, and about any file that already exists):

```
cd ~/Software/<repo>
copier copy --vcs-ref <labt tag> https://github.com/feranick/lab_translator.git .
```

- Copier writes the project around what is already there and leaves other files alone (`NEW_TRANSLATOR.md`, the
  instrument's documents).
- If the repository already has a `.gitignore`, Copier asks whether to overwrite it: either answer is fine (the
  template's covers the usual entries; merge any of yours you need by hand).
- Run it in a terminal: without one, Copier stops at the first question about an existing file
  ("Interactive session required").
- Your answers are kept in `.copier-answers.yml`: `copier update` uses them later (step 13). Commit it.

## 4. Check that it runs, on the simulated instrument

The generated project runs end to end with no instrument: a simulator stands in for it, with two placeholder study
kinds, `wait` and `move` (a `move` needs a person's go-ahead, as anything that moves on a real instrument will).

```
python installer/labt.py install          # the labt the project pins (labt is not on PyPI)
python -m pip install -e ".[mcp,test]"
python -m pytest -q tests                 # 49 passed (the NSIS test is skipped without makensis)
```

Then by hand (on Windows: `set <PREFIX>_MODE=sim`):

```
export <PREFIX>_MODE=sim
<tool> validate examples/studies.json
<tool> run examples/studies.json          # gives the request's id
<tool> study-status <id> --wait 20        # awaiting_confirmation: the go-ahead for the move
<tool> confirm <id> yes                   # the person's answer, at the PC
<tool> study-status <id> --wait 20        # finished: each study's result
```

And from a chat: add the MCP server to the chat app with the simulator on. For the Claude desktop app, in its MCP
settings:

```json
{"mcpServers": {"<tool>-sim": {"command": "<full path of <tool>-mcp>", "env": {"<PREFIX>_MODE": "sim"}}}}
```

Ask the chat to run `examples/studies.json`: it reads the study format, validates, runs, shows the go-ahead's question
and stops at STOP, as it will on the instrument.

## 5. First push

```
git add -A && git commit -m "<version>: generated from labt's translator template (labt <labt tag>)" && git push
```

- The `tests` workflow runs the tests on Linux and Windows at every push.
- **Do not tag yet** for users: a tag runs the `release` workflow, which builds the installer and the translator's
  labt-client and publishes a release. The first tag is step 6's, to build the installer.
- If a workflow cannot run, check the repository's Settings → Actions: Actions enabled; for the release later,
  workflows allowed to write (it creates the release).

## 6. The infrastructure, before the instrument

The generated project already has everything that gets the translator onto the instrument PC and lets people reach
it: the Windows installer (`installer/`, and the `installer` job of `.github/workflows/release.yml`), the session
window with the bridge (step 7), the Claude app's entry over SSH (`<tool> connect`), the facility pieces (`<tool>
admin init`, the admin page, users' sessions) and the release workflow. Set it up now, on the simulator, before any
work on the instrument.

**It is the test loop.** Once the setup, the chat over SSH, the session window and the go-ahead in the chat work, a
fix-and-check cycle is about 15 minutes: one commit command, the release workflow builds the setup, it is installed
over Remote Desktop, the fix is tried from the chat. instront went from generated to phases passed at the instrument
in 12 versions over about 40 hours, each reaching the PC as one setup; ftirt ran whole phases (its F1-F9) from the
chat at night with no one at the instrument. Without it, every test is a person typing at the PC (ftirt's phases 1-4,
before it had the setup: the slowest part of it). Also:

- each version reaches the PC as one setup, which ends what runs and puts the instrument back first;
- the release workflow's Windows runner finds platform bugs before the PC does (ftirt: two);
- **one install path on the PC, from day one**: never `pip install` the project there, not even for a probe (step 8's
  probes ship with the setup: `<tool> probe`). ftirt's early pip install stayed in the Claude app's entry
  (`python.exe -m <package>.mcp_server`); once the setup replaced that Python, the tools vanished without a word.

1. Tag the first push (the version in `<package>/__init__.py`; a later fix is the next `.N`):
   ```
   git tag <version> && git push --tags
   ```
   The `release` workflow builds the setup on Windows, installs it silently, runs the bridge and a request on the
   simulator, installs it again over the running bridge (an update), uninstalls it, and attaches
   `<tool>-setup-<version>.exe` to the release, with the labt-client. Locally, `python installer/build_installer.py`
   does the build (NSIS 3 needed; `--no-nsis` stages only).
2. At the instrument PC, as an Administrator: run the setup (`INSTALL.md`: the setup installs it with the other
   guides). Then Start > `<tool>` > `<tool>` session: the window opens with its bridge (step 7).
3. The chat: `<tool> connect` at the PC prints the Claude app's entry for your own computer (`<tool>-mcp` over SSH)
   and the command that checks it; it replaces any older entry. With `<PREFIX>_MODE=sim` set for the account (or in
   the entry's `env`), run `examples/studies.json` from the chat. **After each install, reconnect the entry** (quit
   the Claude app and open it again): the setup ends `<tool>-mcp`, and the app does not always reconnect.
4. **The go-ahead in the chat, for development:** `operator.chat_answers` in the profile (`<tool> profile`), so the
   person in the chat answers it, instead of a click at the PC over Remote Desktop for every move. It is the
   instrument's setting: decide, before users arrive, whether it stays on (a person must still be able to see the
   instrument when they answer).
5. **The facility, now, not later:** `<tool> admin init` (or the setup's choice), the profile reviewed (`<tool>
   profile show`, then `<tool> profile set reviewed true`: the first chat request is refused until then), `<tool>
   admin`, and a user's session paired from another computer (step 11). The pairing window exists only after `admin
   init`; without it the session window looks unfinished (ftirt E4). If users' computers cannot reach the PC by its
   name, set the address they can reach on the admin page ("For users").

The instrument's own steps at install time (its software where the translator expects it, a helper built against it)
join `instrument_checks` in `<package>/winsetup.py`; `TEMPLATE:` in `installer/` marks the rest (`GUIDE.md` section 8).

## 7. The session window and its bridge

Some instrument software answers only in the desktop session where it runs: UI Automation (dsxt), DDE (ftirt,
OMNIC), an API that attaches to the running program (instront, Bluehill). Not over SSH, not from a service. So the
bridge, the one process that reaches it, runs inside the session window at the PC (`<tool> session`; labt's
`sessionui` and `bridge.Host`): a person there sees the bridge, the instrument, the request with its go-ahead
question (Yes / No) and STOP in one window, and End session ends the bridge, after a running request has put the
set-up back. On a facility PC the same window also pairs users' chats. The generated bridge has two verbs, `ping` and
`status`, so the way to the instrument is tried before its verbs exist:

```
<tool> session                 # the window, with its bridge (Start > <tool> > <tool> session)
<tool> bridge start            # opens it, minimized, from SSH, while that account is logged on at the PC
<tool> bridge status           # the bridge's heartbeat
<tool> bridge ping             # one round trip
```

`ping` answers from the start; `status` and `snapshot` answer once `instrument.py`'s `local()` returns the real
instrument (until then their answer is the error that says so). The bridge's verbs call `local()`, never `connect()`:
in a bridge translator `connect()` is the bridge itself (instront). labt's watcher reads the instrument every few
seconds while the bridge is idle (`bridge.watch`), and a verb publishes what it reads (`ctx.publish`), so the window
shows it live without calling it. While the software shows a modal dialog (OMNIC's "Smart Accessory Change"), the
bridge refuses every verb that changes anything and names the dialog (`Instrument.dialogs()`). Leaving the PC: lock
the screen or disconnect; logging off ends the session, its bridge and the instrument's software.

Write the probes of step 8 as bridge verbs when they need the desktop session (`<package>/bridge.py`). If they work
over SSH too (an SDK like phnt's PyPhenom), the bridge is not needed: `bridge.py` says what to remove; the session
window stays (the request, the go-ahead and STOP at the PC).

## 8. Record what you know about the instrument

- Put the instrument's documents in the repository (for example `docs/vendor/`: an SDK's reference, example programs,
  scripting notes). They stay out of the Python package.
- Write `planning.md` section 1 ("The control surface"): what the instrument's software offers, in the order
  `GUIDE.md` section 3 gives: **an SDK or API first** (phnt: PyPhenom), **then the software's own scripting** (ls6t:
  LabSpec's), **its user interface only as the last resort** (dsxt: UI Automation of DSX-BSW, which cost most).
- **Probe before you build, with the tool itself:** `<tool> probe` prints, as JSON, everything `Instrument.snapshot()`
  reads (through the bridge when one runs; `--direct` from its own process, refused while a bridge holds the
  software: some APIs take one client at a time, as Bluehill's). It ships with the setup, so at the PC a probe is "run
  it, paste the output" (instront); extend `snapshot()` as you learn the software. Record what each returned, with
  the date.
- **Rebuild the simulator from the first probe:** make `Simulated` return exactly what the probe returned (names,
  units, error shapes: instront's simulator said "Kilonewtons", Bluehill "KiloNewtons").
- **Screenshots** of the software's own screens at each probe and each test: they settle more than any log (ftirt:
  the gain list, Collect Sample's greyed Add, the range at 5500).
- **Where the probes must run:** run them over SSH first; if they work only on the PC's desktop (UI Automation, DDE,
  an API that attaches to the running program), they become verbs of the bridge (step 7; `GUIDE.md` section 3).

## 9. Make the project the instrument's

Every place that is the instrument's is marked `TEMPLATE:` (`grep -rn TEMPLATE: .`). `GUIDE.md` explains each; in
short:

| File | What to do |
|---|---|
| `<package>/instrument.py` | the few verbs the translator needs (status, the measurements, the moves, STOP, put the set-up back), each reading back what it did; `snapshot()` (everything readable: diagnostics, the probe, and the runner's before/after comparison), `dialogs()` (the software's open dialogs), `VOLATILE` (what changes by itself); `local()` and `connect()`. Keep `Simulated` in step: the probe's own values. Import it (and numpy, the SDK) only inside the functions that use it: `<tool>-mcp` starts over SSH each time the Claude app does |
| `<package>/studies.py` | the study kinds a person will ask for, replacing `wait` and `move`: their keys and units, an example each, a check per key that says the fix, a time estimate; which kinds need the go-ahead, and its question. **Read-only kinds first** (step 10); keep `diagnostics` (the admin's, read only). `WHOLE_IN_CHAT`: the tables a chat gets whole (other lists over 30 items reach it cut to 30) |
| `<package>/runner.py` | one function per kind in `KIND_RUNNERS` |
| `tests/this_instrument.py` | the kinds and simulator settings the template's tests use (a quick study, a lasting one, one with the go-ahead, refusals, numbers, a limit, a reading, a STOP's side effect; None skips): yours, never overwritten by `copier update`, so the template's tests stay labt's and update without conflict |
| `<package>/profile.py` | the instrument's own limits (a person who knows the instrument sets them: `reviewed: true`) |
| `<package>/facility.py` | each limit an admin may lower per account (`LIMITS`); what stops a session reaching the instrument (`_reach`) |
| `<package>/mcp_server.py` | `INSTRUCTIONS`: what the instrument does, its kinds, what a chat must never do on it; keep the template's reporting rules (the software's units and words, a cause never guessed, nothing about the software it was not told) as they are, and put the instrument's own in `studies.REPORTING_RULES` (bullets, after the template's), so they merge at each `copier update` |
| `<package>/bridge.py` | the instrument's verbs, if its software answers only in its desktop session (step 7) |
| `<package>/session.py`, `<package>/bridge.py` | what a person at the PC sees of the instrument in the session window: `bridge.info()` puts it in the bridge's heartbeat, `Panel.rows` shows it (never a call to the instrument from the window: `GUIDE.md` section 3) |
| `<package>/winsetup.py`, `pyproject.toml` | the instrument's own libraries (as many as it needs), below `pyproject.toml`'s line `# the instrument's own libraries go below this line` (keep that line: it keeps labt's pin apart from them, so a pin move merges at `copier update`), its checks at install time |
| `installer/`, `INSTALL.md` | what the installer does for this instrument (step 6) |
| `.github/workflows/release.yml` | the client's title and keywords; the installer job's request on the simulator, with the instrument's kinds |

- A test for every kind and every limit (a study over a limit is refused), on the simulator, in test files of your
  own (the template's are labt's: they update with it).
- When a tool's name, description or arguments change, regenerate the client's tool list (the tests say so):
  ```
  python -m lab_translator.build_client tools --instrument <package>.facility:INSTRUMENT --out client_tools/<tool>.json
  ```
- Commit as you go: `YYYY.MM.DD.N` in `<package>/__init__.py` and in `CHANGELOG.md`, one row per version.

## 10. At the instrument, in phases

`GUIDE.md` section 7. Run them through what step 6 set up: a new version installed with its setup, the requests from a
chat (over SSH, or at the PC over Remote Desktop), the go-ahead and STOP in the session window; commands typed at the
PC only for what a phase checks by hand. Write each phase's tests down before running them in `TESTING.md` (dsxt's is
the model: what to do, what to look at, what counts as passed), with a **"remote?" column**: whether the test needs a
person at the instrument (ftirt did the remote ones over Remote Desktop in batches; only its laser check, with the
accessory out, needed someone there). Record every finding in `planning.md` and `CHANGELOG.md` with the date and the
request id, and **make each one simulator behaviour and a test that fails without its fix** (ftirt: the open Collect
window reproduced in the simulator): the simulator stays honest and the fix stays fixed.

Ship a **read-only first version**: kinds that only read (instront: channels, results tables), no go-ahead kinds.
Then the installer, the session window, the facility, pairing and the chat are tried on the real instrument with
nothing able to move (instront ran phases 1, 4 and 5 with the frame disabled). The order:

1. Reading only: every value the translator reads, compared with the instrument's own screen: from the chat, the
   admin's `diagnostics` beside a screenshot of the software (ftirt found every bench item in one request).
2. **The chat on reading, right after** (single mode, then a facility session): it finds what no unit test does, all
   in what the chat says (instront: kN converted to N, a cause guessed for an error the vendor's log explained
   otherwise, steps in Bluehill invented and given as instructions, a format minimum the instrument cannot meet).
   Fix the instructions' wording, not only the code.
3. Settings without motion: set, read back, put back.
4. The first motion, with a person at the instrument: the go-ahead, STOP during the move, the set-up put back, and
   what the request left changed (`left_changed`: the software's own stop can change more than the translator set).
5. The facility (step 11): an admin's policy, a user's session paired from another computer, two accounts.

## 11. The facility

- **The facility, once, as Administrator on the PC:** `<tool> admin init` makes the shared folder (policy, usage,
  the session's certificate); `<tool> admin` opens the admin page (limits per account, users, usage, "For users": the
  session's address and the firewall rule for its port).
- **A session:** `<tool> session` on the PC shows the line (and QR code) a user types in their chat, through
  labt-client. labt's [USER_GUIDE.md](https://github.com/feranick/lab_translator/blob/main/USER_GUIDE.md) is what users read.

## 12. Releases

```
git add -A && (git commit -m "<version>: <summary>" || true) && git tag <version> && git push && git push --tags
```

A tag runs the `release` workflow: the tests, the installer of the instrument PC (step 6), and the translator's own
labt-client (`labt-client-<tool>`: the Claude desktop extension, the Windows setup, the one-line installer for macOS
and Linux), tested on Linux, macOS and Windows; all attached to the release. Install each version at the PC with its
setup.

## 13. Keeping up

- **The template's later changes:** commit everything first, then `copier update` in the repository; resolve any
  conflicts where you changed the same lines.
- **A newer labt:** move the pin in `pyproject.toml`, then `python installer/labt.py install` and the tests. The
  release's client job (`client.yml@client-v1`) builds the labt that pin names, so the workflow file stays as it is
  (a translator generated before labt 2026.12.12.4 changes its `client.yml@<tag>` to `@client-v1` once). labt's
  `CHANGELOG.md` says what changed.
- **What you learn** that every translator would need: say so in labt (an issue, or its `planning.md`); the template
  or `GUIDE.md` takes it in, and the next translator starts with it.

## Working with a chat on the translator

A chat (Claude Code, or a chat with the repository attached) builds a translator well when it starts from the same
documents a person would: give it this guide, `GUIDE.md`, `planning.md` and the instrument's documents, and point it at
the translator to imitate for the control surface you have (phnt for an SDK, ls6t for scripting, dsxt for UI
automation; dsxt is also the reference for using labt). One chat per translator: what it learns goes into
`planning.md`, so the next chat starts from there.

## Checklist

- [ ] 1. This guide copied into the repository, at a labt tag
- [ ] 2. Tool name and port chosen (not used by another translator)
- [ ] 3. Project generated; `.copier-answers.yml` committed
- [ ] 4. The tests pass; the examples run from the command line and from a chat, on the simulator
- [ ] 5. First push; the tests workflow green on Linux and Windows
- [ ] 6. First tag: the release workflow's installer job green; the setup installed on the instrument PC; a chat runs the examples over SSH on the simulator, with the go-ahead answered in the chat; `admin init` and the profile reviewed
- [ ] 7. The session window open in the instrument software's session (from SSH too); `<tool> bridge ping` answers
- [ ] 8. The instrument's documents in the repository; `planning.md` section 1; probes run at the instrument
- [ ] 9. Every `TEMPLATE:` place done; a test per kind and per limit; the client's tool list current
- [ ] 10. A read-only version first; phases 1-5 passed at the instrument (reading, the chat on reading, settings, motion, the facility), each recorded, each finding a simulator behaviour with its test
- [ ] 11. `<tool> admin init` on the instrument PC; a session paired from a user's computer
- [ ] 12. A release for users; `labt-client-<tool>` on it

## When something goes wrong

| What you see | What to do |
|---|---|
| `requires a different Python: 3.x not in '>=3.14'` | install Python 3.14 or later and use it for the project |
| Copier: `Interactive session required` | run `copier copy` in a terminal (it asks about files that already exist) |
| `installer/labt.py install` fails | it fetches labt's tag from GitHub: check the network, and that the tag in `pyproject.toml` exists |
| the client tool list test fails | regenerate `client_tools/<tool>.json` (step 9) and commit it |
| the release's installer job fails | its log says which check; the setup's own `install.log` is printed in it. `python installer/build_installer.py --no-nsis` stages the same files locally |
| `<tool> bridge status`: never run, or stopped | open the session window in the account where the instrument's software runs, at the PC or with `<tool> bridge start` over SSH while that account is logged on |
| the Windows tests fail but Linux passes | paths and processes differ on Windows: the other translators' `CHANGELOG.md` and `GUIDE.md` section 9 list what they met |
