# labt-client: the user's guide

For anyone who runs a facility instrument from their own chat app: the Raman (ls6t), the SEM (phnt) or the digital
microscope (dsxt). Version 2026.12.09.2, for labt-client 2026.12.09.26 and later.

## How it works, in one paragraph

You start a **session** at the instrument's PC, logged in with your own Windows account. Its window shows **a line**:
the PC's address, a one-time code and the certificate's fingerprint (also as a QR code). You give that line to your
chat on your own computer, and **labt-client**, a small program your chat app runs, pairs with the session. From then
on your chat runs the instrument through that session, within the limits the instrument's admin set for your account.
At the PC, the window shows what runs and has a red STOP. When you end the session, your chat loses access.

## 1. Install labt-client, once per computer

**Which one?** Most people use one instrument at a time: install the entry for **any instrument**, from labt's
release page: https://github.com/feranick/lab_translator/releases/latest. If you want two instruments in your chats
**at the same time** (the DSX in one chat, the SEM in another), install an entry **per instrument** instead (section
6), each from **that instrument's own release page**: the session window at its PC names it (the DSX's:
https://github.com/feranick/olympusDSX10_translator/releases/latest). Until the Raman's and the SEM's own release
pages have theirs, their entries are still on labt's.

| Your chat app | Any instrument (most people) | One entry per instrument (several at once) |
|---|---|---|
| Claude desktop | `labt-client.mcpb`: open it, or drag it into *Settings > Extensions* | `labt-client-<instrument>.mcpb` (`labt-client-dsxt.mcpb`, `-phnt`, `-ls6t`): one for each instrument you use |
| Other chat apps on Windows | `labt-client-setup.exe` | `labt-client-<instrument>-setup.exe`, one for each instrument you use |
| Other chat apps on a Mac or Linux | `curl -fsSL https://github.com/feranick/lab_translator/releases/latest/download/install-labt-client.sh \| sh` | `curl -fsSL <the instrument's release page>/download/install-labt-client-<instrument>.sh \| sh`, one for each |
| Anything else that runs MCP servers, with Python 3.8+ | `labt_client.py` as the app's MCP command | `labt_client.py --name dsxt` |

The Windows setup and the one-line installer add the entry to every chat app they find on your computer: ChatGPT
desktop / Codex, Gemini CLI, Cursor, Claude Code, Copilot, Windsurf, LM Studio and LM Studio Bionic. Each says
what it did. They need no administrator rights (the program goes in your own folders: `%LOCALAPPDATA%\Programs\labt-client`,
or `...\labt-client-<instrument>` for an instrument's own, on Windows; `~/.labt-client/bin` on a Mac or Linux). Each
instrument's is a program of its own: installing or removing one never touches another. Run one again to update it.

**In Claude desktop, take care to open the right file.** `labt-client-phnt.mcpb` is the SEM's; it is not for the
DSX. labt-client refuses a session of another instrument before it sends your code (section 8 has its message).

Then restart the chat app once, so that it loads the new entry.

## 2. Start a session at the instrument's PC

1. Log in at the PC with your own account (not someone else's, not a shared one).
2. Open the instrument's software as usual (LabSpec, the Phenom software, DSX-BSW).
3. *Start > <tool> > <tool> session* (`ls6t session`, `phnt session`, `dsxt session`). The window says "<the
   instrument>: session for <your account>", until when, and shows **the line**:

   ```
   brkrspc-dsx.mit.edu:8873 C3CJ-DGXR A34B-AD6C-3561-01E7
   ```

   the PC's address and port, the code (valid 5 minutes, once), the fingerprint (16 hex digits).

If the window refuses ("not allowed", "another session", "a request is running"), it says why and whom to ask.

## 3. Pair your chat

In your chat on your own computer, type (or paste) the line:

```
pair with brkrspc-dsx.mit.edu:8873 C3CJ-DGXR A34B-AD6C-3561-01E7
```

**Copy** in the window copies it; or scan the **QR code** with your phone and send the text to your computer. On
another network than the PC's, you may need the university's VPN.

labt-client first checks that the PC's certificate matches the fingerprint, and only then sends the code: someone
else's computer on the way never gets it. The chat says which instrument it paired with; the window says "Paired
with a chat". Code expired or used: press **New code** in the window and pair with the new line.

## 4. The first time with an instrument: restart once

Chat apps read the list of an MCP server's tools when they start. After the first pairing with an instrument, the
**entry for any instrument** knows its tools, but your chat app may still show the previous ones (or only `pair` and
`check_connection`). labt-client says so when it pairs ("ask the person to restart the chat app"):

- **Claude desktop:** quit it fully (not only the window: *Claude > Quit*, or from the menu bar / tray), open it again,
  open a new chat. The pairing is kept: no new code needed.
- **Terminal apps** (Gemini CLI, Claude Code, Codex CLI): start a new session of the app.
- **Other apps:** some show the new tools at once (labt-client tells them the list changed); if the instrument's
  tools (`run_studies`, `study_status`...) are not there, restart the app.

After that, the same instrument needs no restart: each time, just pair with the new line.

An **entry for one instrument** (`labt-client-dsxt.mcpb`, `--name dsxt`) ships that instrument's tools: it never
needs this restart.

## 5. Use the instrument

Ask in plain words: "take an image at the current settings", "a series of 5 images 20 s apart", "a Raman spectrum
of the spot in focus". The chat reads the instrument's study format, checks the study, and runs it. Results stay on
the PC, in your own folder (`dsxt_runs`, `ls6t_runs`...), and the chat can show images and numbers.

- **Your limits.** The admin sets what your account may do (the kinds of studies, the longest request, the most
  images, how far a stage or focus may move...). A refusal says which limit and "ask the instrument's admin": the
  chat cannot change it, and should not try.
- **The operator's go-ahead.** Anything that moves the instrument in a way that could touch the sample asks first.
  The question appears in the session window at the PC (Yes / No) and in the chat. Answer it yourself: never let the
  chat answer for you.
- **STOP.** The red STOP in the window stops the request at once; the instrument is put back as it was found. "Stop"
  in the chat does the same.
- **Your session's length.** The window shows until when. A request that is still running holds the session open,
  then you have 30 minutes to fetch the results.

## 6. More than one instrument

**One at a time, with the entry for any instrument.** Pairing with a second instrument replaces the first: the chat's
access to the first ends (its session goes on at its PC, and a request running there runs to its end). Then restart
the chat app (section 4) before using the second instrument's tools: until then the chat shows the first
instrument's tools, and studies written for one instrument are refused by the other. The first instrument's
certificate stays known: going back to it later only needs a new line from its window.

**Several at once, with one entry per instrument.** Each entry (`labt-client-dsxt.mcpb`, `-phnt`, `-ls6t`, or
the instrument's own setup or one-line installer, from that instrument's release page) is a program of its own, with its own pairing, its own tools and its own folder
(`~/.labt-client/<name>`): the DSX in one chat and the SEM in another, at the same time, with no restart. An entry
for one instrument refuses to pair with another instrument's session.

**Why not one entry for everything?** A chat app runs an MCP server once for all its chats: one entry has one
pairing and one list of tools, shared by every chat. Two instruments at once need two entries.

## 7. Ending, leaving, privacy

- **End session** in the window when you are done: your chat loses access at once. A request that is running
  continues to its end and the instrument is put back; its results stay in your folder.
- **Leaving the PC for a while:** lock the screen (Windows + L). Do not log off or switch user: that ends your
  session and stops what runs in it.
- **What is kept on your computer:** the pairing (a token, valid only while the session lasts), the PC's certificate
  fingerprint, and the last list of tools, in `~/.labt-client/<entry>` (`default` for the entry for any
  instrument), readable only by you. No password, no Windows account data.
- **What the PC keeps:** a usage line per request and per session (your account, when, how long, which kinds, the
  outcome) for the facility's records; the admin sees it.

## 8. When something goes wrong

| The chat or window says | What to do |
|---|---|
| "the certificate of ... does not match the fingerprint digits: the code was NOT sent" | the address or the line is not the session's: copy the whole line again from the window. If it persists, tell the admin (someone may be in the way) |
| "the certificate of ... changed since this computer last paired with it: refused" | the PC's certificate was renewed or replaced: pair again with a new line from the window (it carries the new fingerprint); if nobody renewed it, tell the admin |
| "this is labt-client's phnt entry, and the line is for ... (dsxt): the code was NOT sent" | you used the entry of another instrument: use the one it names (`labt-client-dsxt.mcpb` from the DSX's release page), or the entry for any instrument |
| "cannot reach the instrument's PC at ...: on campus or VPN?" | connect to the university's network or VPN; check that the session window is open at the PC |
| "nothing answers at ..., which is this computer" | the address is your own computer's: use the line from the session window |
| "that code was used already", "has expired (5 minutes)", "too many wrong tries", "not the code in the session window" | press **New code** in the window and pair with the new line |
| "this session token is not valid any more (the session ended / another chat paired)" | start a session at the PC (or ask whoever has it) and pair again |
| "pair first" | your chat is not paired: give it the line |
| "the instrument's session speaks a newer labt: update labt-client" | install labt-client again from the release page (same file as in section 1) |
| the instrument's tools are missing from the chat | restart the chat app (section 4) |
| "... not allowed ... ask the instrument's admin" | your account, a kind of study or a limit is not allowed: ask the admin; the chat cannot change it |
| "... has a session on ... until ..." (in the window) | someone else has the instrument: ask them, or wait |

From a terminal, `labt-client check <address>` (Windows: `labt-client.exe check ...`) shows the PC's certificate
without pairing and without a code.

## 9. Updating and removing

- **Update:** the same file or line as in section 1, from the same release page. Claude desktop: install the new `.mcpb`
  over the old one. Then restart the chat app.
- **Remove:** Claude desktop: *Settings > Extensions*, the entry's "..." > Uninstall. Windows: *Settings > Apps >
  labt-client* (or *labt-client-<instrument>*) *> Uninstall* (it removes the entry it added). Mac or Linux:
  `~/.labt-client/bin/labt-client uninstall`, or `~/.labt-client/bin/labt-client-<instrument> uninstall`. Your `~/.labt-client` folder can then be
  deleted.
