# labt-client: the user's guide

For anyone who runs a facility instrument from their own chat app: the Raman (ls6t), the SEM (phnt) or the digital
microscope (dsxt). Version 2026.12.10.2, for labt-client 2026.12.10.2 and later.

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
https://github.com/feranick/olympusDSX10_translator/releases/latest).

| Your chat app | Any instrument (most people) | One entry per instrument (several at once) |
|---|---|---|
| Claude desktop | `labt-client.mcpb`: open it, or drag it into *Settings > Extensions* | `labt-client-<instrument>.mcpb` (`labt-client-dsxt.mcpb`, `-phnt`, `-ls6t`): one for each instrument you use |
| Other chat apps on Windows | `labt-client-setup.exe` | `labt-client-<instrument>-setup.exe`, one for each instrument you use |
| Other chat apps on a Mac or Linux | `curl -fsSL https://github.com/feranick/lab_translator/releases/latest/download/install-labt-client.sh \| sh` | `curl -fsSL <the instrument's release page>/download/install-labt-client-<instrument>.sh \| sh`, one for each |
| Anything else that runs MCP servers, with Python 3.8+ | `labt_client.py` as the app's MCP command | `labt_client.py --name dsxt` |

The Windows setup and the one-line installer add the entry to every chat app they find on your computer: ChatGPT
desktop / Codex, Gemini CLI, Cursor, Claude Code, LM Studio and LM Studio Bionic. Each says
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

## 4. Another instrument: no restart, no new pairing

Chat apps read the list of an MCP server's tools when they start. After pairing with another instrument than the
app knew, the **entry for any instrument** reaches that instrument's tools anyway: the chat asks `instrument_tools`
for them and runs them through `call` (labt-client says so when it pairs; labt-client 2026.12.09.27 and later). It
works the same: the same tools, checks and limits. They appear under their own names after the chat app's next
restart, whenever you restart it anyway; nothing waits for it.

The entry keeps **every instrument you paired** (labt-client 2026.12.10.2 and later): pair with the DSX, then with
the SEM, and the same chat goes on using both, saying which one each request is for. Pairing again is needed only
when that instrument's session ends.

A request's own tools (its progress, its go-ahead, STOP, its images) go to **the instrument that started it**, whichever
instrument's tools the chat app lists (labt-client 2026.12.10.19 and later): your "yes" to the DSX's question reaches
the DSX even with the SEM's tools listed. If that instrument's session has ended, they say so and go nowhere else. A
request labt-client did not start itself (from another chat, or before it was updated) goes nowhere while several
instruments are paired: the chat is asked to say which instrument it belongs to.

An **entry for one instrument** (`labt-client-dsxt.mcpb`) carries its tools from the start.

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

**Several at once, with the entry for any instrument.** Pair with each instrument in turn: the entry keeps every
pairing (section 4), and your chats use any of them, the chat saying which instrument each request is for. Pairing
again with the same instrument replaces only that instrument's pairing. When one session ends, only that instrument
needs a new line.

**Or one entry per instrument.** Each entry (`labt-client-dsxt.mcpb`, `-phnt`, `-ls6t`, or
the instrument's own setup or one-line installer, from that instrument's release page) is a program of its own, with its own pairing, its own tools and its own folder
(`~/.labt-client/<name>`): the DSX in one chat and the SEM in another, at the same time, with no restart. An entry
for one instrument refuses to pair with another instrument's session.

**Which?** Both work for several instruments at once. One entry per instrument lists each instrument's tools by name
from the start; the entry for any instrument needs nothing installed per instrument. A chat app runs an MCP server
once for all its chats, so an entry's pairings are shared by every chat of that app.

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
| the instrument's tools are missing from the chat | ask the chat to use `instrument_tools` and `call` (section 4), or restart the chat app |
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
