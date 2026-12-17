# labt (lab_translator)

The facility layer shared by the lab translators: **ls6t** (HORIBA XploRA Plus Raman, LabSpec), **phnt** (Thermo
Phenom XL) and **dsxt** (Olympus/Evident DSX1000). With it, a facility user starts a session at the instrument's PC
with their own Windows account, types one line from the session window (or scans its QR code) into the chat app on
their own computer, and drives the instrument through that chat, within limits the instrument's admin sets on an admin
page. The admin's own SSH route to the translator is unchanged.

labt is a Python package (`lab_translator`), a Node client and the client's installers. It never imports a
translator: each translator describes itself (names, port, folders, limits, kinds, lock, MCP server, what its
session window shows) and pins one labt version; the translator's installer bundles labt like any dependency.

**Status** (2026.12.09.26): every module of the plan is built and tested on Linux, macOS and Windows. **dsxt runs on
labt** and releases its own labt-client (dsxt 2026.12.09.23, pinning labt .26; its facility tests at the DSX L1-L4,
L7, L8 passed). ls6t and phnt are moving, each following the white paper [ADOPTING_LABT.md](docs/archive/ADOPTING_LABT.md). **A new instrument: follow [NEW_TRANSLATOR.md](NEW_TRANSLATOR.md)**, from an empty repository to a release; it starts from the translator template ([template/README.md](template/README.md)). The design, the decisions and the record: [planning.md](planning.md).

| Module | What |
|---|---|
| `web` | the response headers (no cache, nosniff, no framing, no referrer, CSP; HSTS on HTTPS), bounded JSON bodies (400, 413 with the connection closed), the local Host and key checks, the POST checks (the page's header, the same Origin), exclusive bind; `Handler`, the base of every labt server |
| `tls` | the PC's names and addresses, the name in the session's line, the self-signed EC P-256 certificate (820 days; made again for a missing name or 30 days before its end; a person's own `cert.pem` used as it is), fingerprints (full and the line's 16 digits), the firewall command and check, `adopt_self_made` for a translator that kept its own certificate as cert.pem |
| `instrument` | `Instrument` and `Limit`: a translator's names, port, folders, profile, limits (policy key, label, unit, where the instrument's own maximum is in the profile, factor, whole numbers, other limits it also caps), kinds, its own kind rule, live files, extra usage columns |
| `facility` | `Facility(INSTRUMENT)`: the facility folder and `live\`, the three modes, the policy (checked against the instrument's own maxima, cached with failed reads never cached, saved by an elevated Administrator only, logged, protected), effective limits and the profile they make, the kinds allowed, refusals in the policy's words, `status` for the LLM, the usage log, CSV and known accounts, `admin init`, the ACL plan; `address()`: the admin's address for the sessions' line, if set |
| `netpanel` | the HTTPS server on the session port: TLS 1.2+, the handshake in each connection's thread, exclusive bind, the Host checked against the PC's names; POST /mcp to the session; the optional browser panel (a one-time link sets a 12 h cookie; STOP and Yes/No); `web.json`; `panel_access` |
| `sessions` | `Session(facility)`: refusals (not allowed, another account's session or request), the line (address, code, fingerprint), `pair` (token: hash kept, one chat at a time, a bad one 401), /mcp (initialize, tools/list, tools/call; only `pair` and study_format before pairing), the translator's tools through `MCPTools` (its own MCP server, 1.x or 2.x, limited to the user tools) or `FunctionTools`; the end (window, admin's `session_end.json` for this session's id, longest session held by the account's request then 30 min of grace, a log-off cleared at the next look), `check_request`, the usage line summing the translator's columns; `run_console`; the reach check (can this account reach the instrument) done again every 10 s while it fails, and at once on `recheck_reach()` (2026.12.12.2) |
| `sessionui` | the session window (ls6t's layout from its field tests, as phnt has it): whose session and until when; the line with Copy, New code, the code's time left and a QR code; paired or not; where labt-client comes from; the instrument now (the translator's rows and warnings) and the request with Yes (after 3 s) and No on the left; STOP, large, red, at once, grey when idle; End session (asks); Always on top (ticked by default, kept); lock the screen, do not log off. `texts()` is what it shows, tested without a display; **single mode** (2026.12.10.23, dsxt's and ftirt's session windows): `single_main(host, panel, ...)`, the window of the bridge the session hosts: the bridge, the translator's rows, the request with Yes / No and STOP, the last steps, End session (a running request puts the set-up back first), Always on top, one window at a time; both windows open minimized on request (`minimized=`: a session at log-in); the panel's `view()` never waits (files only: ftirt 2026.12.11.48); `close_after` for the facility window too (tests); **the panel's own actions** (2026.12.17.1, phnt's sample exchange): `actions()` → buttons under the request in both windows, only while no request runs, a click calling `act(id)` in its own thread (never in the browser panel) |
| `viewer` | the view window beside the session window (2026.12.17.2, duettat's request; ls6t's status window): `main(tool, collect, folder)`, the translator's `collect()` each second, in a thread, drawn on a canvas (axes from the data, 5 ticks on x and 3 on y, each series its colour and name, the unit, the x label; "n of N points (measuring)" while live; a failing collect() on the line, the last drawing kept); one window per account and folder; `check()` (Tk and the contract); `problems()` (the contract, for tests); `layout()` (what the canvas shows, tested without a display); `tcl_env()` for the installer's Python |
| `adminpanel` | the admin page (phnt's, with ls6t's "For users"): Limits next to the instrument's own, Defaults, Users (every admin and every account listed or that ran a request; its own caps), Admins, Session (End, also its request), Usage (filters, the translator's columns, CSV), For users (the session's address, the certificate's fingerprint, the firewall rule), Changes; an elevated Administrator changes, an admin otherwise reads; on 127.0.0.1 with a key, or `--ssh` from the admin's computer through `admin-feed`; "For users" sets the address users' computers reach this PC at (the policy's `address`: the sessions' line and the certificate's names; 2026.12.12.3) |
| `client` | labt-client in Python (standard library only, 3.8+, runs copied alone): one entry per instrument (`--name dsxt`), pair with the line (the certificate checked before the code is sent), the PC's tools forwarded (listed before pairing from the last list seen; a Node client built for one instrument also carries that instrument's list), token and pins in `~/.labt-client/<name>` (pins of ls6t's and phnt's own clients kept), plain messages, a newer session's protocol said, `labt-client check ADDRESS` |
| `client_kit/index.js` | the same client in Node, no packages (phnt's, generalised): also installs itself into the chat apps (`install`, `uninstall`, `status`: Codex, Gemini CLI, Cursor, Claude Code, LM Studio, Bionic; backups, only its own entry touched); `client_kit/` also holds the Windows setup's and the one-line installer's templates |
| `build_client` | labt-client built for any instrument (labt's release) or for one instrument (each translator's release, from its own repository: `python -m lab_translator.build_client --tool dsxt --tools client_tools/dsxt.json ...`); the script, the Claude desktop extension, the one-line installer, the program per system (Node's single executable applications), the Windows setup; `init`, `tools`, `stale_tools`, `ci` |
| `lock` | the instrument lock: an operating-system lock (freed when its process ends) and the record of who holds it; take at once or wait (a queue); a record left by a dead process is never a holder |
| `requests` | a request's folder: request, studies, state, results, STOP (`cancel.json`), the runner's heartbeat; made, found, listed |
| `goahead` | a person's go-ahead in the request's folder: the numbered question, its answer from the window, the panel, the command line or the chat (when allowed; on a facility PC its own account's only), STOP and the time limit |
| `bridge` | **the desktop-session bridge** (2026.12.10.21, from dsxt's): a process in the instrument software's desktop session (UI Automation, DDE, an API that attaches to the running program cannot be reached from SSH or session 0), talked to through files in its folder (`cmd_<seq>` / `res_<seq>`, the heartbeat with the instrument's state, `bridge.log`): `Bridge(tool, verbs, folder, info=...)` with the translator's `Verb`s, `main_serve`, `end_when_free` (a running request puts the set-up back first); `Client(tool, folder).call(verb, args)` from anywhere, its errors saying how to start it; `Host` (2026.12.10.23): the bridge served in a thread of the session window's process, one at a time, ended with the session after a running request is free; 2026.12.12.4: `watch`/`every_s` (the instrument read while idle, on its own thread, never with a verb; `ctx.publish` from a verb), `dialogs` (verbs that change refused while the software shows one), `Host(on_end=)` (what the bridge held released once it stopped), durations and deadlines on `time.monotonic()` |
| `compact` | long lists in an MCP answer cut to at most 30 evenly spaced items (the first and the last among them), with `compacted` (each list's path, shown and of) and where the full data is: a spectrum or a curve costs a chat's context (2026.12.12.5, instront's `readings_compacted`); `keep=` names tables left whole (a key, or a dotted path), `cut="series"` cuts only lists of numbers, of rows or of records of numbers (2026.12.12.6) |
| `statecompare` | what still differs on the instrument after a request (`changes(before, after, ignore)`, `said`): the runner's check of what a STOP or the software's own stop left changed (2026.12.12.4, ftirt's notes) |
| `store` | files other processes read, written whole (a temporary file, then `os.replace`): `write_json`, and since 2026.12.12.4 `write_text` and `write_bytes` (a reference shared through `live\`); `read_json` that waits out a reader's lock |
| `procs` | processes by pid and start time (`record_alive`); `spawn_detached`, the runner in its own process |
| `winsetup` | the Windows setup's shared steps: its log, the imports checked, Tk, precompiling, PATH (this account's or every account's), the exit code; the Claude app's entry on another computer (`connect_entry`, `connect_text`: `<tool>-mcp` over SSH, the path quoted for the SSH server's shell, the PC's full name, `ServerAliveInterval`); a bridge started in the desktop session now, from SSH too (`start_in_desktop`: an Interactive scheduled task), or at each log-in (`register_at_logon`) |
| `template/` (the repository, not the package) | **a new translator for a new instrument** (labt 2026.12.10.8; the steps: [NEW_TRANSLATOR.md](NEW_TRANSLATOR.md)): a Copier template (`copier.yml` at the root) that generates the project's shape wired to labt and running end to end on a simulated instrument, with `GUIDE.md` for the instrument's part; `copier copy --vcs-ref <labt tag> https://github.com/feranick/lab_translator.git <folder>` ([template/README.md](template/README.md)) |
| `codes` | one-time codes: 8 characters without look-alikes, 5 minutes, one use, 5 wrong tries; only the hash kept; in the process or in a file shared between processes |

## labt-client for facility users

The user's guide: [USER_GUIDE.md](USER_GUIDE.md). In short, once per computer:

| Chat app | Any instrument, one at a time (most people): labt's [releases](https://github.com/feranick/lab_translator/releases/latest) | One entry per instrument (several at once): each instrument's own releases |
|---|---|---|
| Claude desktop | `labt-client.mcpb` | `labt-client-<tool>.mcpb` |
| Others on Windows (ChatGPT desktop / Codex, Gemini CLI, Cursor, Claude Code, LM Studio, Bionic) | `labt-client-setup.exe` | `labt-client-<tool>-setup.exe`; no administrator rights |
| Others on macOS or Linux | `curl -fsSL https://github.com/feranick/lab_translator/releases/latest/download/install-labt-client.sh \| sh` | `install-labt-client-<tool>.sh` from the instrument's releases, the same way |
| Anything with Python 3.8+ | `labt_client.py` as the chat app's MCP command | `labt_client.py --name <tool>` |

Then start the session at the instrument's PC and type the line its window shows (or scan its QR code) in the chat.
The entry for any instrument keeps a pairing with each instrument paired, so one chat uses several (2026.12.10.2),
and needs no restart: chat apps read a server's tools when they start, so until the app's next restart the chat
reaches an instrument's tools through `instrument_tools` and `call` (`instrument`: which one). An entry for one
instrument carries its tools by name from the start and refuses another instrument's session.

**Each translator releases its own instrument's client** (labt .26), built from its own repository by labt's builder
and labt's reusable workflow (`.github/workflows/client.yml`): its tool list (`client_tools/<tool>.json`) and its
setup script stay in the translator; labt keeps nothing of any instrument. A new translator built on labt has its
client with its first tag. [ADOPTING_LABT.md](docs/archive/ADOPTING_LABT.md), section 10. dsxt, phnt and ls6t do.

## Releases

Each tag runs `.github/workflows/release.yml`: the tests on Linux, macOS and Windows; labt's wheel (which the
translators pin) and `labt_client.py`; then labt-client for any instrument through `.github/workflows/client.yml`,
the same reusable workflow each translator calls for its own (the script, the extension, the one-line installer, the
programs for Windows, Apple Silicon, Intel Macs and Linux, the Windows setup; the one-line installer tested from the
built files, the setup installed and removed silently), all attached to the release.

Development: `pip install -e ".[test]"`, `pytest`. Python 3.10 or later; Node 22 for the Node client's tests.
