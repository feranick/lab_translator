# The administrator's guide

For the person who looks after an instrument PC that runs a labt translator (ls6t, phnt, dsxt, ftirt, ...): its setup,
the facility's admin page, the users' accounts and limits, and the administrator's own route over SSH. Facility users
have their own guide: [labt-client: the user's guide](https://github.com/feranick/lab_translator/blob/main/USER_GUIDE.md).

<!-- labt only: a translator's setup leaves this out -->
In this guide `<tool>` is the translator's name (`dsxt`, `ftirt`, ...), `<PREFIX>` the start of its environment
variables, and `<port>` its session port. The copy installed with a translator names them.
<!-- /labt only -->

## 1. How it works, in one paragraph

Every account that can log on to the PC can start a **session** there (Start > `<tool>` > `<tool> session`): a window
on the PC that runs the bridge to the instrument's software and shows a line to pair with. The person pairs a chat on
their own computer with that line (labt-client), and the chat drives the instrument through the session, within the
limits of the **facility policy**. You set the policy on the **admin page**. The policy, the usage log and the
session's certificate are in the **facility folder** (`C:\ProgramData\<tool>`). Your own route to the translator is
different: **SSH**, for administrators only (section 5). The limits are guardrails on what a chat may do, not a
security boundary: a person logged on at the PC can use the instrument's software anyway, so the PC's log-on is the
access check.

## 2. Set up a facility PC

1. **Install**: run `<tool>-setup-<version>.exe` from an account with Administrator rights. Keep the default choices,
   and tick **Make this a facility PC**. That runs `<tool> admin init`, which you can also run later from an
   elevated `<tool> PowerShell` (Start > `<tool>` > `<tool> PowerShell`, right-click, Run as administrator).
   **Open port `<port>` for users' chats** (on by default) adds the firewall rule users' chats need.
2. **What `admin init` makes**: the facility folder, with a first policy that allows **nobody** and lists you as an
   admin, the usage folder, and the session's certificate. Your account's own profile and learned data are copied in
   (nothing is overwritten). Run it again at any time: it adds what is missing and resets the folder's permissions.
3. **The profile**: a person who knows the instrument reviews its limits once, at the PC: `<tool> profile show`, then
   `<tool> profile set reviewed true`. The policy can never go above these limits.
4. **The policy**: open the admin page (section 3) and set the **Defaults**: tick *allowed*, choose the kinds of
   study, the longest request and the longest session. The Defaults are what every account without a row of its
   own gets. Where only trained people can log on to an instrument PC (decided for this facility on 2026-12-15),
   the Defaults can be the instrument's working preset, allowed; you then review the accounts as they appear
   (section 4).
5. **Check from a user's side**: log on with an ordinary account, start the session, pair a chat with labt-client,
   and run something small. On the admin page, **For users** must show no warning (section 6).

The facility folder can be elsewhere: set the system environment variable `<PREFIX>_FACILITY` to that folder on the
PC before `admin init`.

## 3. The admin page

**Opening it.**

- At the PC: Start > `<tool>` > `<tool> admin page`, with **right-click > Run as administrator** to change anything
  (opened without elevation, an admin sees the page read-only). Or `<tool> admin` in an elevated PowerShell. The page
  opens in the PC's browser; its window keeps it running: close the window to stop it.
- From your own computer, over SSH: `<tool> admin --ssh <account>@<pc>` opens the PC's page in your browser. It needs
  the translator installed on your computer too, and SSH working (section 5). An SSH log-on is elevated, so you can
  change everything. Nothing new listens on the PC: the page is fed through that one SSH connection.

The top line says who you are, whether you can change the policy, the facility folder, and the versions. Every
change is checked, saved at once, applies to the next call, and is listed under Changes. If the policy is not valid,
a red line at the top says why, and every user's request is refused until it is fixed.

**The sections.**

| Section | What it is for |
|---|---|
| Limits | the facility's limits for every user, each beside the instrument's own (the profile's); never above it |
| Defaults | what an account without a row of its own gets: allowed or not, the kinds of study, unsupervised runs, the longest request and session |
| Users | every account that started a session here (allowed or refused) and every account with a row of its own: what it may do, when it was first and last seen, its sessions and requests. *New* marks an account seen since you last pressed **Mark all reviewed**. A refused account shows why. **Own row** gives an account its own settings, starting from the Defaults; **Edit** changes them (allowed, kinds, its own caps, name and e-mail); **Add an account** adds one before it ever logs on (`DOMAIN\user`) |
| Admins | the accounts that are admins, one per line: every tool, the instrument's own limits, and the admin page |
| Session | the session running now: whose, until when, whether a chat is paired, the request. **End this session** ends it; tick *Also stop the request* to stop a running request as well (it puts the instrument back first) |
| Usage | a line per session and per request (who, when, how long, the kinds, the outcome, and the translator's own columns), filtered by dates and account; **Download CSV** has every line |
| For users | the address users' lines carry, the certificate's fingerprint, and a warning when the firewall stops users' chats. The address field: set it when users' computers cannot reach the PC by its own name (section 6) |
| Changes | every change to the policy: when, by whom, what |

## 4. Everyday jobs

- **New accounts**: look at Users now and then. Accounts marked *new* started a session with the Defaults. If one
  should not have them, give it a row of its own (**Own row**, then **Edit**: untick *allowed*, or fewer kinds).
  Then **Mark all reviewed**.
- **A user is refused**: their window and their chat say why, ending "ask the instrument's admin". Their row under
  Users shows the refusal. Allow the account, add a kind, or raise its cap, as fits.
- **Someone left a session running**: Session > **End this session**. The chat loses access at once; a request that
  is running goes on until the instrument is put back, unless you also tick *Also stop the request*.
- **A usage report**: Usage, choose the dates (and an account), **Download CSV**.
- **Another admin**: add the account under Admins. To change the policy they open the page elevated, or over SSH.
- **Your own requests wait** while another account has a session: your chat over SSH is told who has the instrument
  and until when. End that session first if you must.

## 5. SSH: the administrator's route

Facility policy: **SSH is for administrators only.** Users reach the instrument at the PC, or through labt-client and
the session they start there. Over SSH you use the translator as an administrator: the Claude app on your own computer
starts `<tool>-mcp` on the PC, and `<tool> admin --ssh` shows the admin page.

### 5.1 On the instrument PC (once, as an administrator)

**Step 1. Install OpenSSH Server**: Settings > System > Optional features > Add a feature > OpenSSH Server. Or, in an
elevated PowerShell:

```
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
```

**Step 2. Start it now and at every boot**:

```
Start-Service sshd
Set-Service -Name sshd -StartupType Automatic
```

**Step 3. The firewall**: the feature adds the rule `OpenSSH-Server-In-TCP` (port 22). Check that it is there and
enabled:

```
Get-NetFirewallRule -Name OpenSSH-Server-In-TCP | Select-Object Name, Enabled, Profile
```

**Step 4. Only administrators**: in `C:\ProgramData\ssh\sshd_config`, add this line **above** any `Match` block (a line
below a `Match` applies only to that match). Group names in `sshd_config` are written in lower case.

```
AllowGroups administrators
```

Then `Restart-Service sshd`.

**Step 5. Your key**: an administrator's public keys go in `C:\ProgramData\ssh\administrators_authorized_keys`, one
per line (not in the account's own `.ssh` folder: for members of Administrators, sshd reads only this file). sshd
ignores the file unless only Administrators and SYSTEM can open it:

```
icacls C:\ProgramData\ssh\administrators_authorized_keys /inheritance:r /grant "Administrators:F" /grant "SYSTEM:F"
```

**Step 6. The PC's host key**, to compare at your first connection:

```
ssh-keygen -lf C:\ProgramData\ssh\ssh_host_ed25519_key.pub
```

### 5.2 On your own computer (Mac, Linux or Windows)

1. **A key**, once per computer: `ssh-keygen -t ed25519`. Its public half is `~/.ssh/id_ed25519.pub`: add that one
   line to the PC's `administrators_authorized_keys` (5.1, step 5).
2. **The first connection**: `ssh <account>@<pc>`, with the account and PC names from the PC's `connect.txt`
   (Start > `<tool>` > Connect from another computer (SSH)). ssh shows the PC's host key: it must equal the
   fingerprint from 5.1, step 6. Answer yes; ssh remembers it.
3. **The check**, from your terminal: the command in `connect.txt` (`ssh -T -x -o BatchMode=yes ... instrument`)
   must print the instrument's JSON **without asking for a password**. If it asks, or fails, see 5.4.
4. **The Claude app**: `connect.txt` has the entry for its MCP settings (Claude desktop: Settings > Developer > Edit
   Config, `claude_desktop_config.json`). Add the `"<tool>"` entry beside those already there, replacing any older
   one. Quit the Claude app completely and open it again: the tools appear in chats started after that.
   `<tool> connect`, run in another account at the PC, writes the same for that account.

### 5.3 Working over SSH

- **After each update of the PC's setup**, quit the Claude app and open it again: the update ends the running
  server, and the app does not always reconnect.
- **The session window over SSH**: `<tool> bridge start` opens it on the PC, minimized, but only while that account
  is logged on at the PC (it runs on that account's desktop). `<tool> bridge status`, then `<tool> bridge ping`,
  check it.
- **The admin page**: `<tool> admin --ssh <account>@<pc>` (section 3).

### 5.4 When SSH does not work

| What you see | What to do |
|---|---|
| `Connection timed out`, or `refused` | sshd not running (`Get-Service sshd` at the PC), the firewall rule (5.1, step 3), or your computer not on the PC's network (the university's VPN) |
| `Permission denied (publickey)` | the key is not in `administrators_authorized_keys`, the file's permissions are wider (5.1, step 5), or the account is not in Administrators (`AllowGroups`). The PC's log says which: Event Viewer > Applications and Services Logs > OpenSSH > Operational |
| it asks for a password | the key was not accepted: as above. With `BatchMode=yes` (the check, the Claude app) it fails instead of asking |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` | the PC's host key changed (Windows or OpenSSH reinstalled). Compare with 5.1, step 6, at the PC; then remove the old entry: `ssh-keygen -R <pc>` |
| the Claude app shows no `<tool>` tools | run the check (5.2, step 3); quit and reopen the app; an entry naming a `python.exe` is from an old pip install: use the one in `connect.txt` |
| the setup cannot end a `<tool>` process | most likely the Claude app's connection over SSH: quit the Claude app on your computer, then Retry |

## 6. The session's address, certificate and firewall

- **The line** users pair with carries the PC's address, a one-time code, and the session certificate's fingerprint.
  labt-client checks the certificate against the fingerprint before it sends the code.
- **The address**: by default the PC's own name. If users' computers cannot reach the PC by that name (only by its IP,
  say), set the address they can reach under For users. The certificate is made again to include it (a new
  fingerprint: users pair again).
- **The certificate** is self-signed, valid 820 days, in the facility folder's `tls`. It should be made again within
  30 days of its end, or when the PC's name or IP address changes. A user's session cannot do that (users cannot
  change the facility folder), so it goes on serving the certificate as it is. That keeps working: labt-client checks
  the certificate's fingerprint, not its dates or names. For users shows the end date, and says when the certificate
  should be made again. Choose a moment that suits users: the admin page, opened elevated (or over SSH) > For users >
  **Save** (the address as it is). Every user then pairs again with a new line: labt-client says the certificate
  changed.
- **Your own certificate**: put `cert.pem` and `key.pem` in the facility folder's `tls`, and the session serves them
  instead. They must list the names users reach the PC by.
- **The firewall**: For users warns when no rule allows port `<port>`, when the rule does not cover the network the
  PC is on (Windows calls a network Domain, Private or Public), or when a block rule wins over it, and gives the
  commands that fix it, for an elevated Command Prompt. Running the setup again (Open port `<port>` ticked) does the
  same.

## 7. Updates and removal

- **Update**: run the newer setup as an administrator. It asks a running request to stop and put the instrument
  back, ends `<tool>`'s processes, and keeps every account's profile and results and the facility folder.
  `install.log` in the install folder says what it checked. Then quit and reopen the Claude app on your computer
  (5.3).
- **Remove**: Settings > Apps, or Start > `<tool>` > Uninstall `<tool>`. The facility folder, profiles and results
  are kept, as is OpenSSH Server.

## 8. When something goes wrong

| What a user sees, or you see | What to do |
|---|---|
| "not allowed ... ask the instrument's admin" | Users: the account's row, or the Defaults (allowed, kinds, caps) |
| every user refused; a red line at the top of the admin page | the policy is not valid: the line says what to fix |
| "another session" or "a request is running" when a user starts a session | Session: whose it is; end it if it was left running |
| users' chats cannot reach the session | For users: a firewall warning (section 6), or the address; users off the PC's network need the university's VPN |
| "the certificate ... changed": refused | the certificate was made again (section 6): the user pairs again with a new line |
| the admin page is read-only | open it elevated (right-click > Run as administrator), or over SSH; and be listed under Admins |
| your SSH requests wait | another account has a session: Session on the admin page |
