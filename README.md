# labt (lab_translator)

The facility layer shared by the lab translators: **ls6t** (HORIBA XploRA Plus Raman, LabSpec), **phnt** (Thermo
Phenom XL) and **dsxt** (Olympus/Evident DSX1000). With it, a facility user starts a session at the instrument's PC
with their own Windows account, types one line from the session window (or scans its QR code) into the chat app on
their own computer, and drives the instrument through that chat, within limits the instrument's admin sets on an admin
page. The admin's own SSH route to the translator is unchanged.

labt is a Python package (`lab_translator`), a Node client and the client's installers. It never imports a
translator: each translator describes itself (names, port, folders, limits, kinds, lock, MCP server, what its
session window shows) and pins one labt version; the translator's installer bundles labt like any dependency.

**Status** (2026.12.09.2): `web` (the HTTP safeguards), `tls` (the PC's names, the certificate, its fingerprint,
the firewall rule), `codes` (one-time codes), `instrument` and `facility` (modes, policy, limits, usage). Next:
`sessions`, the session window, `labt-client` (Python and Node) and its installers, the admin page, CI. The design, the decisions and
the migration plan: [planning.md](planning.md).

| Module | What |
|---|---|
| `web` | the response headers (no cache, nosniff, no framing, no referrer, CSP; HSTS on HTTPS), bounded JSON bodies (400, 413 with the connection closed), the local Host and key checks, the POST checks (the page's header, the same Origin), exclusive bind; `Handler`, the base of every labt server |
| `tls` | the PC's names and addresses, the name in the session's line, the self-signed EC P-256 certificate (820 days; made again for a missing name or 30 days before its end; a person's own `cert.pem` used as it is), fingerprints (full and the line's 16 digits), the firewall command and check, `adopt_self_made` for a translator that kept its own certificate as cert.pem |
| `instrument` | `Instrument` and `Limit`: a translator's names, port, folders, profile, limits (policy key, label, unit, where the instrument's own maximum is in the profile, factor, whole numbers, other limits it also caps), kinds, its own kind rule, live files, extra usage columns |
| `facility` | `Facility(INSTRUMENT)`: the facility folder and `live\`, the three modes, the policy (checked against the instrument's own maxima, cached with failed reads never cached, saved by an elevated Administrator only, logged, protected), effective limits and the profile they make, the kinds allowed, refusals in the policy's words, `status` for the LLM, the usage log, CSV and known accounts, `admin init`, the ACL plan |
| `codes` | one-time codes: 8 characters without look-alikes, 5 minutes, one use, 5 wrong tries; only the hash kept; in the process or in a file shared between processes |

Development: `pip install -e ".[test]"`, `pytest`. Python 3.10 or later.
