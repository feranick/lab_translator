# labt (lab_translator): the facility layer shared by the lab translators

Version of this document: 2026.12.09.1. Author: Nicola Ferralis.

labt is the part of ls6t (Raman, LabSpec), phnt (Phenom XL) and dsxt (DSX1000) that lets facility users drive the
instrument from their own chat app, under limits an admin sets. It is a Python package (`lab_translator`, imported as
`labt`), a Node client, and the client's installers, released from its own repository with YYYY.MM.DD.N tags. Each
translator pins a labt version in its `pyproject.toml`; its installer bundles it like any dependency.

Order: (1) labt, from the merge of ls6t's and phnt's code; (2) dsxt adopts it and is tested at the DSX; (3) a white
paper (the migration guide, section 9 of this document grown) that the phnt and ls6t development chats follow, each
in the same steps. ls6t and phnt are not changed until (3).

## 1. Why

ls6t built the facility user mode on 2026-12-01..03; phnt ported it on 2026-12-03..04. A week later the copies
differ in 100s of lines per module even with the tool names masked (facility 1,015 differing lines, sessions 1,162,
adminpanel 890, netpanel 926, http_util 228, client 131, the Node client 725), and each has fixes the other lacks.
ls6t's own audit (2026-12-03) found its three web servers had drifted from each other the same way. dsxt would be a
third copy. One copy, tested once, fixed once.

## 2. What labt holds, and what stays in each translator

| labt module | What | From |
|---|---|---|
| `labt.http` | the response headers (no cache, nosniff, no framing, no referrer, CSP; HSTS on HTTPS), bounded JSON bodies (400 / 413 and the connection closed), loopback Host and key checks, POST checks (custom header, same Origin), exclusive bind | ls6t's (fuller: BodyError, Handler base) + phnt's `exclusive_bind`, `send_json` |
| `labt.tls` | the PC's names and IPs, the self-signed EC P-256 certificate (820 days; a person's own cert.pem/key.pem used as is), its fingerprint, the firewall command and check | ls6t's netpanel (SANs checked, made again when a name is missing or within 30 days of its end, the port matched as a number) |
| `labt.codes` | one-time codes: 8 characters without look-alikes, 5 minutes, one use, 5 tries, only the SHA-256 stored, shared between processes under a lock | ls6t's `_pairing_locked` + phnt's `norm_code` |
| `labt.facility` | the facility folder and its `live\` folder, modes (single / admin / user, `<PREFIX>_ACCESS=user`), identity from Windows, the policy (check, load with a cache that keeps only good reads, save: elevated, atomic, logged, ACLs set again), effective limits, the refusal texts, the usage log and CSV, `admin init`, ACL plan | merge: phnt's `live\` folder, `migrate_live`, cache of good reads only, `status`, `user_errors`; ls6t's policy cache from its audit, `known_users` |
| `labt.sessions` | `<tool> session`: one session on the PC, refused while another account's session or request holds the instrument; pairing (code -> token: 32 random bytes, hash kept, one chat at a time, revoked at the end); `/mcp` over HTTPS (Streamable HTTP, JSON responses, POST only, 401 for a bad token, a definite answer for a few seconds after the end); the longest session (policy), the grace after a running request (30 min), unsupervised runs; End session (window, admin page through its own `session_end.json`, process end); a session id of its own; usage lines | merge: phnt's `session_end.json` (ls6t lost end requests written into session.json), session ids (two sessions in one ms), `reach_check`, `ended_info`; ls6t's `run_console` and request-level fields |
| `labt.sessionui` | the session window (Tk): who has the instrument and until when, the line with Copy / New code / time left / QR code, paired or not, **the translator's instrument box**, the request with Yes/No (left) and STOP (large, red, no confirmation), a message line, End session (asks), the lock-the-screen note | merge (same layout in both, from ls6t's field tests) |
| `labt.netpanel` | the browser panel for other computers (HTTPS, a one-time link, cookie session) and the server that also carries `/mcp` | phnt's (shorter, on `labt.http`) + ls6t's `web.json` and firewall notes |
| `labt.adminpanel` | the admin page: Limits, Defaults, Users, Admins, Session (End), Usage (filters, CSV), For users, Changes; on the PC (elevated) or `--ssh` from the admin's computer (one SSH connection, nothing new listens) | merge: phnt's admin's own row; ls6t's "For users" section |
| `labt.client` | the Python client (stdio MCP <-> the session's `/mcp`): certificate checked before the code is sent, token kept while the session lasts, fingerprints pinned per host:port, the PC's tools listed before pairing, plain messages, `check ADDRESS` | phnt's (later: `instructions`, loopback, `_unreachable`) |
| `labt.appconfig` | writing and removing the MCP entry in the chat apps of a computer (Claude desktop, Codex, Gemini CLI, Cursor, Claude Code, Copilot, Windsurf, LM Studio, Bionic): backed up, unreadable files left alone | ls6t's `clients.py` (phnt has only `connect.py`) |
| `labt.lifecycle` | the installer's request to end (`dsxt-exit`-style marker), `watch_exit`, `watch_parents` (end with the SSH connection that started the MCP server) | dsxt's (phnt's + the parent watch, 2026.12.09.8) |
| `client/` (Node) | `index.js`: the same client for Claude desktop (.mcpb, under Claude's own Node) and other apps (one script); built as one program with no Node needed | merge of both `mcpb/server/index.js` (they change together with `labt.client`: one test suite runs both) |
| `installer/` | `labt-client-setup.exe` (NSIS), `install-labt-client.sh` (macOS, Linux), `build_mcpb.py`, `build_client_exe.py`, CI that builds and releases them | merge |

Stays in each translator: the instrument (bridge, runner, lock, requests), the study format and validation, the MCP
tools themselves, what the instrument box shows, the installer of the instrument PC (it bundles labt).

## 3. How a translator plugs in: one `Instrument` description

labt never imports a translator. The translator passes one object:

```python
labt.Instrument(
    tool="dsxt", title="Olympus DSX1000 (DSX10-UZH)", prefix="DSXT",       # names, titles, environment variables
    package="dsx_translator", port=8873,                                   # the session's HTTPS port (ls6t 8643, phnt 8773)
    paths=Paths(home=..., out=..., facility=..., live=...),                # config.*
    limits=[Limit("z_range_um_max", "largest 3D range", "um", profile_key="limits.z_travel_um"),
            Limit("series_count_max", "most images in a series", ""), ...,
            Limit("request_hours_max", "longest request", "h", profile_key="limits.max_minutes", factor=60)],
    kinds=("image", "focus", "efi", "series", "calibration", "measure"),
    default_kinds=("image", "focus", "measure"),
    profile=load_profile,                       # -> dict (the instrument's own maxima under "limits")
    apply_limits=apply_limits,                  # (profile copy, effective limits) -> profile the validator uses
    lock=LockView(holder=lock.holder, pid_alive=lock.pid_alive),
    mcp=build_mcp_server,                       # -> the translator's FastMCP server (user mode)
    user_tools=("study_format", "validate_studies", "run_studies", "study_status", "confirm", "cancel", "jobs",
                "instrument", "get_image"),
    instrument_box=status_box,                  # the session window's / panel's box: rows (label, text, colour)
    request_view=request_view, answer=answer, stop=stop,                     # the request with Yes/No and STOP
    usage_extra=lambda request: {},             # extra usage columns (phnt: beam-on time)
)
```

The biggest simplification: ls6t and phnt each hand-wrote a wrapper per tool for the session (`_t_run_studies`,
`_t_get_image`, ... 15-22 of them) next to the same tools in `mcp_server.py`, so every new tool was added twice.
labt serves the translator's own MCP tools (the FastMCP server's registry, filtered by `user_tools`), with the
account's effective limits applied around each call. A new tool needs no labt change and no client change.

## 4. One client for every instrument: labt-client

A facility user installs `labt-client` once (the .mcpb in Claude desktop, or the setup / the curl line that adds
it to their chat apps). Each instrument is an entry of its own, named after it (`dsxt`, `phnt`, `ls6t`), so the
tools of two instruments never mix; `labt-client install --name dsxt` adds one (phnt's `--name`). The line from a
session window says which instrument it is; pinned fingerprints are per host:port as now. Data in `~/.labt-client`
(the old `~/.ls6t-client` and `~/.phnt-client` read once on first use). Decided: yes (section 10).

## 5. The dsxt-specific part (step 2)

- `dsxt session` already runs the bridge in its window (2026.12.09.7). With a facility folder, the same window adds
  the pairing line and serves `/mcp`; the bridge serves the logged-in account, which is what DSX-BSW needs anyway.
- Limits: largest 3D range (um, at most `limits.z_travel_um`), most images in a series, shortest series interval,
  most calibration positions, longest request (h); later the longest XY move and the most panorama tiles.
- Kinds: image, focus, efi, series, calibration, measure (move, panorama when built).
- End session: a running request keeps running (as ls6t and phnt), its results saying so; dsxt's bridge serves it
  until it has put DSX-BSW back, in dsxt's own small window (the request and STOP), then stops (decided 2026-12-09).
- Admin: Nicola's SSH entry stays the admin's route (`dsxt-mcp`, mode admin). It reaches the admin's own bridge; while
  another account has a session its requests are refused with the reason: end that session from the admin page first
  (decided 2026-12-09).
- Done in dsxt 2026.12.09.18 (labt 2026.12.09.11): `dsx_translator/facility.py` (the `Instrument`), the facility
  folder in `config` (the profile there; the lock in live\\), `api.checked` (the policy on validation and requests,
  refusals in its words), the policy kept in each request, the usage line, `facility_session` (labt's window with
  dsxt's `Panel`), `dsxt admin`, `admin init`, `admin-feed`, `lifecycle` through labt, the installer carrying labt
  (installer/labt.py fetches the pinned tag).

## 6. Libraries

`cryptography` (the certificate), `segno` (QR codes, pure Python), `mcp` (the server side), `psutil` (lifecycle);
the client stays standard library only in Python (3.8+) and plain Node (no npm packages) so it runs anywhere.

## 7. Versions and compatibility

- labt pins nothing of a translator; a translator pins one labt version. A labt release says in its CHANGELOG what
  a translator must change, if anything.
- The wire between client and session (`/mcp`, `pair`, the bearer token, the line's format) is versioned
  (`labt_protocol`); a client tells an older or newer session plainly that one of them must be updated.
- Files a translator already wrote (policy.json, usage/*.jsonl, session.json) are read as they are; nothing is
  migrated in place without a note in the log.

## 8. Tests and CI

The merged tests of both (policy, effective limits, refusal texts, pairing, tokens, the end of a session,
certificate, codes, HTTP limits, the admin page's actions, the Python and Node clients on the same cases, the
installer builds), run against a small fake instrument in labt's own tests (so labt is tested without any
translator), on Linux, macOS and Windows runners. Each tag builds and releases labt-client-setup.exe, the .mcpb, the
single programs and the curl script.

## 9. The migration, for each translator (the white paper's core, written after step 2)

The white paper is [ADOPTING_LABT.md](docs/archive/ADOPTING_LABT.md) (2026-12-09): the steps below grown into 13, with dsxt's code
as the reference, ls6t's and phnt's specifics and the pitfalls dsxt found.

1. Pin labt; write the `Instrument` description (section 3) from the translator's `config`, `profile`, lock and MCP
   server.
2. Replace the translator's own facility, sessions, sessionui, netpanel, adminpanel, http_util, client(s) and
   lifecycle with thin calls into labt; keep the CLI commands' names (`<tool> session`, `<tool> admin`, ...).
3. Delete the per-tool session wrappers: labt serves the MCP server's own tools.
4. The client: point the installer and docs at labt-client; keep the old client installable for one release.
5. Tests: the translator keeps its instrument tests; labt's facility tests move out.
6. At the instrument: the facility tests of TESTING (pairing, limits, End session, admin page, usage CSV).

### Found while merging (for the white paper: what each translator gains by moving)

| Found | In | labt |
|---|---|---|
| A refusal's account name (`DOMAIN\\user`) used as a regular-expression replacement: `\\a`, `\\n`... in a name became control characters | phnt `facility.user_errors` | 2026.12.09.2: replaced by a function |
| A self-made certificate kept as `cert.pem`, the name of a person's own: never renewed, never checked for the PC's names | phnt `netpanel.ensure_cert` | 2026.12.09.1: `<tool>-cert.pem`; `tls.adopt_self_made` keeps its fingerprint |
| Session files in the facility folder's root, writable by users | ls6t | 2026.12.09.2: in `live\\` (phnt's), moved by `migrate_live` |

### Corrections from the translators' chats (the white paper's section 5 and 6 were written from their code as read on 2026-12-09)

| From | Correction | In the white paper |
|---|---|---|
| ls6t | `admin init` dropped an account's live files; `live_names` as patterns; a session tool's time limit; the pin and labt's installation | v3 (labt .17, code) |
| phnt | `spot_max` also lowers `spot_max_sensitive`; the title stays "the Phenom" (its refusals' words); `point_times.json` is live | v4 (labt .18, no code) |
| phnt | the session's panel codes only in its own process (the MCP server over SSH could not make a link the session accepts): in `live\panel_codes.json`, `sessions.panel_link(fac)`; the panel's `view(query)` (`?have=<key>`, no PNG sent again each second) | v5 (labt .19, code) |
| ls6t | `is_live` said False for labt's own live names (the lock, the panel, the session's record) though `migrate_live` moves them; `Limit.lowers` reaches only `profile["limits"]` (documented) | v6 (labt .20, code) |
| phnt, ls6t | `panel_link` without a facility folder raised a TypeError; `request_usage` with `created` as a number and `studies` as a list (`kinds=`) | labt .21, code |
| phnt | `client_tools/phnt.json` from its MCP server; descriptions differing between Python 3.12 and 3.13 (cleaned in `MCPTools.list`) | labt .22, code |
| ls6t | `client_tools/ls6t.json` from its session's own list (its `MCPTools` wrapper: session waits, facility notes); the white paper's step 4.5 makes the file from `INSTRUMENT.tools.list()` | labt .24, data and paper |
| ls6t | The browser panel's `/answer` and `/stop` ignored the page's body and always said ok: a click could not say which question it was for, and a refused click looked done. Both now pass the body to the panel and return its dict; the session window passes the request it showed. White paper step 5.3 and 6.1 | labt .24, code |
| Nicola | labt built every instrument's client (tool lists, extensions, a setup with tick boxes): it did not scale. Each translator now releases its own with `lab_translator.build_client` and the reusable workflow `client.yml`; labt releases the entry for any instrument | labt .26, code, workflows and paper |
| Nicola | The entry for any instrument needed a restart of the chat app after pairing with another instrument (Claude desktop reads tools at start): it limits using several instruments. labt-client's own `instrument_tools` and `call` reach the paired instrument's tools at once | labt .27, code |
| phnt | phnt's release has its own `labt-client-phnt` (white paper 10.1, item 8): labt stops building it and deletes its copy of phnt's list | labt 2026.12.10.1 |
| Nicola | One chat with the DSX, then the SEM, then the DSX again: the entry for any instrument had kept only the last pairing. It keeps one per instrument now; `call` and `instrument_tools` take `instrument` | labt 2026.12.10.2, code |
| ls6t | A record of a process judged by its pid alone: a session ended by a log-off refused the next one (labt 2026.12.10.3, ls6t's chat). The white paper says how a translator's own records are judged (`procs.record_alive`); dsxt's lock fixed | labt 2026.12.10.4, paper; dsxt 2026.12.10.2 |
| ls6t | ls6t's release has its own `labt-client-ls6t`: labt stops building it and deletes its copy of ls6t's list; labt builds only the entry for any instrument | labt 2026.12.10.5 |

## 10. Decisions (Nicola, 2026-12-09)

1. **One labt-client for every instrument**: yes. Each instrument has a PC of its own (no PC is shared between
   instruments), so a facility user's computer pairs with several PCs, one entry per instrument.
2. **Ports**: each translator keeps its own (ls6t 8643, phnt 8773: their firewall rules and the fingerprints clients
   pinned per host:port stay valid); dsxt 8873. With one instrument per PC any port works; these are defaults.
3. **Releases**: GitHub only, for now. A translator pins labt by its release (a wheel attached to the tag, or
   `lab-translator @ git+https://github.com/feranick/lab_translator@<tag>`); its installer bundles it.
4. **ls6t and phnt stay as they are until labt is done and dsxt runs on it**; then a white paper (section 9 grown)
   is followed in the same steps by each one's development chat.

## 11. Next: a translator template (Nicola, 2026-12-10; after labt .26 is tested)

**Goal.** A new instrument that needs a translator starts from a ready project, and its development is only about
that instrument. The template lives in labt's repository only (`template/`), never in the installed package.

**Its purpose: no translator reinvents what is common.** The rule for each piece: common to every translator and
code (it runs the same whatever the instrument) → labt if it can be a library, the template if it is the project's
own shape (files, wiring, workflows, tests); differs per instrument → guidance, never copied code.

**Decided: a minimal template, and guidance.** The template holds only what every translator has and what plugs it
into labt; how to drive an instrument is written as guidance, not as code to copy, since each instrument differs
(LabSpec's scripting, PyPhenom, DSX-BSW's UI) and copied machinery drifts (the reason labt exists).

**The template (minimal, runs and passes its tests as generated):**

| Part | What it holds |
|---|---|
| Package | `pyproject.toml` pinning labt, `<pkg>/__init__.py` (version YYYY.MM.DD.N) |
| `facility.py` | the `Instrument` (tool, title, port, repo, an example `Limit`, kinds, live files) and `FAC` |
| `mcp_server.py` | a FastMCP server with `study_format`, `validate_studies`, `run_studies`, `study_status`, `cancel` on a placeholder kind that only waits, the session's wait cap, `USER_TOOLS` |
| `cli.py` | `mcp`, `status`, `admin`, `admin init`, `session` (labt's window, an empty panel) |
| `client_tools/<tool>.json` | made by `build_client tools`, with its test |
| `.github/workflows/` | the tests, and the release's `client` job (labt's reusable workflow) |
| `tests/` | the facility on a temporary folder, a session over HTTPS serving the tools, the client tool list |
| `README.md`, `CHANGELOG.md`, `planning.md` | headings with what each is for |

Every place for the instrument is marked `TEMPLATE:`. No bridge, runner, lock or installer of the instrument PC: the
guidance says how ls6t, phnt and dsxt each did theirs, and where to look.

**The guidance** (`template/GUIDE.md`, or a white paper section), from what the three translators learned:
1. **Find the control surface**, in this order: a vendor SDK or API (phnt: PyPhenom), the instrument software's own
   scripting (ls6t: LabSpec's), UI automation as the last resort (dsxt: DSX-BSW through UI Automation); what each
   costs and how to probe it first (dsxt's discovery, a probe script, the software's own files and logs).
2. **Read back, never assume**: every setting checked after it is set; the instrument's own files can hold stale
   values (dsxt: the objective recorded twice).
3. **Safety first**: limits in the profile, the policy lowering them per account, a person's go-ahead for anything
   that moves or exposes (Z moves, the laser, the beam), STOP that works at once, nothing a chat can answer for the
   person.
4. **One request at a time**: a lock, a runner in its own process, a request that outlives a session, usage lines.
5. **The study format**: kinds, validation with errors that say the fix, time estimates; a simulator early, so the
   tests and the chat's first tries need no instrument.
6. **Phases at the instrument** (dsxt's TESTING: discovery, read-only, the first moves with a person present, then
   the facility tests L1-L8).
7. **The installer of the instrument PC** (dsxt's and phnt's: an embeddable Python, labt from its tag, the
   firewall rule on the port, `admin init` after an update).
8. Pitfalls already met, each with its translator (white paper section 7 and the translators' corrections).

**What the three have in common (compared 2026-12-10, ls6t, phnt and dsxt at their labt versions of that day).**
Read from the three repositories, function by function:

| Part | ls6t | phnt | dsxt | Verdict |
|---|---|---|---|---|
| Starting the runner (detached, outside the app's job on Windows, its log) | `api._spawn` | `api._spawn` | `runner.spawn` | **the same 22 lines three times** (comments included): labt (`procs.spawn_detached`) |
| PATH on Windows, the setup's log and checks (`_norm`, `_env_key`, `path_add`, `path_remove`, `Log`, `check`) | `winsetup` | `winsetup` | `winsetup` | **identical functions**: labt (`winsetup` helpers); the instrument's own steps stay (LabSpec, PyPhenom, DSX-BSW) |
| JSON files (atomic write, retry on Windows, tolerant read, jsonl tail) | `store` (122) | `store` (156) | `store` (79) | the same job, labt's `store` does it already: use labt's; ls6t's analysis cache stays its own |
| Paths and modes (`<PREFIX>_HOME`, `_FACILITY`, `_MODE`, out dir, profile, settings) | `config` (177) | `config` (111) | `config` (94) | the same scheme, plus each its own paths (bridge, PyPhenom): a labt base, the rest the translator's |
| Ending for an update (`lifecycle`) | wraps labt | wraps labt | wraps labt | done (labt .16) |
| **The instrument lock** | an exclusive file; the holder judged by its runner's heartbeat; a busy instrument **queues** | an OS lock (`filelock`, freed by the system when the process dies) + `lock.json` for who; busy **refuses** | a JSON record judged by pid and start time (2026.12.10.2); busy refuses | three designs for one job: **one in labt**, phnt's (the OS lock is the robust part) with the start time and an optional wait (ls6t's queue). phnt's `lock_holder` still trusts `lock.json`'s pid after taking the OS lock: the reused-pid gap of 10 Dec (tell phnt) |
| **The request folder** | `request.json`, `studies.json`, `state.json`, `progress.json`, `runner.json` (heartbeat), `cancel` | `request.json`, `state.json`, `results.json`, `partial_results.json`, `status.json` | `request.json`, `studies.json`, `state.json`, `result.json`, `cancel.json` | the same records under different names: **labt** (`requests`: create, state, result, cancel, list for `jobs`, the heartbeat); what a result holds stays the translator's |
| **STOP and cancel** | a `cancel` file; watched in the runner | `write_stop` (a `stop` file, any request), a watchdog every 0.5 s | `cancel.json`; `steps.check_stop` | the marker and its check: labt (with the request folder); how the instrument is stopped at once stays the translator's |
| **The go-ahead** | `waiting.json`, a numbered question, the panel or chat (`confirm` with `question_id`) | `answer.json`, a numbered question (2026.12.10.1), panel or chat | `question.json` / `answer.json`, `question_id`, window, CLI or chat; a chat only its own account's (2026.12.10.1) | the same protocol three times, each fixing the same races (a click on a changed question, a file not yet readable on Windows): **labt** (`goahead`: ask, pending, answer, the rules for the chat); the question's words and when to ask stay the translator's |
| Usage lines | its own rows, labt reads them | labt's `request_usage` | labt's `request_usage` | done (labt .21) |

**Conclusion.** Before the template, a labt release (or two) takes the parts marked labt: `procs.spawn_detached`,
the `winsetup` helpers, then `lock`, `requests` (folder, state, result, cancel, list, heartbeat) and `goahead`, each
with its tests and a white paper step, adopted by each translator at its own pace (dsxt first, as the reference).
The template then holds only the project's shape and calls them; it gets much smaller, and the three translators
lose their copies. What stays per instrument, for the guide: the control surface (LabSpec's scripting, PyPhenom,
DSX-BSW's UI), the study kinds with their checks and analysis, the go-ahead's question and when, stopping the
instrument at once, the profile and the simulator.

**Done (labt 2026.12.10.6).** `procs.spawn_detached`, `winsetup`, `lock`, `requests`, `goahead` are in labt (white
paper section 11). dsxt adopted them (2026.12.10.3-.5) and passed at the DSX through a facility session (2026-12-10:
the go-ahead in the session window, STOP, an image); single mode and L1-L4 to finish. The white paper's 11.3-11.4
say how, for ls6t and phnt (labt 2026.12.10.7). Next: the template, built on them.

**Done (labt 2026.12.10.8): the template.** Copier, the guide inside the template (`template/project/GUIDE.md`, it travels with each project); questions: tool, title, instrument_name, package, prefix, port, repo, author, labt_version, version. A generated project passes its 12 tests on the simulator; `tests/test_template.py` keeps it so at every labt release. White paper section 12. Next: the first new instrument generated from it, and what it teaches goes back into the template or the guide.

**The desktop-session bridge (labt 2026.12.10.21; ftirt's proposal, 2026-12-11, its planning.md 2.1).** ftirt (OMNIC through DDE) and instront (Bluehill's API attaches to the running program) need what dsxt built for UI Automation: one process in the instrument software's desktop session, the file protocol, the heartbeat, a start at log-in or from SSH. Moved into `lab_translator.bridge` from dsxt's `bridge.py` / `bridge_client.py` (the translator gives its verbs and `info`); `winsetup.start_in_desktop` / `register_at_logon` (an Interactive scheduled task, as ftirt's `tools/dde_desktop.ps1` showed from SSH). Order: ftirt adopts first, then instront; dsxt later, when convenient (its own bridge works and was tested at the DSX; one part at a time). The template stays without a bridge (an SDK does not need one); `GUIDE.md` section 3 says when one is needed.

**The infrastructure first (labt 2026.12.10.22; instront's proposal, 2026-12-11, its planning.md section 5).** Superseding
the last sentence above: the template now ships the bridge (`ping`, `status`) and the Windows installer with its release
job, and `NEW_TRANSLATOR.md` builds both right after the first push, before the instrument's documents and probes. The
reasons: ftirt and instront each rebuilt dsxt's installer with the names changed before their first visit to the PC, and
both needed the bridge before any probe could run from SSH; a first visit to the PC is then "run the setup, start the
bridge, probe" instead of a clone, Python and pip, and every later version reaches the PC the same way. A translator
whose instrument answers over SSH (an SDK) removes `bridge.py` (it says what goes with it). The generic parts of their
`winsetup.py` (Tk, precompiling, the Claude app's entry over SSH) moved into labt's `winsetup`. Verified here: a
generated project's tests (25), its NSIS script compiled with warnings as errors, and a full build of its setup with a
stand-in embeddable Python; the first build with python.org's Python and Tk, and the first install, are the release
workflow's on Windows, at a generated translator's first tag. dsxt's end script reads the pid from `state.json`, which
dsxt's runner does write (runner.py line 209), so its updates do stop a running request; `runner.json` (with the pid's
start time) is the better source, for dsxt when convenient.

**The bridge in the session window (labt 2026.12.10.23; ftirt's notes, its planning.md 2.5).** Nicola (2026-12-11): the
bridge runs within the session, as in dsxt, not as a process of its own; 2026.12.10.22 started it alone, at log-in or
from SSH. A person at the PC should see the bridge, the request and STOP in one window, and End session should end
both. So labt now has the generic single-mode window (`sessionui.single_main`: the translator fills in its rows; the
bridge, the request, the go-ahead, STOP, End and Always on top are the same in every translator) and `bridge.Host`;
the template's `<tool> session` is that window, or the facility window hosting the same bridge; `bridge start` over SSH
opens the window. ftirt's second note (the infrastructure before the phases) was 2026.12.10.22's step order; now step 6
is all of it, including the session window, the chat over SSH and the facility pieces, and the phases run through it.

**The session window never waits (labt 2026.12.12.1; ftirt's planning.md 2.6).** Its panel's `view()` runs on the Tk
thread every second, in the process that serves the bridge: files only (the bridge's heartbeat, the request's folder),
never the instrument. .23's template broke its own rule (`Panel.rows` asked `instrument.connect().status()`), as ftirt
.48 had; fixed before any translator adopted it. Still open from ftirt's 2.6: a request's order lost between a chat
and the MCP server (note 1: `run_studies(..., order=[...])` in the template and labt-client).

**ls6t's decision (2026-12-10).** Adopted `spawn_detached`, `winsetup` and the lock; kept its request folder (a cost of
change: its names are read by every tool, the panels, reanalysis, the bench, 166 procedure tests) and its go-ahead
(an instrument's reason: asked inside LabSpec, where the operator answers). Recorded in the white paper 11.2 and 11.4
and in the guide (a go-ahead in the instrument's own software is a design of its own, with the same rules). Asked of
ls6t: the facility rule that a chat answers only its own account's request (its `confirm` checks the holder, not the
owner; `goahead.chat_refusal`).

**How it is made.** Copier (`copier copy --vcs-ref <tag> https://github.com/feranick/lab_translator.git <folder>`, `_subdirectory` set in `copier.yml`:
tool name, title, package, port, repository), whose update path brings later template changes into a project;
labt's CI generates a project on each tag and runs its tests, so the template never falls behind labt.

**To settle first.**
1. ~~Whether some of the request machinery is generic enough to move into labt~~: compared 2026-12-10 (the table
   above): the lock, the request folder, STOP and the go-ahead move into labt first; Nicola decides the order.
2. ~~Copier or cookiecutter~~: Copier (decided 2026-12-10, for its update path).
3. ~~Where the guidance lives~~: in the template (`GUIDE.md`, generated with each project); the white paper's section 12 points to it.

**What ftirt and instront learned (labt 2026.12.12.4).** Both translators' notes (2026-12-10..12) taken into labt and
the template, so the next translator starts with them: the bridge's watcher and publish (instront's Watch, its C3:
values frozen during a request looked live), the software's dialogs, a stopped bridge releasing a one-client API,
durations on the monotonic clock, the state compared before and after a request (ftirt's two worst bugs were side
effects of OMNIC's own stop), every study with a result, NaN refused, `order`, the admin's diagnostics, the probe as a
command, the reporting rules; and the guide's order: the infrastructure as the test loop, a read-only first version,
the chat right after reading. The labt pin left the workflow files: `client.yml@client-v1` builds the labt
`pyproject.toml` pins, since a GitHub `uses:` cannot be a variable.

## 12. Access: the PC's log-on is the check (decided, Nicola, 2026-12-15; built in labt 2026.12.15.4)

**Decided.** Every account that can log on to an instrument PC was vetted by IT's policies and trained by the lab
manager: a person good enough to log on is good enough to start a session. So no second gate of labt's own: each
PC's **Defaults are the instrument's working preset, allowed** (the kinds, limits, unsupervised runs and hours a
trained user gets), and what labt adds is the record and the exceptions:

- **Every account that starts a session is recorded at once**, allowed or refused, before any request or the
  session's end: `usage\<account>.seen.json` (first and last seen, sessions, refusals and the last one's reason),
  written by that account's own session (one file per account: no two writers). Usage lines stay as they were.
- **The admin page's Users** lists every such account with its first and last seen, sessions, requests and last use;
  an account first seen since an admin last pressed **Mark all reviewed** (`users_reviewed.json`, logged) is marked
  **new** (admins never); an account refused says why.
- **Overrides as before**, an account's own row over the defaults (a tighter cap, more kinds, unsupervised runs, or
  `allowed: false` to stop one person); **Own row** starts that row as a copy of the defaults.
- **SSH stays for admins only** (below), and the installer puts the session on every account's desktop (Public
  Desktop), so a user finds it at log-on.

**On each PC, once:** the admin page's Defaults: allowed, with the instrument's preset; `AllowGroups administrators` in
`sshd_config` (below).

The rest of this section, groups and a signed roster, was the first plan (2026-12-15, before the decision): kept as the
way to one place for all PCs if per-PC Defaults and overrides become too much; not built.

### 12.1 The first plan: domain groups and a signed roster (not built)

**The problem.** With tens of users per instrument, the admin adds each account by hand to each PC's policy
(`C:\ProgramData\<tool>\policy.json`, the admin page's Users), and keeps six PCs in step. Opening an instrument to every
account (Defaults: allowed) is not an option. **Given:** every user logs in to the instrument PCs with their MIT domain
account (the policy already keys rows by `DOMAIN\user`); every instrument PC has the same shared Dropbox folder,
**a mounted network drive that every account reads** (Nicola, 2026-12-15). **SSH is for admins only** (Nicola,
2026-12-15): users reach an instrument at the PC, or from their own computers through labt-client and the session
window they start at the PC (HTTPS, after pairing); admins use SSH too (the chat over SSH, `<tool> admin --ssh`,
`<tool> bridge start`).

**The design: two parts that work together.**

1. **Groups in the policy (who may use an instrument).** A new top key `groups`, rows like `users`' (allowed, kinds,
   unsupervised, request and session hours, limits), keyed by a domain group (`DOMAIN\phenom-users`). An account's
   settings: the defaults, then every group row it is a member of, then its own `users` row, then each limit the
   lowest of the instrument's, the policy's and its rows' (as now). Several groups combine permissively: allowed if
   any allows, the kinds' union, each group limit the highest among them, unsupervised if any (a person in
   `phenom-users` and `phenom-eds` gets both). A `users` row still wins, both ways (a personal cap, or
   `allowed: false` for one person in an allowed group).
   - **Membership from the account's own Windows token** (`GetTokenInformation(TokenGroups)` through ctypes, or `whoami
     /groups /fo csv`): the domain security groups, nested ones included, as of that log-on. No directory queries, no
     credentials, and it works with cached domain log-ons when the PC is off the network. The same trust as today:
     the account's name already comes from the process that runs as it.
   - **What it costs:** a change of membership takes effect at the user's next log-on at the PC (a switched-away
     session keeps its old token until the user logs off). An urgent removal goes in the roster's or the PC's `users` (`allowed: false`), which takes effect at
     the next policy read.
   - **Recorded:** each request's usage line names the group that allowed it, so the admin page's Users and Usage
     show who used an instrument through which group.

2. **A signed roster in the shared Dropbox (what each group may do, everywhere).** One file,
   `<Dropbox>\labt\roster.json`, for every instrument: per tool (`phnt`, `ls6t`, `dsxt`, `ftirt`, `instront`, `innot`)
   its `groups`, `users`, `defaults` and `admins`, in the policy's own format and validated by the same code. The
   admin edits it on the Mac and signs it (`labt roster sign`, Ed25519 with `cryptography`, already a dependency; the
   private key stays on the admin's computer). Each PC has the roster's path and the public key in its facility
   (`facility.json`, set by `<tool> admin init` or the admin page).
   - **On each PC:** every policy read checks the roster's time; a newer one whose signature holds is merged under the
     PC's own policy (the PC's `limits` caps and its own rows still apply on top) and copied into the facility folder
     (`roster.json`, the last good copy). A roster that fails its signature or validation is ignored and logged, and
     the admin page says why. The share out of reach (the PC offline, an SSH log-on refused by it) leaves the last good copy, its
     age on the admin page and in the session window after a set number of days.
   - **Why signed:** the shared folder is writable by everyone who shares it; a signature makes the roster the
     admin's alone, and a copied or edited file is refused.
   - **The admin page** gets a Groups section and shows each row's source (roster or this PC), with the roster's
     version and age; editing a roster row from one PC is refused (`labt roster` on the admin's computer does it).

**Reading it from every account: the network drive (settled 2026-12-15).** The shared Dropbox folder is a mounted
network drive every account reads, so each translator reads the roster itself, in whatever account it runs. Two things
to keep in mind:
- **A UNC path, not a drive letter**, in `facility.json` (`\\server\share\labt\roster.json`): a mapped letter exists
  only in the log-on sessions that mapped it, not in an SSH log-on or a scheduled task.
- **Users' translators always run in a desktop log-on**, which has the account's network credentials: their
  session window (which also serves their paired computers' requests) reads the roster from the share. Only admins
  log on over SSH, and an SSH log-on with a key has no network credentials (Windows' OpenSSH authenticates the key
  itself and never gets the password or a Kerberos ticket), so the share may refuse it. That touches admins alone,
  whose rights come from being Administrators, not from the roster: their tools over SSH use the last good copy, and
  the admin page shows its age.

**SSH for admins only, enforced by the PC.** labt does not grant SSH; the PC's OpenSSH server does. On each PC:
`AllowGroups administrators` in `C:\ProgramData\ssh\sshd_config` (Windows' OpenSSH matches local group names in
lower case), then `Restart-Service sshd`; admins' keys in `administrators_authorized_keys`, as now. Without it, any
domain account with a password or a key could open a shell: labt would still apply the policy to it, but a shell is
more than a translator. The setup's log and the admin page check `sshd_config` and say when SSH is open to
non-administrators (they never change it: it is the PC's).

**Steps.**

1. `facility`: `groups` in the policy (validated as `users`' rows); `account_groups()` from the token (Windows; empty
   elsewhere, a test hook); `effective()` with the group layer; the usage line's `via`.
2. Admin page: Groups (add, edit, remove; a group typed as `DOMAIN\name`); Users shows `via`.
3. `lab_translator.roster`: the format, `sign`/`verify` (Ed25519), the merge under a PC's policy, the last good copy;
   `labt roster keygen | sign | check | push` (a console script of labt's, run on the admin's computer).
4. `facility.json`: `roster` (path) and `roster_key` (the public key); `<tool> admin init --roster PATH --key KEY`,
   and the admin page's For admins.
5. Tests: groups resolution (several groups, a `users` row over a group, `allowed: false`), a tampered roster refused,
   an old roster kept when Dropbox is gone, the merge never above the PC's caps.
6. `winsetup`: read `sshd_config`; the setup's log and the admin page's For admins say whether `AllowGroups`
   limits SSH to administrators, and how to set it.
7. At a PC: `whoami /groups` lists the lab's group (Q1); the roster read by its UNC path from a user's session window
   (Q2); a membership change seen after a new log-on; a non-admin account refused by SSH.

**Open.**

| Id | Question | How |
|---|---|---|
| Q1 | Can the lab have domain security groups it manages itself (a Moira list mirrored into the domain, or groups made by the department's IT), and what are they called on the PCs? Without them, the roster lists accounts by name: still one place for every instrument, without the groups | ask IS&T or the department's IT; `whoami /groups` at a PC |
| Q2 | ~~Can every account read the shared Dropbox?~~ **Yes** (2026-12-15): a mounted network drive; SSH is for admins only, so users always read it from a desktop log-on. Still: its UNC path | `net use` at a PC |
| Q3 | Admins in the roster too (the page's Admins for every PC), or each PC's own? Changing a policy still needs an elevated Administrator at the PC | Nicola |
| Q4 | Several groups: most permissive (proposed) or the first listed? | Nicola |

## 13. The session's firewall rule on every network (decided, Nicola, 2026-12-18; built in labt 2026.12.18.2)

Found by innot at the tester (2026-12-17/18): its network is Public, and the setup's rule (`profile=domain,private`)
never applied there, while the admin page's check said the rule was there. Windows' own question about pythonw.exe,
cancelled, also adds a block rule for it, which wins over an allow rule. Asked whether to cover Public networks: yes.

- The rule: TCP on the session's port, inbound, `profile=any`; on a setup's installation tied to its Python
  (`<install>\python\pythonw.exe` for the shortcuts, `python.exe` for `<tool> session` typed in its shell), after
  deleting every earlier inbound rule for those two programs (Windows' block rules among them). A rule for the program
  also keeps Windows from asking. A pip install or a venv gets the rule for the port alone (a venv's python.exe only
  starts the base Python). The setup (SecFirewall), `tls.firewall_commands` and the admin page give the same commands.
- The check (`tls.firewall_status`, the admin page's For users): a rule of that name allowing the port, on every
  network category the PC is on now, with no enabled block rule for those programs or the port; what stops users'
  chats is said in words. netsh's words not read (another language): the check as before.
- Stays in innot (not every PC needs it): asking for the rule again at each boot (its C: forgets it), its folders on
  D:, its shortcut in the install folder (no write-filter support in labt, 2026-12-17).
