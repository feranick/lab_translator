# White paper: moving a translator onto labt

Version 2026.12.10.9, for labt 2026.12.09.26 and later (2026.12.10.3 for `procs.record_alive`, 2026.12.10.6 for
section 11, 2026.12.10.8 for section 12) (dsxt 2026.12.09.23 is the reference). Author: Nicola Ferralis.

**Who this is for:** the development chats of **ls6t** (labspec_translator, HORIBA XploRA Plus Raman) and **phnt**
(phenom_translator, Thermo Phenom XL). Each follows the same steps, in order, and ends with its translator running
its facility mode on labt.

**What it replaces:** each translator's own copy of the facility layer: `facility.py`, `sessions.py`,
`sessionui.py`, `netpanel.py`, `adminpanel.py`, `http_util.py`, the facility users' client (`client.py`,
`mcpb/server/index.js`, `installer/<tool>-client*`, `build_mcpb.py`, `build_client_exe.py`) and, in phnt,
`lifecycle.py`. What remains in the translator is its instrument (bridge, runner, lock, requests), its study
format and validation, its MCP tools, and what its session window shows about the instrument.

**The reference:** dsxt (olympusDSX10_translator) moved first, in 2026.12.09.18 and .19 (labt .11 and .12). Every
step below names the dsxt file that does it. Read dsxt's `dsx_translator/facility.py`,
`dsx_translator/facility_session.py`, `api.checked` and `tests/test_facility.py` before starting: they are short and
they work.

Contents: [1 Why](#1-why) · [2 Ground rules](#2-ground-rules) · [3 labt in one page](#3-labt-in-one-page) ·
[4 The steps](#4-the-steps) · [5 ls6t: the specifics](#5-ls6t-the-specifics) ·
[6 phnt: the specifics](#6-phnt-the-specifics) · [7 Pitfalls found in dsxt](#7-pitfalls-found-in-dsxt) ·
[8 What each translator gains](#8-what-each-translator-gains) · [9 Done when](#9-done-when) ·
[10 Your own client (labt .26): what each translator does now](#10-your-own-client-labt-26-what-each-translator-does-now) ·
[11 labt's request machinery (2026.12.10.6)](#11-labts-request-machinery-2026121006) ·
[12 A new translator: the template](#12-a-new-translator-the-template-labt-2026121008) ·
[Appendix A: dsxt's code](#appendix-a-dsxts-code-the-reference)

---

## 1. Why

ls6t built the facility user mode on 2026-12-01..03; phnt ported it on 2026-12-03..04. A week later the two copies
differed in hundreds of lines per module (facility 1,015 differing lines, sessions 1,162, adminpanel 890, netpanel
926, with the tool names masked), and each had fixes the other lacked. dsxt would have been a third copy. labt is the
merge: one copy, tested once on Linux, macOS and Windows, fixed once.

Nothing changes for an admin or a user in how the facility mode is used: the same commands (`<tool> session`,
`<tool> admin`, `<tool> admin init`), the same ports (ls6t 8643, phnt 8773), the same facility folder, policy file and
usage log. What changes: one client for every instrument (labt-client), the fixes and features of section 8, and the
translator's own code getting much smaller.

## 2. Ground rules

1. **labt is not changed from a translator's chat.** If labt lacks something or does something wrong, write it up
   for labt's chat: what, why, and a failing test against labt's fake instrument (`tests/conftest.py`). The
   translator pins a labt version; a labt fix reaches it when it pins the next one.
2. **labt never imports a translator.** The translator describes itself once (`Instrument`) and hands labt what it
   needs as callables. If a step seems to need labt to know a translator, the callable is missing: ask labt's chat.
3. **Keep the names people use.** CLI commands and their options, environment variables (`<PREFIX>_FACILITY`,
   `<PREFIX>_ACCESS`, `<PREFIX>_HOME`, ...), ports, the facility folder (`%ProgramData%\<tool>`), the policy's keys
   (so every `policy.json` stays valid), the usage log's lines, the certificate's fingerprint (users pinned it).
4. **Move in small versions, each with every test passing.** Section 4's steps are a good cut: one translator
   version per step or two.
5. **Facility files written before the move are read as they are.** labt reads `policy.json`, `usage/*.jsonl` and
   `session.json` in the format both translators already write; `<tool> admin init`, run again, moves what labt keeps
   elsewhere (section 4, step 9).
6. **Nicola's rules for his repos apply:** the chat does not commit or push. Each change ends with one command he
   runs: `cd ~/Software/<repo> && git add -A && (git commit -m "<version>: <summary>" || true) && git tag <version> &&
   git push && git push --tags` (version YYYY.MM.DD.N). Never a Co-Authored-By line or a session link in a commit.
   Use established libraries (numpy, cryptography, psutil, ...) rather than writing their work again.
7. **Push order:** labt's tag must be on GitHub before the translator's tag that pins it (the translator's CI and
   installer fetch labt from that tag).

## 3. labt in one page

`pip` name `lab_translator`; import `lab_translator`. labt has no top-level re-exports: import from the modules.

### 3.1 `Instrument` and `Limit` (`lab_translator.instrument`)

A translator makes one `Instrument` at import time. Every callable is called when needed, never at import, so
environment variables and test fixtures apply as they change.

| Field | What | Required |
|---|---|---|
| `tool` | `"ls6t"`, `"phnt"`: file names, the header `X-<Tool>`, the exit file `<tool>-exit`, `<tool>-cert.pem` | yes |
| `title` | `"the Raman"`, `"the Phenom"`: in refusals and the window ("... not allowed to run the Phenom through phnt"). Keep the words the translator's refusals already use (rule 2.3) | yes |
| `prefix` | `"LS6T"`, `"PHNT"`: `<PREFIX>_ACCESS=user` | yes |
| `home` | `config.home`: this account's folder (single mode; `admin init` copies it; the certificate in single mode) | yes |
| `facility_dir` | `config.facility_dir`: the facility folder, made or not (None: none on this computer) | yes |
| `profile` | `profile.load`: a dict whose `"limits"` hold the instrument's own maxima | yes |
| `limits` | `[Limit, ...]` (below) | yes |
| `kinds` | every study kind | yes |
| `default_kinds` | what the policy's defaults allow at first | yes |
| `port` | the session's HTTPS port (ls6t 8643, phnt 8773) | yes |
| `version` | the translator's `__version__` (shown beside labt's in the window) | yes |
| `profile_path` | the profile's file (the admin page shows it) | |
| `profile_checked` | `() -> (profile, read_well)`: a check against a profile read badly is not cached | |
| `kind_of` | `(study) -> kind` (default: `study["kind"]`) | |
| `kind_errors` | `(name, study, allowed_kinds, user) -> [errors]` or `None` for labt's rule: a translator's own kind rule (phnt: a study inside a survey) | |
| `live_names` | what changes while the instrument runs (lock, learned data, the bridge's folder): kept in `live\`, the one folder users may write. Top-level names **or glob patterns** (`"lock.json"`, `"*.jsonl"`, `"bridge"`; each also as `sim_<name>`) (labt .17) | |
| `live_exclude` | names or patterns never live though a pattern matches them; the profile's file is never live in any case (labt .17) | |
| `init_skip` | top-level names in an account's folder that `admin init` must not copy, to the root or to `live\` (a lock, a cache) | |
| `usage_columns` | extra usage columns summed into the session's line (phnt: `beam_on_s`) | |
| `tools` | a ToolSet: `MCPTools(mcp_server.server, names=USER_TOOLS)` (3.4) | for sessions |
| `instructions` | the MCP server's instructions (set lazily: 4.4) | for sessions |
| `instrument_name` | `() -> "XploRA Plus"`: the session's MCP server name | |
| `lock_holder` | `() -> {request, user, since, pid}` of the running request, or None | for sessions |
| `cancel` | `(request, by) -> ...`: STOP, as the translator's own cancel | for sessions |
| `reach_check` | `() -> {ok, error, note}`: can this account reach the instrument now (shown in the window, said at pairing) | |
| `interrupted` | `() -> [requests]` this account's requests a log-off cut short | |

`Limit(key, label, unit, profile_key, factor=1.0, integer=False, lowers=())`: `key` is the policy's key (keep the
translator's: every `policy.json` stays valid); `label` and `unit` are what the admin page and refusals say;
`profile_key` is where the instrument's own maximum is, `profile["limits"][profile_key]`, in the translator's units;
the policy value times `factor` is the profile's (hours in the policy, minutes in the profile: `factor=60`);
`integer` shows and applies whole numbers; `lowers` names other profile limits this one also caps (phnt: `kv_max`
lowers `kv_max_sensitive`). A limit of 0 is valid (labt .11): the instrument's own "none", which a policy cannot
raise. `lowers` reaches only keys of `profile["limits"]`: a cap nested elsewhere in the profile (ls6t's per-laser
`profile["lasers"][k]["max_filter_pct"]`) is not lowered, so the translator's checks must take the lowest of it and
the global limit (ls6t's do), or lower it themselves.

### 3.2 `Facility` (`lab_translator.facility`)

`FAC = Facility(INSTRUMENT)`, one per translator. Module-level helpers: `current_user()` (DOMAIN\\user on Windows),
`norm(name)`, `safe_name(account)`, `ASK` ("ask the instrument's admin").

| Method | What |
|---|---|
| `folder()`, `active()`, `live_dir()`, `policy_path()`, `usage_dir()`, `tls_dir()` | the folders; `active()` once `facility.json` is there |
| `is_live(name)` | a top-level name is live (patterns, exclusions, never the profile or the facility's own files) |
| `access(pol=None)` | `{facility, mode: single/admin/user, user, why}` |
| `is_user()`, `is_windows_admin()`, `forced_user()` | who |
| `load_policy(prof=None) -> (pol, why)` | the policy checked against the instrument's maxima (cached; a failed read never cached) |
| `check_policy(pol, prof) -> [errors]`, `save_policy(pol, change, prof=None)` | an elevated Administrator saves (atomic, logged, ACLs again) |
| `effective(pol, user, prof)` | an account's settings: each limit the lowest of the instrument's, the policy's, the defaults' and its own |
| `apply_limits(prof, limits)` | a copy of the profile with these limits (and what each `lowers`) |
| `for_request(studies, prof=None)` | `{mode, user, profile (with the account's limits), errors, study_errors, effective}`: what validation needs |
| `user_errors(errors, user, prof)` | errors in the policy's words: no profile keys, no environment variables, "ask the instrument's admin" |
| `policy_for_request(prof=None)` | what a user's request keeps for its whole run (pass the **full** profile: section 7) |
| `status()` | for `study_format`: whom the LLM acts for, the kinds and limits |
| `record_usage(row)`, `request_usage(folder, req, state, acquisition_s=None, **extra)` | the usage line of a request (`req["created"]` as `"%Y-%m-%d %H:%M:%S"`, `req["studies"]`) |
| `read_usage(since, until, user)`, `usage_csv(rows)`, `known_users(pol)` | the admin page's Usage |
| `init(copy_from=None, make_cert=None)` | `<tool> admin init`: idempotent; copies the account's folder, the first policy, `live\`, the certificate, ACLs; migrates old live files and `panel\tls` |
| `migrate_live()`, `acl_plan(root)`, `apply_acls(root=None)`, `policy_log(n)`, `clear_cache()` | maintenance |

### 3.3 `sessions` (`lab_translator.sessions`)

| Name | What |
|---|---|
| `Session(fac, port=None, network_host=None, panel=None, serve=True)` | one session on the PC; raises `Refused` with the reason (not allowed, another session, another account's request). Its HTTPS server serves `/mcp` |
| `s.line()`, `s.code`, `s.pair(code)`, `s.end(reason, stop_request=False, by=...)`, `s.close(wait=True)`, `s.tick()` | the line, pairing, the end (a running request runs on unless `stop_request`) |
| `s.check_request(estimate_min) -> reason or None` | without unsupervised runs, a request must end within the session |
| `s.note_request(request_id)` | the translator started a request in this session |
| `s.id`, `s.user`, `s.started`, `s.expires`, `s.unsupervised`, `s.ended` | for the request's record |
| `active()` | the `Session` this process serves, or None (replaces ls6t's `facility.SESSION`, phnt's `sessions.ACTIVE`) |
| `MCPTools(server, names)` | the translator's own MCP tools (mcp 1.x FastMCP or 2.x MCPServer), limited to `names` |
| `FunctionTools({name: fn})` | functions with signatures and docstrings, if a translator has no MCP server object |
| `Files(fac).current()`, `.request_end(by, stop_request)`, `.ended_info(...)` | the session record (`live\session.json`) seen from other processes (replaces ls6t's `facility.session()`) |
| `run_console(fac, port, network_host, panel)` | `<tool> session --no-window` |

### 3.4 The session window (`lab_translator.sessionui`)

`sessionui.main(s_or_factory, panel, close_extra=None) -> int`: give it `lambda: Session(FAC)` (a refusal is shown
in a dialog) and a **panel**, the translator's part of the window:

```python
class Panel:
    def view(self) -> dict:      # {"rows": [[label, text], ...], "warnings": [...],
        ...                      #  "request": {"request", "line", "question", "can_answer", "can_stop"}}
    def stop(self, request): ...           # STOP, at once, no dialog
    def answer(self, request, yes): ...    # the operator's Yes / No to the request's question
    def close(self): ...                   # the window closed
```

The window shows whose session it is and until when, the line with Copy / New code / the code's time left / a QR
code, paired or not, where labt-client comes from, the panel's rows and warnings, the request with Yes (enabled
after 3 s) and No on the left, STOP (large, red, grey when idle), End session (asks), Always on top (ticked, kept per
account) and the lock-the-screen note. `sessionui.texts(s, view)` is everything it shows, testable without a
display.

### 3.5 Other modules

| Module | A translator calls |
|---|---|
| `netpanel` | `make_server(...)` is called by `Session`. The browser panel's own interface: `page()`, `view(query)` (the GET /view query string as a dict, e.g. `{"have": key}`; a `view()` without the argument still works), `stop(request, body)`, `answer(request, yes, body)` (labt .24: body is the page's POST, or the window's shown request, so a click answers only the question it was for; a dict returned is the page's answer; the old two-argument forms still work) |
| `sessions.panel_link(fac)`, `Session.panel_link()` | the browser panel's one-time link for the session running on the PC, from **any** of its processes: the session's server keeps the panel's codes in `live\panel_codes.json` (hashes only), so the MCP server over SSH can make a link it accepts (labt .19; phnt found it) |
| `adminpanel` | `main(fac, ssh=None, port=0, open_browser=True, remote=None)` (`<tool> admin [--ssh]`), `feed(Local(fac))` (`<tool> admin-feed`) |
| `tls` | `ensure_cert(folder, tool)` (as `make_cert` for `init`), `adopt_self_made(folder, tool)` (phnt's `cert.pem`), `firewall_command(rule, port)`, `firewall_rule_present(port, rules)`, `names()`, `short_fingerprint` |
| `web` | `Handler` (the base of any server: headers, bounded JSON, Host/Origin/key checks), `LocalServer`, `exclusive_bind`, `BodyError`, `content_length`, `json_object`, `split_host`, `origin_ok`, `key_ok`, `local_host_ok` (replaces `http_util`) |
| `lifecycle` | `Lifecycle(tool)`: `watch_exit(on_exit)`, `exit_requested(since)`, `request_exit()`, `watch_parents(on_gone)`, `exit_file()` |
| `codes` | `Codes(path)`: one-time codes (labt's sessions and panel use it already) |
| `store` | `read_json` (retries while Windows holds the file), `write_json` (atomic), `append_jsonl`, `tail_jsonl` |
| `lock` | `InstrumentLock(path)`: `take(request, extra=None, wait_s=0, while_waiting=None)` (None: taken; else the holder), `release(request)`, `holder()`, `held_here()`: an operating-system lock (freed when its process ends) and the record of who holds it (labt 2026.12.10.6, section 11) |
| `requests` | `RequestStore(out_dir, tool, version)`: `create`, `find`, `recent`; per folder `request`, `studies`, `state`, `set_state`, `finished`, `result`, `write_result`, `cancel` / `cancelled` (STOP), `heartbeat` / `runner_alive` (section 11) |
| `goahead` | `ask(folder, text, wait_s, show=None, stopped=None)`, `pending(folder)`, `answer(folder, question_id, said, by)`, `chat_refusal(chat_answers, owner, me, facility)` (section 11) |
| `procs` | `spawn_detached(cmd, folder, pythonpath=...)` (the runner in its own process), `started_at`, `pid_alive`, `record_alive` |
| `winsetup` | `Log`, `exit_code`, `check_imports`, `add_to_path` / `remove_from_path` (this account's or every account's PATH), `path_add` / `path_remove` (section 11) |
| `client` / `client_kit/index.js` | labt-client (facility users' computers): the Python client and the Node one |
| `build_client` | labt-client built for one instrument, from the translator's own repository (labt .26): `python -m lab_translator.build_client --tool <tool> --tools client_tools/<tool>.json ...`; `init` (the Windows setup script), `tools` (the tool list), `stale_tools` (a test), `ci` (labt's reusable workflow `.github/workflows/client.yml`, which a translator's release calls). Step 10 |

## 4. The steps

Each step: what to do, where dsxt did it, how to check. Run the translator's whole test suite after each.

### Step 0. Prepare

1. Read this paper, labt's `README.md` and `CHANGELOG.md` (each row says what a translator must change), and dsxt's
   files named in Appendix A.
2. Install labt in the development environment from its tag: `pip install "lab_translator @
   git+https://github.com/feranick/lab_translator@2026.12.09.17"`. Without network, from Nicola's clone, a copy of
   the tag: `git -C ~/Software/lab_translator archive 2026.12.09.17 | tar -x -C <an empty temporary folder>`, then
   `pip install <that folder>`. Never `pip install -e` of labt's own folder: it writes `lab_translator.egg-info`
   into it, and a translator's chat leaves labt's folder as it is.
3. Inventory, and keep the list in the translator's `planning.md`:
   - every call into the facility layer from the rest of the translator (`grep -n "facility\.\|sessions\.\|netpanel\.\|http_util\|lifecycle\." <pkg>/*.py`; sections 5 and 6 list them as of 2026-12-09);
   - every session wrapper (`_t_*` in `sessions.py`) and how it differs from the MCP tool of the same name;
   - the translator's facility tests, and which test labt's machinery (they go) and which test the translator's use of it (they stay, rewritten in step 12).
4. Baseline: the suite passes; note the count.

### Step 1. Pin labt and carry it in the installer

labt is not on PyPI; it is pinned by version and fetched from its tag. dsxt: `pyproject.toml`, `installer/labt.py`,
`installer/build_installer.py`, `.github/workflows/installer.yml`, `<pkg>/winsetup.py`.

1. `pyproject.toml` dependencies: `"lab_translator==2026.12.9.17",` (pip's form of the tag 2026.12.09.17; the
   leading zeros dropped; the latest labt tag when you start). labt brings `cryptography`, `segno`, `psutil`.
2. Copy dsxt's `installer/labt.py` unchanged (it reads the pin from `pyproject.toml`): `python installer/labt.py tag`
   prints the tag, `install` pip-installs it into this Python, `wheel DIR` builds its wheel.
3. `installer/build_installer.py`: before the `pip install --target ... --platform win_amd64 --only-binary=:all:`
   of the translator's wheel, build labt's wheel with `labt.py wheel` and add `--find-links <that folder>` (dsxt's
   `labt_wheel()`); with `--wheels` (offline), labt's wheel must be in that folder.
4. CI (`.github/workflows/*.yml`): `python installer/labt.py install` before `pip install -e ".[...]"`. The workflow
   folder is protected from the chat's file tools: give Nicola the file to copy in, **before** he commits.
5. `winsetup.py` (or whatever the installer runs to check the install): add `lab_translator`, `cryptography`,
   `segno` to the modules it imports.
6. INSTALL.md, "From source": `python installer/labt.py install` before `pip install -e .`.

Check: the installer builds; the installed Python imports `lab_translator`; `<tool> status` can show labt's version
(add it: dsxt's `api.status()["labt"]`).

### Step 2. The `Instrument` description

A new module, `<pkg>/facility.py` (it will replace the old one in step 3; until then name it `labt_instrument.py`
and import it from nowhere). dsxt: `dsx_translator/facility.py` (Appendix A.1).

1. The `Instrument(...)` from 3.1, with the translator's own callables. Sections 5.1 and 6.1 give each translator's
   `limits` list, worked out from its `LIMITS` tables.
2. `FAC = Facility(INSTRUMENT)`.
3. `lock_holder`: the translator's lock as `{request, user, since, pid}`, None when no live process holds it.
   **Judge "live" by the pid and its start time**, never by the pid alone: record `pid_started =
   procs.started_at()` (and `since_at = time.time()`) when the lock is taken, and test it with
   `procs.record_alive(h, "since_at")` (labt 2026.12.10.3). After a log-off Windows soon gives a dead process's
   pid to another one, which a pid-only check takes for the holder: the instrument stays "busy" for good (the
   Phenom, 2026-12-10: a session ended by a log-off refused the next one; labt's own records use it since). The
   same for any other record of a process the translator keeps (a runner, a bridge, a panel). dsxt:
   `lock.alive` (2026.12.10.2).
4. `cancel`: `(request, by) -> api.cancel(request, by)`.
5. `reach_check`: what a session should tell its account at once if the instrument cannot be reached from it
   (LabSpec or the Phenom software open in another account, the bridge not running).
6. `tools`: lazily (dsxt's `_LazyTools`): `MCPTools(mcp_server.server, names=mcp_server.USER_TOOLS)` imported on
   first use, so importing `facility` never imports the MCP SDK.
7. `instructions`: set when a session starts (dsxt's `with_instructions()`), for the same reason.
8. `usage_columns`, `live_names`, `init_skip`: from the old module's constants (sections 5, 6). **Every** file or
   folder the translator writes while it runs, whoever runs it, must be live: with labt's permissions users write
   only `live\`, and a missed name is a file users cannot write on a facility PC. A translator with many such files
   (ls6t: ~35 learned files and its bridge folder) uses patterns (`"*.json"`, `"*.jsonl"`, `"bridge"`) with
   `live_exclude` for what matches but is not live; the profile's file is never live. `admin init` copies an
   account's live files into `live\` (labt .17; before, it dropped them: ls6t found it). A lock or cache that
   must not be carried from an account's folder goes in `init_skip` (dsxt: `lock.json`). Check: `FAC.is_live(n)`
   for every name the translator writes; it is also True for what labt keeps in `live\` itself (`instrument.lock`,
   `panel`, `session.json`, `panel_codes.json`: labt .20), which `admin init` never carries from an account.

Check, with a test: `FAC.instrument_max(profile.default())` gives every policy key with the profile's value;
`FAC.default_policy(prof)` passes `FAC.check_policy`; an existing `policy.json` from the instrument PC (copy one into
the test data) loads with no error.

### Step 3. Replace `facility.py`

Keep the module and its names for one release, as a facade on `FAC`, so the call sites in `api`, `runner`,
`profile`, `winsetup`, `survey` keep working; move them to `FAC` directly afterwards (or keep the facade: it is
small).

```python
# <pkg>/facility.py
from lab_translator.facility import ASK, Facility, current_user, norm, safe_name
from lab_translator.instrument import Instrument, Limit
from lab_translator import sessions as _sessions, tls as _tls
from . import __version__, config, profile

INSTRUMENT = Instrument(...)            # step 2
FAC = Facility(INSTRUMENT)

access, is_user, load_policy, save_policy = FAC.access, FAC.is_user, FAC.load_policy, FAC.save_policy
effective, apply_limits, for_request, user_errors = FAC.effective, FAC.apply_limits, FAC.for_request, FAC.user_errors
status, policy_for_request, record_usage, request_usage = FAC.status, FAC.policy_for_request, FAC.record_usage, FAC.request_usage
read_usage, usage_csv, known_users, acl_plan, apply_acls = FAC.read_usage, FAC.usage_csv, FAC.known_users, FAC.acl_plan, FAC.apply_acls
clear_policy_cache = FAC.clear_cache


def init(from_dir=None):
    return FAC.init(from_dir, make_cert=lambda d: _tls.ensure_cert(d, INSTRUMENT.tool))


def session():                          # ls6t's facility.session()
    return _sessions.Files(FAC).current()
```

Then, at each call site:

1. **Validation** (dsxt's `api.checked`): `fr = FAC.for_request(studies)`; validate against `fr["profile"]`; collect
   `fr["errors"]`, `fr["study_errors"]` and the validator's own; in user mode pass them through
   `FAC.user_errors(errors, fr["user"], fr["profile"])`. Use the same function for `validate_studies`, `run_studies`
   and `study_format` (the format shows the account's limits).
2. **The request record**: `user = current_user()` (DOMAIN\\user, the same form labt compares), `access =
   fr["mode"]`, and in user mode `policy = FAC.policy_for_request()` with the **full** profile.
3. **The run**: the runner applies `FAC.apply_limits(profile, request["policy"]["limits"])` (a request keeps its
   limits, a lowered limit applies from the next request).
4. **Usage**: at the end of every request, `FAC.record_usage(FAC.request_usage(folder, req, outcome,
   acquisition_s=..., <usage columns>, session=<the session's id>))`; a failure never stops a request (dsxt's
   `runner.usage`). Count what the request **saved**, also when it was stopped: a stopped request may never reach
   the step that reads its files (dsxt L8: a series stopped after one image counted 0; dsxt's `saved_images` counts
   the captures that wrote a file). The request keeps its session (`req["session"] = {"id", "started_at", "user"}`,
   as phnt already does): a session's own usage line sums its requests when it ends, so a request that outlives its
   session (End session with a request running) is in its own line but not in the session's totals; the session id
   on the request line lets the admin page join them later.
5. **The lock**: on a facility PC in `live\` (dsxt's `lock.path()`), its holder's `user` from `current_user()`.
6. Names that labt spells differently: section 5.2 (ls6t) and 6.2 (phnt).

Check: the translator's own facility tests still pass with the facade, including the refusal texts (labt's words
may differ slightly from the old ones: update the test's expected text, not labt).

### Step 4. Sessions: serve the MCP tools, delete the wrappers

ls6t's `sessions.py` has 18 tool wrappers, phnt's 19 (`_t_pair`, `_t_study_format`, ... `_t_end_survey`): each tool
written twice, once for the MCP server and once for the session. labt serves the MCP server's own tools.

1. In `mcp_server.py`: `USER_TOOLS = (...)`, the tools a facility user's session serves (every tool a user may call;
   not `pair`, which labt adds).
2. **Audit each wrapper against its MCP tool** before deleting it. A wrapper that only calls the same `api` function
   with the same arguments goes. A wrapper that does more must have that behaviour moved into `api` (keyed on
   `FAC.access()["mode"]`, as dsxt's `instrument("discover")` refuses users), or into the MCP tool, never into labt.
   What to look for (phnt as of 2026-12-09):
   - defaults: `study_status(request="")` and `cancel(request="")` take the account's newest request when none is
     given: does the MCP tool?
   - "this account's own": a session may only see and stop its own account's requests. When each account's requests
     live in its own output folder (as in dsxt), `find(request)` gives this for free; check that it is so;
   - `get_image` returns `{"_image": png, "text": where}` in the session and an MCP `Image` from the server: labt
     passes the MCP server's content through (`MCPTools` returns the image and text content as the server makes
     them), so the MCP tool must return both the image and the text;
   - `run_studies(studies, survey="")`: the survey argument must be on the MCP tool;
   - `panel_access`: the link to the browser panel (`sessions.panel_link(FAC)` from labt, which works from the
     session's process and from the MCP server over SSH alike);
   - docstrings: the session's said "this account's"; the MCP tool's text is what the user's chat now reads.
3. `api.run_studies` (and phnt's survey start): `s = sessions.active()`; when it runs and has not ended,
   `s.check_request(minutes)` before starting (refuse with its reason), `s.note_request(id)` after; keep phnt's
   `req["session"] = {"id": s.id, "started_at": s.started, "user": s.user, "pid": os.getpid()}`.
4. Delete `sessions.py` (or leave a few lines that re-export `active`); replace `sessions.ACTIVE` /
   `facility.SESSION` with `sessions.active()`.
5. **The client's tool list** lives in the translator's own repository (labt .26): `client_tools/<tool>.json`, the
   tools its labt-client lists before the first pairing (step 10 builds the client from it). It must be what the
   session lists after pairing, so make it from `INSTRUMENT.tools` (the session's own tools), again whenever a
   description changes, and commit it:

   ```
   python -m lab_translator.build_client tools --instrument <pkg>.<facility module>:INSTRUMENT --out client_tools/<tool>.json
   ```

   and keep it so with a test (it fails when a description changed and the file did not):

   ```python
   def test_the_clients_tool_list_is_up_to_date():
       from lab_translator import build_client
       assert not build_client.stale_tools(ROOT / "client_tools" / "<tool>.json", INSTRUMENT), \
           "python -m lab_translator.build_client tools --instrument <pkg>.<module>:INSTRUMENT --out client_tools/<tool>.json"
   ```

   Where `INSTRUMENT.tools` is labt's `MCPTools` as is, that is the MCP server's user tools. A translator may wrap
   it to tell a facility user's chat what differs in a session (ls6t: the waits as a session caps them, "In a
   facility session only action 'status' answers", "this account's requests only"), so a chat does not learn a
   refusal by trying; then the wrapper's list is the one to keep.

6. **A tool's time in a session.** labt-client gives up on a call after 70 s, and `/mcp` answers with JSON only:
   progress notices a tool sends (`ctx.report_progress`) do not reach the chat, and labt does not interrupt a tool.
   So while `sessions.active()` is set, every wait of a tool (`wait_s`, polling for a result) is capped at
   `sessions.TOOL_WAIT_S` (40 s; labt .17). Over SSH the translator's own limits stay (ls6t's flat tools wait up to
   ~90 s there). dsxt: `mcp_server.wait_cap()`.

Check: dsxt's `test_a_session_serves_dsxts_tools_with_the_users_limits` (Appendix A.4), adapted: a session over real
HTTPS on 127.0.0.1, `initialize`, `tools/list` (pair first, then the user tools), `pair` with the code,
`run_studies` refused over a limit in the policy's words, then accepted, and `s.requests == 1`.

### Step 5. The session window

`<tool> session` becomes labt's window with the translator's `Panel` (3.4). dsxt: `facility_session.py`
(Appendix A.2).

1. `Panel.view()`: the translator's instrument rows (what its old window's instrument box showed: ls6t's laser,
   shutter, LabSpec; phnt's mode, door, vacuum, kV, the holder), warnings, and the request (`line`, its pending
   question, `can_answer`, `can_stop`).
2. `Panel.stop(request, body=None)`: the translator's STOP (`api.cancel(request, by="the session window at the PC")`).
3. `Panel.answer(request, yes, body=None)`: the operator's answer (`api.confirm(..., by="the session window at the
   PC")` or the go-ahead function directly). **Answer only the question the click was for**: the window and the page
   poll about once a second, so a click can arrive just after the question changed. Put the question's identity in
   `view()["request"]` (ls6t's `seq`, a question id): the window passes the request dict it was showing as `body`
   (with `yes`), and the browser page sends it in its POST (step 6). Refuse a click whose id is not the one still
   waiting, and return `{"ok": False, "error": "..."}`: the window and the page show the error instead of
   "answered". Give `body` a default (labt before .24 calls `answer(request, yes)`); return nothing for "ok".
4. `cli.py`: `session` → `sessionui.main(lambda: sessions.Session(FAC, port=a.port, network_host=a.network_host),
   Panel())`; `session --no-window` → `sessions.run_console(FAC, a.port, a.network_host, Panel())`. Keep the options.
5. Anything the process must do before Tk starts (ls6t: `status_ui._tcl_env()` for the installer's Python, and its
   `TK_MISSING` message) runs before `sessionui.main`.
6. **End session**: labt ends the chat's access at once and leaves a running request running (as ls6t and phnt did).
   If the translator's process must keep serving that request after the window closes (dsxt's bridge runs in the
   session's process), do it after `sessionui.main` returns, as dsxt's `facility_session.main` does with its
   `until_free` window. ls6t and phnt run their requests in a runner process of their own: check that nothing the
   runner needs lives in the session's process.
7. **No windows of the translator's own beside the session window.** While a facility session's window is open it
   shows the request with STOP and the operator's question with Yes / No. If the translator also opens its own
   STOP or question window for each request (dsxt's runner did, through its bridge), there are two STOP buttons on
   the screen: at the DSX (L7) a person pressed the small one meaning End session, and the request stopped. Skip
   them while `sessions.Files(FAC).current()` is not None (dsxt's `facility.session_window_open()`, used by
   `runner.stop_window` and `runner.go_ahead`); keep them for single mode and the admin's SSH requests. ls6t's
   `status_ui` and phnt's `panel.py` (the operator panel): check what they open during a request.
8. Any window the translator keeps after the session's end (dsxt's `until_free`) has STOP as its only control: no
   End session (there is no session left to end), its close button asks whether to stop the request.
9. Delete `sessionui.py`.

Check without a display: `Panel().view()` while a request runs and asks (dsxt's
`test_the_session_windows_dsxt_part`). With a display: see step 12's virtual display recipe; look at the window
during a request and after End session.

### Step 6. The network: `/mcp`, the browser panel, `http_util`

1. labt's `netpanel` serves `/mcp` (started by `Session`) and, if given a browser `panel` (`page()`,
   `view(query)`, `stop(request, body)`, `answer(request, yes, body)`), the panel for other computers through a
   one-time link. Its POST /answer and /stop pass the page's JSON as `body`, so the page sends the question's id
   (ls6t: `{"request", "yes", "seq"}`) and the panel's returned dict is the page's answer (show its `error`). `panel_access` (the
   MCP tool) becomes `sessions.panel_link(FAC)`. `view` gets the page's query string (`?have=<key>`: phnt's page
   tells the server which picture it already has, so the latest PNG is not sent again each second).
2. A translator's other servers (ls6t's `webpanel.py`, phnt's `webpanel.py`: the operator panel on 127.0.0.1 or
   over SSH) stay in the translator, rebuilt on `lab_translator.web`: `web.Handler` (headers, bounded JSON bodies,
   Host/Origin/key checks), `web.LocalServer`, `web.exclusive_bind`. `http_util` maps one to one (section 5.2, 6.2);
   delete it.
3. ls6t's `panel --web --network` (its operator panel served to the network by its own `netpanel.serve`): serve it
   through labt's `netpanel.make_server(..., panel=<the panel source>)` or keep it as a `web.Handler` server of its
   own on another port; either way delete `netpanel.py`.
4. `labt.tls` keeps the certificate: `ensure_cert(FAC.tls_dir(), tool)`. ls6t's names (`ls6t-cert.pem`) are labt's
   already; phnt's (`cert.pem`) need step 9.

### Step 7. The admin page

1. `cli.py`: `admin` → `adminpanel.main(FAC, ssh=a.ssh, port=a.port, open_browser=not a.no_browser,
   remote=<the remote command, if the translator's SSH form differs from "<tool> admin-feed">)`; `admin init` →
   `FAC.init(a.from_dir, make_cert=lambda d: tls.ensure_cert(d, tool))`; `admin-feed` →
   `adminpanel.feed(adminpanel.Local(FAC))`.
2. `winsetup.py`: its calls of `facility.init`, `save_policy`, `acl_plan`, `apply_acls` go to `FAC`.
3. Delete `adminpanel.py`. ls6t's "For users" section and phnt's admin's own row are in labt's page.

Check: `<tool> admin --no-browser` serves a page titled `<tool> admin`; `admin init` in a temporary
`<PREFIX>_FACILITY` succeeds from `profile.default()` (dsxt found a bug here: section 7).

### Step 8. Lifecycle: ending when the installer or the connection says so

1. phnt: `lifecycle.py` becomes dsxt's facade on `Lifecycle("phnt")` (Appendix A.3): the same function names.
2. ls6t has none yet, and gains both behaviours:
   - the installer writes `<install dir>\python\ls6t-exit` before replacing files (dsxt's and phnt's `.nsi` macro
     and `<tool>-end.ps1`), and every long-running ls6t process (the bridge, the session window, the MCP server,
     the panels) calls `LIFE.watch_exit(on_exit=<put the instrument back, then stop>)`;
   - the runner checks `LIFE.exit_requested(run_start)` between steps and treats it as STOP;
   - the MCP server in stdio mode calls `LIFE.watch_parents()` (it ends when the SSH connection that started it is
     gone: dsxt found four orphaned servers holding files pip had to replace).
3. Delete `lifecycle.py` from phnt once the facade is in.

### Step 9. Existing facility PCs: certificate, live files, permissions

Both instruments already run in facility mode. After the update, on each PC:

1. **phnt only, before anything else**: its self-made certificate is `cert.pem` / `key.pem` in `panel\tls`, the
   names labt keeps for a person's own certificate (one it never renews). `tls.adopt_self_made(folder, "phnt")`
   renames phnt's own to `phnt-cert.pem` / `phnt-key.pem`, so labt keeps it up to date and **its fingerprint stays**
   (users' clients pinned it). Call it in `init` and at session start, before `ensure_cert`.
2. Run `<tool> admin init` again, elevated: it is idempotent (nothing overwritten), copies the account's live files
   into `live\` (labt .17) and moves what labt keeps in other
   places: `session.json` and the live files into `live\` (ls6t kept them in the facility folder's root, writable by
   users), `panel\tls` to `tls\`, then sets the permissions again.
3. Check the fingerprint the session window shows against the one before the update.

### Step 10. labt-client replaces the translator's client; the translator releases its own

1. Facility users install labt-client once per computer, as labt's [USER_GUIDE.md](../../USER_GUIDE.md) says. Decided at
   the DSX (2026-12-09), in this order:
   - **The entry for any instrument is the default**, from **labt's** releases (`labt-client.mcpb`,
     `labt-client-setup.exe`, `install-labt-client.sh`). Most people use one instrument at a time. Chat apps read a
     server's tools when they start (Claude desktop ignores `list_changed`), so after pairing with another
     instrument than the app listed, the chat reaches its tools through labt-client's own `instrument_tools` and
     `call` until the app's next restart (2026.12.09.27; before, a restart: `pair` says so, `tools_through_call`,
     `note`). It keeps a pairing per instrument, so one chat uses several (2026.12.10.2: `call` and
     `instrument_tools` take `instrument`; tools by name go to the instrument whose tools the app listed). **A
     translator's tools may not be named `pair`,
     `check_connection`, `instrument_tools` or `call`**: they are labt-client's own.
   - **An entry per instrument**, from **the translator's own** releases (labt .26): `labt-client-<tool>.mcpb`,
     `labt-client-<tool>-setup.exe`, `install-labt-client-<tool>.sh`: its tools listed by name from the start, one
     pairing. An instrument's entry carries its tools (no restart) and refuses another
     instrument's session **before** sending the code (labt .14: the Phenom's extension was installed for the DSX and
     paired with it). Each is self-contained: its own program (`labt-client-<tool>[.exe]`, its own folder and
     uninstaller on Windows), so installing or removing one instrument never touches another's or labt's.
   - Each entry has its own token, pins and tools (`~/.labt-client/<name>`; `default` for the entry for any
     instrument). A computer that paired with `ls6t-client` or `phnt-client` keeps its pins (labt-client reads
     `~/.ls6t-client`, `~/.phnt-client` once).
2. **Build and release your own client** (labt .26), everything from the labt you pin:
   1. `client_tools/<tool>.json` in your repository (step 4.5), with its test.
   2. Optional: `python -m lab_translator.build_client init --tool <tool>` writes `installer/<tool>-client.nsi`
      (labt's Windows setup script, yours from then on: change its texts if you like). Without it, labt's template is
      used as is. Its first line names the template it came from; the build warns when your labt has a newer one.
   3. `Instrument(repo="https://github.com/<you>/<repo>")`: the session window names your releases for the
      per-instrument entry.
   4. Your release workflow (on your tags) calls labt's reusable workflow, which builds, tests on Linux, macOS and
      Windows (the program, the one-line installer into a test home, the Windows setup installed silently and
      removed) and attaches the files to your tag's release:

      ```yaml
        client:
          uses: feranick/lab_translator/.github/workflows/client.yml@<the labt tag you pin>
          permissions:
            contents: write
          with:
            tool: <tool>
            title: "<what people call it: 'Digital microscope (Olympus DSX1000)'>"
            keywords: "<a few words, comma-separated>"
            labt_install: <how your CI installs the labt you pin: dsxt's `python installer/labt.py install`>
      ```

      Keep `@<tag>` equal to your pin (they move together). By hand, the same:
      `python -m lab_translator.build_client --tool <tool> --tools client_tools/<tool>.json --title "..." --repo
      https://github.com/<you>/<repo> --version <your version> [--exe <target>] [--setup makensis --nsi ...]`.
   5. Check a release's files: `labt-client-<tool>.mcpb` lists `pair`, `check_connection` and your tools; on Windows
      the setup adds the entry `<tool>`.
3. Test the translator's old client against the new session before removing it. If it still pairs and calls tools,
   keep its installer for one release, the guides pointing at labt-client; if not, say so in the release notes and
   remove it at once.
4. Then delete `client.py`, `client_tools.json` (the old one, if not the step 4.5 file), `mcpb/`, the old
   `installer/<tool>-client.nsi` (if `init` did not write the new one there), `installer/install-<tool>-client.sh`,
   `installer/build_mcpb.py`, `installer/build_client_exe.py`, your old client jobs of the CI, and the `<tool> client`
   command (or make it print where labt-client is).
5. What configures the **admin's own** chat entry on a computer (ls6t's `clients.py`, phnt's `connect.py`: the SSH
   entry, `connect.txt`) is not the facility client: it stays in the translator.

### Step 11. Documents

USER_GUIDE: for facility users, point at labt's [USER_GUIDE.md](../../USER_GUIDE.md) for labt-client (which entry, every
chat app, pairing, the restart, several instruments, troubleshooting) and keep only what is the instrument's own:
what to have ready at the PC (the instrument's software open, the sample), what its studies are, its go-ahead
questions, its limits; do not repeat labt's text (it changes with labt). ADMIN_GUIDE (`admin init` again after the update,
the admin page, the firewall rule on the instrument's port), INSTALL (labt from its tag for developers), README
(status, labt's version), TESTING (the facility tests at the instrument, step 13), CHANGELOG (what moved, what each
user and admin notices, the labt version pinned), planning.md (the inventory of step 0, done).

### Step 12. Tests

1. **Delete** the tests of the machinery labt now owns: the policy check internals, effective limits arithmetic, the
   HTTP safeguards (`test_http_util`), the certificate and TLS server (`test_netpanel`), codes, the client and its
   installers (`test_client_install`, `test_mcpb`), the session's pairing internals. labt runs them on three OSes.
2. **Keep or write** the tests of the translator's use of labt, modelled on dsxt's `tests/test_facility.py`
   (Appendix A.4): the facility folder holds the profile and the lock; a user refused in the policy's words (no
   `limits.` and no `<tool> profile` in the text); the same request runs for an admin; a user's request keeps its
   limits and leaves a usage line with the translator's columns; the format shows the account's limits; admin-only
   actions refused to users; a session over HTTPS serving the translator's tools with the user's limits; the
   panel's view with a request and its question.
3. **Isolation**: `conftest.py` sets `<PREFIX>_FACILITY` to a temporary folder that does not exist and removes
   `<PREFIX>_ACCESS`, so a developer's own `%ProgramData%\<tool>` never leaks into a test (dsxt's `env` fixture).
4. **A virtual display** for the window (Linux): `xvfb-run -a python -m pytest tests/test_session*.py`. A Python
   with Tk is needed (`python3-tk` matches the system Python only). dsxt drove a whole session this way: start the
   window, start a request, end the session, see the request finish and the process stop, with screenshots through
   `PIL.ImageGrab.grab(xdisplay=...)`.
5. The **per-limit check**: for every `Limit`, a test that a study over it is refused. dsxt found two limits in its
   profile that nothing checked (section 7).

### Step 13. At the instrument

The facility tests of TESTING, as dsxt's L1-L8: `admin init` again (the fingerprint unchanged), the admin page,
a second account's session (the window, the line, the QR code), pairing from another computer with labt-client, a
refusal over a limit and for a kind not allowed, the admin's own SSH requests while a user's session runs, End
session during a request (the request finishes, the instrument put back), the usage page and CSV.

How dsxt's went (2026-12-09): `admin init`, the admin page, the session window, pairing with both labt-client
entries (the DSX's own and the one for any instrument, after one restart), End session during a series and the
usage page passed with the admin's own account; pairing after the wrong extension was replaced by the right one,
End session on the second try (the first time the small STOP window was pressed). What they found is in section 7
(the wrong extension, a stale objective in the instrument's files, two STOP windows, the usage counts). Run them in
this order, with the admin's account first (no second account needed until the refusals), and press only the
session window's buttons.

## 5. ls6t: the specifics

As of ls6t 2026.12.09.2 (read on 2026-12-09; check against the code when starting).

### 5.1 Its Instrument

```python
INSTRUMENT = Instrument(
    tool="ls6t", title="the Raman", prefix="LS6T",      # title: the words ls6t's refusals already use port=8643, version=__version__,
    home=config.home, facility_dir=config.facility_dir, profile=profile.load, profile_path=config.profile_path,
    limits=[Limit("laser_power_pct_max", "highest filter (laser power)", "%", "max_filter_pct"),
            Limit("acq_s_max", "longest exposure", "s", "max_exposure_s"),
            Limit("accumulations_max", "most accumulations", "", "max_accumulations", integer=True),
            Limit("map_points_max", "most points in a study", "", "max_points", integer=True),
            Limit("request_hours_max", "longest request", "h", "max_minutes", factor=60.0)],
    kinds=format.KINDS,                         # spectrum, map, series, calibration, alignment, guide, focus, ...
    default_kinds=("spectrum", "calibration"),  # its DEFAULTS["kinds"]
    live_names=("*.json", "*.jsonl", "bridge", ...),   # what changes while it runs: patterns (step 2.8)
    live_exclude=(...),                         # what matches but is not live (the profile is never live)
    tools=_LazyTools(), lock_holder=..., cancel=..., reach_check=...)
```

From its `LIMITS` (policy key → (profile path, factor)) and `LIMIT_TEXT`; the profile paths lose their `limits.`
prefix (`profile_key` is the key inside `profile["limits"]`). Whether `accumulations_max` and `map_points_max` are
whole numbers, and whether `laser_power_pct_max` caps a second profile limit (`lowers`), is for ls6t's chat to
confirm.

### 5.2 Names that change

| ls6t now | labt |
|---|---|
| `facility.SESSION` | `sessions.active()` |
| `facility.session()` (`session.json` in the facility root) | `sessions.Files(FAC).current()` (`live\session.json`) |
| `facility.NOT_ADMIN` | `lab_translator.facility.ASK` (the same words) |
| `facility.access`, `norm`, `current_user`, `for_request`, `effective`, `load_policy`, `apply_limits`, `record_usage` | `FAC.<same>` / module helpers (check the signatures: `load_policy(prof=None)`, `save_policy(pol, change, prof=None)`) |
| `facility.limits` | check what it returns; `FAC.instrument_max(prof)` or `FAC.effective(...)["limits"]` |
| `facility.init(from_dir)` | `FAC.init(from_dir, make_cert=lambda d: tls.ensure_cert(d, "ls6t"))` |
| `facility.LIMITS`, `LIMIT_TEXT`, `DEFAULTS`, `USER_KEYS`, `POLICY_VERSION` | the `Limit` list, `default_kinds`; labt's `USER_KEYS`, `VERSION` (the same keys) |
| `http_util as HU` (in `webpanel.py`) | `lab_translator.web` |
| `netpanel.DEFAULT_PORT` | `INSTRUMENT.port` |
| `netpanel.access()` | `lab_translator.sessions.panel_link(FAC)` |
| `adminpanel.serve(LocalAdmin(), ...)`, `RemoteAdmin(ssh, cmd)`, `_can_view()` | `adminpanel.main(FAC, ssh=..., port=..., open_browser=..., remote=cmd)` (labt checks who may view) |
| `sessionui.main(port, network_host)` | `sessionui.main(lambda: Session(FAC, port, network_host), Panel())` |
| `sessions.run_console(port, network_host)` | `sessions.run_console(FAC, port, network_host, Panel())` |
| `client.main(args)` (`ls6t client`) | labt-client |

### 5.3 Call sites (2026-12-09)

`api.py` (`facility.access` 5x, `for_request` 2x, `NOT_ADMIN` 7x, `norm`, `current_user`, `load_policy`,
`effective`, `limits`, `record_usage`, `SESSION`), `runner_core.py` (`apply_limits` at the run's start, usage at the
end, `session()` and `read_usage` around the session's line), `profile.py` (`access`), `winsetup.py` (`apply_acls`,
`clients`), `cli.py` (`admin`, `session`, `client`, `admin-feed`, `panel-code`, `panel --web --network`),
`mcp_server.py` (`netpanel`), `webpanel.py` (`http_util`).

### 5.4 Also

- No lifecycle yet: step 8 adds it (and the installer's exit file).
- `status_ui._tcl_env()` before Tk (step 5).
- Its session files in the facility root move to `live\` with `admin init` (step 9): its users had write access to
  the facility root's session files before.
- Its operator panel to the network (`panel --web --network`, port 8643, with `netpanel.serve(PN.LocalSource())`):
  the same port as the session's. Decide whether the session's server carries it (labt's `panel=`) or it stays
  separate (step 6).
- Tests to replace: parts of `test_facility.py`, `test_session.py`, `test_netpanel.py`, `test_http_util.py`,
  `test_client_install.py`, `test_mcpb.py`; keep `test_webpanel.py` on `labt.web`.

## 6. phnt: the specifics

As of phnt 2026.12.09.6.

### 6.1 Its Instrument

```python
INSTRUMENT = Instrument(
    tool="phnt", title="the Phenom", prefix="PHNT",    # its refusals' words ("... to run the Phenom through phnt") port=8773, version=__version__,
    home=config.home, facility_dir=config.facility_dir, profile=profile.load, profile_path=config.profile_path,
    limits=[Limit("kv_max", "highest kV", "kV", "kv_max", lowers=("kv_max_sensitive",)),
            Limit("spot_max", "largest spot", "", "spot_max", lowers=("spot_max_sensitive",)),
            Limit("frames_max", "most frames", "", "frames_max", integer=True),
            Limit("image_s_max", "longest image", "s", "image_s_max"),
            Limit("eds_live_s_max", "longest EDS spectrum", "s", "eds_live_s_max"),
            Limit("eds_points_max", "most EDS spectra", "", "eds_points_max", integer=True),
            Limit("montage_tiles_max", "most montage tiles", "", "montage_tiles_max", integer=True),
            Limit("series_count_max", "most images in a series", "", "series_count_max", integer=True),
            Limit("max_move_mm", "longest move from home", "mm", "max_move_mm"),
            Limit("study_minutes_max", "longest study", "min", "study_minutes_max"),
            Limit("request_hours_max", "longest request", "h", "request_minutes_max", factor=60.0)],
    kinds=("image", "navcam", "move", "focus", "montage", "series", "calibration", "particles", "eds_point",
           "eds_grid", "survey", "select", "wake"),
    default_kinds=("navcam", "image", "move", "focus"),
    usage_columns=("beam_on_s",),
    live_names=(..., "point_times.json"),   # its LIVE_NAMES, point_times.json among them
    init_skip=("survey.json",),             # with labt's own INIT_SKIP
    kind_errors=...,                        # if a study inside a survey has its own kind rule
    tools=_LazyTools(), lock_holder=..., cancel=..., reach_check=...)
```

From its `LIMITS`, `LIMIT_LABELS` and `INT_LIMITS`; the sensitive-sample special cases are `lowers`: `kv_max`
lowers `kv_max_sensitive` and `spot_max` lowers `spot_max_sensitive`. Corrected from phnt's chat (2026-12-09): the
title stays "the Phenom", the spot's sensitive twin, and `point_times.json` among the live files.

### 6.2 Names that change

| phnt now | labt |
|---|---|
| `sessions.ACTIVE` | `sessions.active()` |
| `facility.ASK`, `norm`, `current_user` | `lab_translator.facility.ASK`, `norm`, `current_user` |
| `facility.access`, `is_user`, `for_request`, `status`, `policy_for_request`, `apply_limits`, `record_usage`, `request_usage`, `load_policy`, `save_policy`, `acl_plan`, `apply_acls`, `init` | `FAC.<same>` (phnt's are the ones labt took most from) |
| `facility.LIMITS`, `LIMIT_LABELS`, `INT_LIMITS`, `KINDS`, `DEFAULTS` | the `Limit` list, `kinds`, `default_kinds` |
| `netpanel.PORT` | `INSTRUMENT.port` |
| `netpanel.access()` (`panel-code`, `panel_access`) | `lab_translator.sessions.panel_link(FAC)` |
| `http_util` (in `webpanel.py`) | `lab_translator.web` |
| `adminpanel.main(ssh, port, open_browser, remote)` | `adminpanel.main(FAC, ssh, port, open_browser, remote)` |
| `sessionui.main(port, network_host)`, `sessions.run_console(port, network_host)` | step 5 |
| `lifecycle.*` | `Lifecycle("phnt")` (step 8) |
| its self-made `cert.pem` | `tls.adopt_self_made(folder, "phnt")` (step 9) |

### 6.3 Call sites (2026-12-09)

`api.py` (`for_request` 2x, `status`, `ASK`, `norm` 4x, `current_user`, `access`, `is_user`,
`policy_for_request`, `sessions.ACTIVE` in `run_studies` and the survey start), `runner.py` (`apply_limits`, usage
at the end, `sessions`, `lifecycle`), `runner_lock.py` (usage, `current_user`), `survey.py` (`norm`,
`current_user`), `profile.py` (`is_user`, `ASK`), `winsetup.py` (`init`, `load_policy`, `save_policy`, `norm`,
`current_user`, `acl_plan`, `apply_acls`), `cli.py` (`admin`, `session`, `admin-feed`, `connect`, `panel-code`),
`mcp_server.py` (`netpanel`, `lifecycle`), `panel.py` (`sessions`, `lifecycle`), `webpanel.py` (`http_util`,
`lifecycle`, `netpanel`).

### 6.4 Also

- 19 session wrappers to audit (step 4), with `survey` on `run_studies`, `get_image`'s image and text, the newest
  request by default, `overlay`, `element_colors`, `holder_map`, the survey tools.
- `beam_on_s` stays a usage column: the runner puts it in its request's usage line; labt sums it into the session's.
- Tests to replace: the facility, session, netpanel, http_util and client tests; keep the panel tests on `labt.web`.

## 7. Pitfalls found in dsxt

| Found | What to do |
|---|---|
| `policy_for_request(prof)` given the **account's** profile (limits already lowered): the policy's top limits are above it, the policy "invalid", and the request kept no policy | call `FAC.policy_for_request()` (the full profile) |
| `admin init` refused the first policy when a profile limit was 0 ("a positive number") | fixed in labt .11: 0 is valid. Pin .11 or later |
| two profile limits (`images_max`, `request_minutes_max`) were never checked by validation: a policy cap on them would have done nothing | a test per `Limit`: a study over it is refused |
| the lock and the request recorded `getpass.getuser()` (`nicola`) while labt compares `current_user()` (`PC\nicola`): a session would not see its own account's running request | `current_user()` everywhere an account is recorded |
| importing `facility` imported the MCP SDK (the tools, the instructions) | lazy tools; instructions set when a session starts |
| labt has no top-level exports | `from lab_translator.facility import Facility`, `from lab_translator.instrument import Instrument, Limit` |
| tests on a PC with a real facility folder would have used it | `<PREFIX>_FACILITY` to a temporary path in `conftest.py` |
| the window's refresh fired after the window was destroyed; the line stayed after the end | fixed in labt .11 |
| macOS GitHub runners: looking up the PC's own name took seconds per call; the tests ran to the time limit | fixed in labt .8 (names cached, lookups bounded). Also: macOS arm64 runners can be unavailable for a while ("not acquired by Runner"): re-run the job |
| labt's release page fills only when every job passes, macOS included | the translator's installer does not wait for it: it builds labt from the tag |
| the workflow file was copied in after the commit | the chat cannot write `.github/workflows`: hand the file over first, then the commit command |
| two STOP windows during a session (the translator's per-request STOP window beside the session window): the wrong one pressed | no translator windows while a session window is open (step 5.7) |
| a stopped request's usage line counted 0 images though it saved one | count the captures that wrote a file (step 3.4) |
| a session's usage line missed the images of a request that ended after the session | the request line carries the session id (step 3.4); the request's own line is right |
| a `.dsx` file recorded the objective twice, the first stale after an objective swap (as its stage position) | read the last record of a field written more than once, and prefer what the instrument's software shows live; an instrument's own files can carry stale copies (check yours) |
| the Phenom's labt-client extension installed for the DSX: it paired, and the chat showed the Phenom's tools | fixed in labt .14 (refused before the code is sent); labt's USER_GUIDE says which entry to install |
| `admin init` dropped an account's live files (copied nowhere: skipped for the root, moved into `live\` only from the root); ls6t's learned corrections would have been lost (found by ls6t's chat at step 0) | fixed in labt .17: copied into `live\`; `live_names` may be patterns |
| a record of a process judged by its pid alone: after a log-off Windows gave the pid to another process, and the record looked alive (the Phenom, 2026-12-10: the next session refused; dsxt's lock had the same weakness) | record `pid_started`, test with `procs.record_alive` (step 2.3); labt's own records since 2026.12.10.3, dsxt's lock since 2026.12.10.2 |
| a session's tool waiting longer than labt-client (70 s) | cap waits at `sessions.TOOL_WAIT_S` in a session (step 4.6) |

## 8. What each translator gains

| | ls6t | phnt |
|---|---|---|
| A refusal's account name used as a regular-expression replacement (`\a` in `DOMAIN\user`) | | fixed |
| A self-made certificate named like a person's own, never renewed or checked for the PC's names | | fixed (`adopt_self_made`) |
| Session files in the facility root, writable by users | fixed (`live\`) | |
| Admin's end of a session written into `session.json` and lost | fixed (`session_end.json`) | |
| Session ids (two sessions in one ms told apart) | new | |
| A failed policy read cached (every user refused until the file changed) | | fixed earlier, kept |
| JSON read while Windows replaces the file taken for a missing file (a second session started) | fixed | fixed |
| Two threads writing one JSON file with the same temporary name | fixed | fixed |
| Name lookups of the PC on every status and line (seconds each on some systems) | fixed | fixed |
| One client for every instrument: the entry for any instrument by default, one per instrument for several at once; pins kept; another instrument's session refused before the code is sent; the restart said when needed | new | new |
| labt's user guide for facility users (USER_GUIDE.md) | new | new |
| The window: Always on top (kept), the line never cut, QR code, the translator's version beside labt's, the line cleared after the end | new | new |
| The admin page: "For users" (ls6t's), the admin's own row (phnt's), every admin listed, an account's own caps | from phnt | from ls6t |
| Limits of 0 | new | new |
| The installer's exit request and the end with the SSH connection | new | from dsxt |
| Session wrappers: a new tool written once | yes | yes |
| Tests of the machinery on Linux, macOS and Windows, in labt | yes | yes |

## 9. Done when

- The translator's own `facility.py` is the `Instrument`, `FAC` and (optionally) its facade; `sessions.py`,
  `sessionui.py`, `netpanel.py`, `adminpanel.py`, `http_util.py`, the facility client and (phnt) `lifecycle.py` are
  gone.
- `pyproject.toml` pins labt; the installer and CI build it from its tag; `<tool> status` shows labt's version.
- The whole suite passes, including the translator's facility tests (step 12) and a session over HTTPS serving the
  MCP server's tools.
- `client_tools/<tool>.json` in the translator's repository matches what the session lists (its test), and the
  translator's release carries its own labt-client (`labt-client-<tool>.mcpb`, `-setup.exe`, `install-...sh`) from
  labt's reusable workflow.
- At the instrument: step 13 passed, the certificate's fingerprint unchanged, `admin init` run again.
- The CHANGELOG names the labt version and what moved; the guides point facility users at labt-client.

## 10. Your own client (labt .26): what each translator does now

Until labt .24, labt built every instrument's client: it kept each translator's tool list
(`lab_translator/client_tools/<tool>.json`, sent to labt's chat), and its release made `labt-client-<tool>.mcpb` and
a Windows setup with a tick box per instrument. That does not scale: anyone building a translator on labt would need
labt to change. From labt .26 **labt releases only the entry for any instrument** and **each translator releases its
own**, built from its own repository by labt's builder (`lab_translator.build_client`) and labt's reusable workflow
(`.github/workflows/client.yml`). Nothing of a translator lives in labt any more. dsxt moved in 2026.12.09.23 (the
reference: its `client_tools/dsxt.json`, `tests/test_client_tools.py`, the `client` job of
`.github/workflows/installer.yml`, `Instrument(repo=...)`).

What changes for facility users: nothing for the entry for any instrument (labt's release, as before). The entry for
one instrument now comes from that instrument's releases, as a self-contained package: `labt-client-<tool>.mcpb`, or
`labt-client-<tool>-setup.exe` (its own program `labt-client-<tool>.exe`, its own folder and uninstaller), or
`install-labt-client-<tool>.sh`. Each carries its own copy of the program on purpose: most people install only the
entry for any instrument; those who use several instruments at once install only the instruments they need. A
computer that installed labt's older setup with an instrument ticked keeps working; installing the instrument's own
setup replaces that entry (same name), and removing labt's setup later leaves it (labt's uninstaller removes only the
entries that still run labt's program).

### 10.1 Every translator (ls6t, phnt, and any new one)

1. **Pin labt 2026.12.09.26 or later** (pyproject, the installer's pin). The reusable workflow's `@<tag>` (step 4
   below) is the same tag: move them together.
2. **Your tool list in your repository**: `python -m lab_translator.build_client tools --instrument
   <pkg>.<module>:INSTRUMENT --out client_tools/<tool>.json`, committed, with the test of step 4.5
   (`build_client.stale_tools`). The file labt keeps for you today is a copy of an older list: do not copy it back,
   make it.
3. **`Instrument(repo="https://github.com/<you>/<repo>")`**: the session window then names your releases for the
   per-instrument entry (labt's releases for the entry for any instrument).
4. **The `client` job in your release workflow** (step 10, item 2.4: `uses: feranick/lab_translator/.github/workflows/
   client.yml@<tag>` with `tool`, `title`, `keywords`, `labt_install`; the job needs `permissions: contents: write`).
   Workflow files are Nicola's to commit: hand him the changed file.
5. Optional: `python -m lab_translator.build_client init --tool <tool>` for your own `installer/<tool>-client.nsi`
   (labt's template otherwise).
6. **Retire your old client** (step 10, items 3-4): its installer, extension, build scripts and CI jobs. The admin's own SSH
   entry stays (step 10, item 5).
7. **Your USER_GUIDE**: the entry for any instrument from labt's releases (link labt's USER_GUIDE.md), the entry for
   your instrument from your releases (`labt-client-<tool>.mcpb`, `-setup.exe`, `install-labt-client-<tool>.sh`).
8. **Tell labt's chat** (through Nicola) when your first release with its own client is out: labt then stops building
   yours and deletes its copy of your tool list (done for phnt in labt 2026.12.10.1 and ls6t in 2026.12.10.5: labt
   now builds only the entry for any instrument, and a new translator's client is its own from the start).
9. Check a release: the `.mcpb` lists `pair`, `check_connection` and your tools; on Windows the setup puts
   `labt-client-<tool>.exe` in `%LOCALAPPDATA%\Programs\labt-client-<tool>` and adds the entry `<tool>` (the
   workflow's own test does this on every tag).

### 10.2 ls6t

- Done: ls6t releases its own client; labt stopped building it and deleted its copy of ls6t's list in 2026.12.10.5.
  Its list is ls6t's `client_tools/ls6t.json`, made from `INSTRUMENT.tools` (section 10.1, item 2): ls6t's wrapper
  (the session waits, the facility notes) is what it lists.
- `title`: "Raman (HORIBA XploRA Plus)"; keywords "raman,spectroscopy,horiba".
- labt .24 also passes the page's body to the panel's `answer(request, yes, body)` and `stop(request, body)`, and the
  window passes the request it showed: drop the `request#seq` workaround (feedback item 8), have the page send
  `{"request", "yes", "seq"}`, keep `seq` in `view()["request"]`, and return `{"ok": False, "error": ...}` for a stale
  click (step 5.3, 6.1).
- Its old client (`ls6t-client`, `installer/install-ls6t-client.sh`, its extension): step 10, item 3 decides. It
  still pairs with labt's session (ls6t's test), so its installer stays for **one more release**, the guides already
  pointing at labt-client, and goes in the release after (with that test); had it stopped pairing, it would go at
  once. Computers that paired with it keep their pins.

### 10.3 phnt

- Done: phnt releases its own client; labt stopped building it and deleted its copy of phnt's list in 2026.12.10.1.
  Its list is phnt's `client_tools/phnt.json` (section 10.1, item 2).
- `title`: "SEM (Thermo Phenom XL)"; keywords "sem,electron microscopy,phenom".
- A second entry for the same kind of instrument (phnt's `--instance`, e.g. `phnt-pure`): `labt-client-phnt
  install --name phnt-pure`, or the one-line installer with `--name phnt-pure`: it runs phnt's program with that
  entry's own folder, and pairs only with phnt sessions.
- Its own client release (`phnt-client`, `installer/build_mcpb.py`, `build_client_exe.py`, `phnt-client.nsi`, the
  client jobs) is replaced by the `client` job; its pins are kept by labt-client (`~/.phnt-client` read once).
- Optional (labt .24): the panel's `answer`/`stop` take the page's body, so a click can be checked against the
  question it was for (as ls6t does); the two-argument forms keep working.

### 10.4 A new translator

Start from the translator template (section 12): its project already has the `Instrument`, `FAC`, the session's
tools, `client_tools/<tool>.json` and the release's `client` job, so its client exists as soon as its first tag runs.
Choose a tool name that no other translator uses (it names the entry, the program and the folder); labt-client
refuses a session of another tool before sending the code, so a clash is caught, but users would see two entries of
one name.

## 11. labt's request machinery (2026.12.10.6)

Compared on 2026-12-10 (planning.md, section 11), ls6t, phnt and dsxt each had their own copy of the same parts:
starting the runner (the same 22 lines in all three), the Windows setup's helpers (identical functions), and, in
three designs for one job, the instrument lock, the request folder with STOP, and the go-ahead. labt has them now.
**Adopting them is optional and at each translator's pace**: nothing a translator uses changed, and its own copies
keep working. Each adoption deletes a copy and the races it had to fix by itself. dsxt adopts first, as the reference;
labt's translator template (next) is built on them.

### 11.1 The parts

1. **Starting the runner**: `procs.spawn_detached([sys.executable, "-m", "<pkg>.cli", "run-request", folder],
   folder, pythonpath=<the package's parent>)`: its own process, stdout and stderr to `runner.log`, outside the chat
   app's job on Windows when allowed (else inside it, without a window). Returns how, in words (`run_studies` says
   it).
2. **The Windows setup's helpers** (`winsetup`): `Log(logfile)` (printed, written, warnings collected),
   `check_imports(modules, log, also=["<pkg>.mcp_server"])`, `add_to_path(install / "bin", machine=..., log=log)`,
   `remove_from_path`, `exit_code(ok, log)` (0, 1, 2 with warnings: the NSIS installer asks to read them). The
   instrument's own steps stay the translator's.
3. **The instrument lock** (`lock.InstrumentLock(path)`): an operating-system lock on `<path>.lock` (filelock, a
   labt dependency now), held until `release`, freed by the system when the process ends however it ends (a log-off,
   a crash), and the record `<path>` saying who holds it (request, user, since, pid and its start time). Whoever
   gets the operating-system lock owns the instrument, so a record its process left behind is never a holder, whatever
   its pid. `take(request)` refuses at once when busy (phnt's and dsxt's way); `take(request, wait_s=...,
   while_waiting=queued)` waits for it, calling `queued(holder)` between tries (ls6t's queue; raise from it to give up
   on a STOP). `holder()` is the facility's `lock_holder`. On a facility PC put it in `live\` (every account writes
   there).
4. **The request folder** (`requests`): `RequestStore(out_dir, tool, version)` makes and finds
   `run_<YYYYmmdd_HHMMSS_mmm>_<hex>/` (sorted by time to the millisecond), with `request.json`, `studies.json`,
   `state.json` (the runner's only), a folder per study with its `result.json`, `runner.json` (the runner's
   heartbeat: `heartbeat(f)` every few seconds; `runner_alive(f)` by its pid, start time and age), and `cancel.json`
   (**STOP**: `cancel(f, by)` from anyone, `cancelled(f)` checked by the runner between steps; stopping the instrument
   at once stays the translator's). What a result holds is the translator's.
5. **The go-ahead** (`goahead`): `ask(f, text, wait_s, show=open_window)` writes `question.json` with an id, waits
   for `answer.json` naming that id, a STOP (`cancel.json`, or `stopped(f)`), or the time; it returns `yes`, `no`,
   `none` or `stopped` with where it was answered. `answer(f, question_id, said, by)` is what the window, the panel,
   `<tool> confirm` and the chat's `confirm` call: an answer for a question that is no longer the one waiting is
   refused (the windows and pages poll about once a second). `chat_refusal(chat_answers, owner, me, facility)`: the
   chat answers only when the instrument allows it, and on a facility PC only its own account's request. What to ask,
   and when, stays the translator's: the question names what will move or open, and how far.

### 11.2 What each translator would replace

| Translator | Its own | labt's |
|---|---|---|
| ls6t | `api._spawn`; `winsetup`'s PATH, `Log`, `check`; `runner_core`'s lock (`_acquire_lock`, `_release_lock`, `lock_alive`, `holder_alive`, the queue); `cancel`, `runner.json`; `waiting.json` and the panel's answer | `spawn_detached`; `winsetup`; `InstrumentLock(..., wait_s, while_waiting)`. **Kept by decision (2026-12-10, 11.4):** its request folder's names and its go-ahead |
| phnt | `api._spawn`; `winsetup`'s helpers; `runner_lock` (`take_lock`, `release_lock`, `lock_holder`: its holder record's pid trusted after taking the operating-system lock, the reused-pid gap of 10 Dec), `write_stop`; `answer.json` and the numbered question | the same |
| dsxt | `runner.spawn`; `winsetup`'s helpers; `lock.py`; `requests.py`; `goahead.py`'s protocol (its question's words stay) | **done** in dsxt 2026.12.10.3-.5 (section 11.3), tested at the DSX on 2026-12-10 |

Adopt one part at a time, each with the translator's tests passing, and keep the record names a translator's tools
already show (`state.json`, `result.json`) or say in the CHANGELOG what changed. A request folder made by the old code
still reads: keep reading the old names until no such request remains.

### 11.3 How dsxt adopted them (the reference, 2026-12-10)

dsxt 2026.12.10.3 took all five parts in one release (254 lines fewer), .4 and .5 fixed what the first run showed.
The way that worked: **keep the translator's own module names as thin layers over labt's**, so no caller changes,
then let the translator's whole test suite say what changed in meaning. Step by step:

1. **Pin labt 2026.12.10.6 or later** (pyproject, the installer's pin, the release workflow's `client.yml@<tag>`:
   all three the same tag). `filelock` comes with labt; the installer bundles it like any dependency.
2. **The runner's start**: the translator's own spawn function keeps its name and becomes one call:

   ```python
   def spawn(folder: Path) -> str:
       from lab_translator import procs
       return procs.spawn_detached([sys.executable, "-m", "<pkg>.cli", "run-request", str(folder)], folder,
                                   pythonpath=Path(__file__).resolve().parents[1])
   ```

   (and `import subprocess` goes if nothing else uses it).
3. **The lock**: the translator's lock module keeps its functions (dsxt's `path`, `holder`, `alive`, `acquire`,
   `release`, `pid_alive`) over one `InstrumentLock(path())`:

   ```python
   def _lock(): return InstrumentLock(path())
   def holder() -> dict: return _lock().holder() or {}           # only a holder now
   def alive(h) -> bool: return bool(h and h.get("request"))       # kept for its callers
   def acquire(request):                                           # (True, record) or (False, holder)
       busy = _lock().take(request)
       return (True, _lock().record()) if busy is None else (False, busy)
   def release(request): return _lock().release(request)
   ```

   Keep the record's file name and place (dsxt: `lock.json` in the home folder, in `live\` on a facility PC); the
   operating-system lock is `<name>.lock` beside it. **Add it to the facility's live files** (`live_names`) and to
   `init_skip`: dsxt lists `lock.json`, `lock.json.lock` and the sim's two. A lock waiting for its turn (ls6t) is
   `take(request, wait_s=..., while_waiting=...)` (section 11.4).
4. **The request folder**: the translator's requests module keeps its names, over one `RequestStore` and labt's
   per-folder functions (re-exported as they are):

   ```python
   from lab_translator.requests import (FINISHED, cancel, cancelled, request, result, set_state, state, studies,
                                        write_result, heartbeat, runner_alive)
   STORE = RequestStore(config.out_dir, tool="<tool>", version=__version__)
   def find(r): return STORE.find(r)
   def create(studies, order, by, policy=None, access="single", session=None):
       return STORE.create(studies, order, by, policy=policy, access=access, session=session,
                           extra={"mode": config.mode()})
   def recent(n=10): return STORE.recent(n)
   ```

   New folders are `run_<YYYYmmdd_HHMMSS_mmm>_<hex>` (to the millisecond); older ones are still found by id, by
   folder name and by path. Where the translator's records have other names (phnt's `results.json`, ls6t's `cancel`
   file), read the old names too until no such request remains.
5. **The go-ahead**: the translator keeps what is asked and when (dsxt's `moves_z`, `needed`, `question_text`,
   `what_moves`) and its names for where an answer came from; the protocol is labt's:

   ```python
   from lab_translator import goahead as _G
   WHERE = {"window": "the window at the PC", "cli": "<tool> confirm", "chat": "the chat (confirm)"}
   def pending(f): return _G.pending(f)
   def answer(f, question_id, said, where): return _G.answer(f, question_id, said, WHERE.get(where, where))
   def ask(f, text, wait_s, show_window=None, poll=0.2):
       a = _G.ask(f, text, wait_s, show=show_window, poll_s=poll)
       a["window"] = a.pop("shown", None) or {"shown": False}       # the translator's result keeps its key
       return a
   ```

   The chat's `confirm` keeps its two rules (the instrument's setting; on a facility PC, the request's own account):
   dsxt kept its own words for them; `goahead.chat_refusal` gives the same decision for a translator without them.
6. **The setup**: the translator's `winsetup` imports `Log`, `add_to_path`, `remove_from_path`, `check_imports`
   (and `path_add`, `path_remove` for its tests) from labt and deletes its copies; its own steps stay. **Keep every
   line the installer's test looks for in install.log**: dsxt's CI looks for "the MCP server loads", labt's
   `check_imports(..., also=[...])` logs "<module> loads" instead, and dsxt 2026.12.10.3's Windows job failed on it
   though the server loaded. dsxt's `check` now calls `check_imports` for the packages, then imports its MCP server
   and logs its own line; a test checks that line.
7. **The tests**: the whole suite, then read every failure as a change of meaning before changing the test. dsxt
   had one: a lock record with this process's pid and a plausible start time used to count as a holder; with labt's
   lock only a process holding the operating-system lock is one, so the test now says that such a record is no
   holder.
8. **At the instrument** (the parts are new code there, and Windows' own locking cannot be tested elsewhere), each
   through a paired facility session and once through the admin's own entry (single mode: the translator's own
   window and its home folder's lock):
   - a request whose go-ahead a person answers Yes at the PC: answered there, never from the chat, the request
     finished, `jobs` then shows no holder;
   - a request stopped with STOP at the PC: `stopped`, where from, the partial results counted, no holder after;
   - a facility session with one measurement, then the facility tests (dsxt: L1-L4).
   dsxt passed the three through a session on 2026-12-10. The same run found an older bug of dsxt's own (a field of
   its image files read from its first record, a stale 0: fixed in .5): a first run at the instrument after such a
   change is worth reading closely.

### 11.4 Notes for ls6t and phnt

**ls6t.**
- Its queue: `_acquire_lock`'s loop becomes `take(folder, wait_s=<the request's time limit>, poll_s=2,
  while_waiting=queued)`, with `queued(holder)` writing the queued state ("the instrument is busy with ...") and
  raising its `Stop` when the request is cancelled or ended for an update, as the loop did.
- Its direct actions (`instrument set`, `shutter_verify`, `laser_on`) took the lock with an `action` instead of a
  request: `take("action:<name>", extra={"action": "<name>"})` and `release` after; the operating-system lock makes
  `ACTION_LOCK_MAX_S` and judging an action by its age unnecessary.
- Its `holder_alive` (the runner's heartbeat in `runner.json`) is `requests.runner_alive(folder)`: the same file name,
  now with the pid's start time.
- Its records: `cancel` (a file) and `waiting.json` become `cancel.json` and `question.json`/`answer.json`; read the
  old names while older requests remain.

**ls6t decided (2026-12-10; its planning.md says why) not to adopt two parts:**
- **The request folder** (`requests`): its names (`<study>/<study>.json`, the `cancel` file) are read by every tool,
  the panels, reanalysis, the bench and its 166 procedure tests; labt's names (`result.json`, `cancel.json`) would
  rename them with nothing a user would notice. A cost of change, not an instrument's reason: right for ls6t now; a
  new translator takes labt's.
- **The go-ahead** (`goahead`): ls6t's question is asked by its bridge inside LabSpec, where the operator answers it;
  labt's is a question in the request folder that Python waits on, and adopting it would move the question out of
  LabSpec. An instrument's reason: the question belongs where the operator works. The rules still apply, and ls6t
  keeps them: the answer names the question still waiting (its `seq`), the chat answers only when the instrument
  allows it and only the person's own answer. One rule to check (dsxt 2026.12.10.1): on a facility PC a chat answers
  only its own account's request. ls6t's `confirm` checks that the request holds the instrument, not whose it is;
  `goahead.chat_refusal(chat_answers, owner, current_user(), facility)` is a plain function, usable without the rest
  of the protocol (or ls6t confirms that another account's request cannot be named from a user's chat).

**phnt.**
- Its `runner_lock.take_lock`, `release_lock` and `lock_holder` are `InstrumentLock` (phnt's own design: an
  operating-system lock and a record). Adopting it also closes phnt's reused-pid gap: `lock_holder` trusted the
  record's pid after taking the operating-system lock; labt's never does.
- Its `write_stop` (a `stop` file for any request, read by the watchdog every 0.5 s) can stay as the instrument's
  immediate stop, with `requests.cancel(folder, by)` as the request's record of it.
- Its numbered question and `answer.json` are labt's `goahead` with the question's id (the same protocol).
- `results.json` and `partial_results.json` are phnt's own: keep them, or write them through `write_result` per study.

## 12. A new translator: the template (labt 2026.12.10.8)

The sections above move an existing translator onto labt. A new instrument does not repeat them: it starts from
labt's translator template, which holds what every translator has (the project's shape) wired to labt (the facility
layer and the request machinery), and runs end to end on a simulated instrument as generated.

```
pip install copier
copier copy --vcs-ref 2026.12.10.8 https://github.com/feranick/lab_translator.git ~/Software/<package>
cd ~/Software/<package> && python installer/labt.py install && pip install -e ".[mcp,test]" && pytest -q tests
```

The questions: the tool name, what people call the instrument ("the DSX"), its own name, the package
(`<tool>_translator`), the environment variables' prefix, the session's port, the repository, the author, the labt
it pins (this one), its first version (YYYY.MM.DD.N).

**What a generated project holds.** `config` (the `<PREFIX>_*` settings and folders), `profile` (the instrument's
limits, `reviewed`, the go-ahead's settings), `instrument` (the verbs, and a simulator behind them), `studies` (the
kinds, their checks with the fix in every error, estimates, the go-ahead's question), `facility` (the `Instrument`
and `FAC`, lazy tools, the lock holder, `other_session`), `runner` (labt's lock, the go-ahead, STOP between and
inside studies, the heartbeat, the set-up put back, the usage line; started with `procs.spawn_detached`), `api` and
`mcp_server` (study_format, validate_studies, instrument, run_studies, study_status, confirm, cancel, jobs; the
facility's rules; `wait_cap`), `cli`, `facility_session` (the panel of labt's session window), `winsetup` (labt's
helpers), `client_tools/<tool>.json`, `installer/labt.py`, the tests (12: validation, a request, the go-ahead yes
and no and from the chat only when allowed, STOP, one request at a time, the detached runner, the command line, a
user's allowed kinds and caps, the facility's lock, a paired session over HTTPS, the client's tool list), the
workflows (the tests on Linux and Windows; the release's `client` job on labt's `client.yml@<tag>`), `README`,
`CHANGELOG`, `planning`, and `GUIDE.md`.

**What is left to the instrument**, each place marked `TEMPLATE:`: the control surface behind `instrument.py`, the
study kinds (`studies.py`, `runner.KIND_RUNNERS`), the profile's limits and the `Limit`s an admin may lower, the MCP
instructions, the installer of the instrument PC. `GUIDE.md` says how ls6t, phnt and dsxt each did these, and what
they learned (control surface in order: an SDK, the software's scripting, its user interface; read back; safety and
the go-ahead; STOP; phases at the instrument; the pitfalls of section 7).

**Kept in step.** labt's `tests/test_template.py` generates a project at every labt release and runs its tests
against that labt, and checks that `copier.yml` pins it: the template cannot fall behind labt. A project brings the
template's later changes with `copier update`; it moves its labt pin and its `client.yml@` tag together.

**The existing translators** do not regenerate: they keep their shape and adopt labt's parts (sections 10 and 11).
The template is their common shape written down; where one of them differs from it without a reason of its
instrument, the template's way is the one to converge on, when the change is worth its cost (ls6t's request folder,
11.4). A go-ahead asked inside the instrument's own software (ls6t: LabSpec) is a reason of the instrument: the
guide names it as a design of its own.

---

## Appendix A: dsxt's code (the reference)

dsxt 2026.12.09.21, labt 2026.12.09.15. The full files are in olympusDSX10_translator.

### A.1 `dsx_translator/facility.py`: the description

```python
from lab_translator.facility import Facility
from lab_translator.instrument import Instrument, Limit

from . import __version__, config, profile

KINDS = ("image", "focus", "series", "calibration", "measure", "efi")
DEFAULT_KINDS = ("image", "series", "measure")          # no Z moves until an admin allows focus and efi

LIMITS = [
    Limit("study_minutes_max", "longest study", "min", "study_minutes_max"),
    Limit("request_minutes_max", "longest request", "min", "request_minutes_max"),
    Limit("images_max", "most images in a request", "", "images_max", integer=True),
    Limit("z_travel_um", "farthest Z move from the operator's focus (autofocus, 3D)", "um", "z_travel_um"),
]


def _holder() -> dict | None:
    from . import lock
    h = lock.holder() or {}
    if not h.get("request") or not lock.alive(h):         # its pid AND start time: procs.record_alive (step 2.3)
        return None
    return {"request": h["request"], "user": h.get("user"), "since": h.get("since"), "pid": h.get("pid")}


def _cancel(request: str, by: str) -> dict:
    from . import api
    return api.cancel(request, by)


def _reach() -> dict:
    from . import bridge_client
    hb = bridge_client.heartbeat()
    alive, why = bridge_client.alive(hb)
    if not alive:
        return {"ok": False, "error": why, "note": "The bridge is not serving DSX-BSW"}
    d = (hb or {}).get("dsx") or {}
    if d and not d.get("running"):
        return {"ok": False, "error": d.get("why") or "DSX-BSW is not running", "note": "Start DSX-BSW"}
    return {"ok": True}


class _LazyTools:
    """The MCP server's tools, imported when a session first lists them."""
    def __init__(self):
        self._t = None

    def _get(self):
        if self._t is None:
            from lab_translator.sessions import MCPTools
            from . import mcp_server
            self._t = MCPTools(mcp_server.server, names=mcp_server.USER_TOOLS)
        return self._t

    def list(self) -> list:
        return self._get().list()

    def call(self, name: str, args: dict) -> dict:
        return self._get().call(name, args)


INSTRUMENT = Instrument(
    tool="dsxt", title="the DSX", prefix="DSXT", port=8873, version=__version__,
    home=config.home, facility_dir=config.facility_dir,
    profile=profile.load, profile_path=config.profile_path,
    limits=LIMITS, kinds=KINDS, default_kinds=DEFAULT_KINDS,
    live_names=("lock.json",), usage_columns=("images",),
    init_skip=("bridge", "discovery", "session_window.json"),
    tools=_LazyTools(), instrument_name=lambda: "DSX10-UZH",
    lock_holder=_holder, cancel=_cancel, reach_check=_reach)
FAC = Facility(INSTRUMENT)


def with_instructions() -> Instrument:
    if not INSTRUMENT.instructions:
        from . import mcp_server
        INSTRUMENT.instructions = mcp_server.INSTRUCTIONS
    return INSTRUMENT
```

### A.2 `dsx_translator/facility_session.py`: the window's part

```python
class Panel:
    def __init__(self, bs):
        self.bs = bs                                   # dsxt's bridge, served in this process

    def view(self) -> dict:
        snap = session.snapshot(self.bs.folder)
        rows = [r for r in session.lines(snap) if r[0] != "Request"]
        out = {"rows": rows, "warnings": [], "request": {}}
        rq = snap.get("request") or {}
        if rq:
            f = requests.find(rq["request"])
            q = goahead.pending(f) if f else None
            out["request"] = {"request": rq["request"],
                              "line": f"{rq['request']} ({rq.get('user')}): {rq.get('state')}, {rq.get('study')}",
                              "question": (q or {}).get("text") or "", "can_answer": bool(q), "can_stop": bool(f)}
        return out

    def stop(self, request):
        api.cancel(request, by="the session window at the PC")

    def answer(self, request, yes):
        f = requests.find(request)
        q = goahead.pending(f) if f else None
        if q:
            goahead.answer(f, q["id"], "yes" if yes else "no", "the session window at the PC")

    def close(self):
        pass


def main(sim=None, minimized=False) -> int:
    bs = session.Session(sim)                          # dsxt-only: its bridge in this process
    ...
    with_instructions()
    rc = sessionui.main(lambda: sessions.Session(FAC), Panel(bs))
    if bridge.request_running():                       # dsxt-only: serve the request to its end
        session._window(bs, minimized=False, close_after=None, until_free=True)
    bs.stop()
    return rc
```

### A.3 `dsx_translator/lifecycle.py`: the facade

```python
from lab_translator.lifecycle import STARTED, Lifecycle

LIFE = Lifecycle("dsxt")


def exit_requested(since: float = STARTED) -> bool:
    return LIFE.exit_requested(since)


def watch_exit(every_s: float = 1.0, on_exit=None):
    return LIFE.watch_exit(every_s, on_exit)


def watch_parents(every_s: float = 5.0, on_gone=None, chain=None):
    return LIFE.watch_parents(every_s, on_gone, chain)
```

### A.4 `dsx_translator/api.py` and `tests/test_facility.py`: validation and its tests

```python
def checked(studies):
    """(validation, every error, the facility's view)."""
    fr = FAC.for_request(studies if isinstance(studies, dict) else {})
    v = validate(studies, fr["profile"])
    errors = (list(fr["errors"]) + [f"{n}: {e}" for n, es in fr["study_errors"].items() for e in es]
              + [f"{n}: {e}" for n, r in v.get("studies", {}).items() for e in r.get("errors", [])]
              + v.get("errors", []))
    if fr["mode"] == "user" and errors:
        errors = FAC.user_errors(errors, fr["user"], fr["profile"])
    return v, errors, fr

# run_studies: checked(); then, in admin mode, another account's session refuses (dsxt's decision); the session's
# check_request; policy = FAC.policy_for_request() in user mode; the request records user, access, policy;
# sessions.active().note_request(id) after it starts.
```

The tests (each a few lines in dsxt's file): `test_the_facility_has_the_profile_and_the_lock`,
`test_a_user_is_refused_in_the_policys_words`, `test_the_same_request_runs_for_an_admin`,
`test_a_users_request_keeps_its_limits_and_leaves_a_usage_line`, `test_the_format_shows_the_accounts_limits`,
`test_discover_is_for_admins`, `test_an_admins_request_waits_while_another_account_has_a_session`,
`test_a_session_serves_dsxts_tools_with_the_users_limits` (real HTTPS on 127.0.0.1), `test_the_session_windows_dsxt_part`.
The fixture: `<PREFIX>_FACILITY` to a temporary folder, a reviewed profile saved, `FAC.init(make_cert=None)` (the
folder's owner is an admin on Linux and macOS), the policy allowing the current account a few kinds and a low cap.
