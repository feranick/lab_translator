# labt (lab_translator)

The facility layer shared by the lab translators: **ls6t** (HORIBA XploRA Plus Raman, LabSpec), **phnt** (Thermo
Phenom XL) and **dsxt** (Olympus/Evident DSX1000). With it, a facility user starts a session at the instrument's PC
with their own Windows account, types one line from the session window (or scans its QR code) into the chat app on
their own computer, and drives the instrument through that chat, within limits the instrument's admin sets on an admin
page. The admin's own SSH route to the translator is unchanged.

labt is a Python package (`lab_translator`), a Node client and the client's installers. It never imports a
translator: each translator describes itself (names, port, folders, limits, kinds, lock, MCP server, what its
session window shows) and pins one labt version; the translator's installer bundles labt like any dependency.

**Status** (2026.12.09.7): `web` (the HTTP safeguards), `tls` (the PC's names, the certificate, its fingerprint,
the firewall rule), `codes` (one-time codes), `instrument` and `facility` (modes, policy, limits, usage), `netpanel`
and `sessions` (pairing, the token, /mcp with the translator's own tools), `sessionui` (the session window), `client` and `client/index.js` (labt-client, Python and Node). the client's packages and the release workflow (below), `adminpanel` (the admin page). Next: `lifecycle`, then dsxt
adopts labt, `labt-client` (Python and Node) and its installers, the admin page, CI. The design, the decisions and
the migration plan: [planning.md](planning.md).

| Module | What |
|---|---|
| `web` | the response headers (no cache, nosniff, no framing, no referrer, CSP; HSTS on HTTPS), bounded JSON bodies (400, 413 with the connection closed), the local Host and key checks, the POST checks (the page's header, the same Origin), exclusive bind; `Handler`, the base of every labt server |
| `tls` | the PC's names and addresses, the name in the session's line, the self-signed EC P-256 certificate (820 days; made again for a missing name or 30 days before its end; a person's own `cert.pem` used as it is), fingerprints (full and the line's 16 digits), the firewall command and check, `adopt_self_made` for a translator that kept its own certificate as cert.pem |
| `instrument` | `Instrument` and `Limit`: a translator's names, port, folders, profile, limits (policy key, label, unit, where the instrument's own maximum is in the profile, factor, whole numbers, other limits it also caps), kinds, its own kind rule, live files, extra usage columns |
| `facility` | `Facility(INSTRUMENT)`: the facility folder and `live\`, the three modes, the policy (checked against the instrument's own maxima, cached with failed reads never cached, saved by an elevated Administrator only, logged, protected), effective limits and the profile they make, the kinds allowed, refusals in the policy's words, `status` for the LLM, the usage log, CSV and known accounts, `admin init`, the ACL plan |
| `netpanel` | the HTTPS server on the session port: TLS 1.2+, the handshake in each connection's thread, exclusive bind, the Host checked against the PC's names; POST /mcp to the session; the optional browser panel (a one-time link sets a 12 h cookie; STOP and Yes/No); `web.json`; `panel_access` |
| `sessions` | `Session(facility)`: refusals (not allowed, another account's session or request), the line (address, code, fingerprint), `pair` (token: hash kept, one chat at a time, a bad one 401), /mcp (initialize, tools/list, tools/call; only `pair` and study_format before pairing), the translator's tools through `MCPTools` (its own MCP server, 1.x or 2.x, limited to the user tools) or `FunctionTools`; the end (window, admin's `session_end.json` for this session's id, longest session held by the account's request then 30 min of grace, a log-off cleared at the next look), `check_request`, the usage line summing the translator's columns; `run_console` |
| `sessionui` | the session window (ls6t's layout from its field tests, as phnt has it): whose session and until when; the line with Copy, New code, the code's time left and a QR code; paired or not; where labt-client comes from; the instrument now (the translator's rows and warnings) and the request with Yes (after 3 s) and No on the left; STOP, large, red, at once, grey when idle; End session (asks); Always on top (ticked by default, kept); lock the screen, do not log off. `texts()` is what it shows, tested without a display |
| `adminpanel` | the admin page (phnt's, with ls6t's "For users"): Limits next to the instrument's own, Defaults, Users (every admin and every account listed or that ran a request; its own caps), Admins, Session (End, also its request), Usage (filters, the translator's columns, CSV), For users (the session's address, the certificate's fingerprint, the firewall rule), Changes; an elevated Administrator changes, an admin otherwise reads; on 127.0.0.1 with a key, or `--ssh` from the admin's computer through `admin-feed` |
| `client` | labt-client in Python (standard library only, 3.8+, runs copied alone): one entry per instrument (`--name dsxt`), pair with the line (the certificate checked before the code is sent), the PC's tools forwarded (listed before pairing from the last list and `client_tools/<name>.json`), token and pins in `~/.labt-client/<name>` (pins of ls6t's and phnt's own clients kept), plain messages, a newer session's protocol said, `labt-client check ADDRESS` |
| `client/index.js` | the same client in Node, no packages (phnt's, generalised): also installs itself into the chat apps (`install --name dsxt`, `uninstall`, `status`: Codex, Gemini CLI, Cursor, Claude Code, Copilot, Windsurf, LM Studio, Bionic; backups, only its own entry touched) |
| `codes` | one-time codes: 8 characters without look-alikes, 5 minutes, one use, 5 wrong tries; only the hash kept; in the process or in a file shared between processes |

## labt-client for facility users

From the release page (https://github.com/feranick/lab_translator/releases/latest), once per computer:

| Chat app | What to install |
|---|---|
| Claude desktop | `labt-client-<instrument>.mcpb` for each instrument used (`-ls6t` Raman, `-phnt` SEM, `-dsxt` DSX), or `labt-client.mcpb` for any instrument, one at a time |
| Others on Windows (ChatGPT desktop / Codex, Gemini CLI, Cursor, Claude Code, Copilot, Windsurf, LM Studio, Bionic) | `labt-client-setup.exe`: tick the instruments; no administrator rights |
| Others on macOS or Linux | `curl -fsSL https://github.com/feranick/lab_translator/releases/latest/download/install-labt-client.sh \| sh -s -- --name dsxt` (one `--name` per instrument; none: one entry for any) |
| Anything with Python 3.8+ | `labt_client.py --name dsxt` as the chat app's MCP command |

Then start the session at the instrument's PC and type the line its window shows (or scan its QR code) in the chat.

## Releases

Each tag runs `.github/workflows/release.yml`: the tests on Linux, macOS and Windows; then labt-client in every form
(`installer/build_client.py`: the script and the extensions; `installer/build_client_exe.py`: the programs for
Windows, Apple Silicon, Intel Macs and Linux, built with Node's single executable applications, and the Windows setup
`installer/labt-client.nsi`), each tested (the one-line installer from the built files, the setup installed and
removed silently), attached to the release with labt's wheel, which the translators pin.

Development: `pip install -e ".[test]"`, `pytest`. Python 3.10 or later; Node 22 for the Node client's tests.
