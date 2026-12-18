"""winsetup.py: what every translator's Windows installer does beyond its own steps (labt 2026.12.10.6: these were
the same functions in ls6t's, phnt's and dsxt's winsetup.py).

    from lab_translator import winsetup as W
    log = W.Log(logfile)                       # prints, writes the file, collects warnings
    W.check_imports(["numpy", "mcp", "dsx_translator", "lab_translator"], log, also=["dsx_translator.mcp_server"])
    W.add_to_path(install / "bin", machine=True, log=log)      # every account (elevated); machine=False: this one
    sys.exit(W.exit_code(ok, log))            # 0 done, 1 failed, 2 done with warnings (the installer says so)

The instrument's own steps (LabSpec's scripts, PyPhenom, DSX-BSW's checks) stay the
translator's. PATH: the registry's value (HKCU\\Environment, or HKLM's Session Manager\\Environment with machine=True),
its type kept (REG_EXPAND_SZ), then open programs told (WM_SETTINGCHANGE) so new terminals see it.
"""
from __future__ import annotations

import importlib
import os
import sys
import time
from pathlib import Path

MACHINE_ENV = r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
DONE, FAILED, WARNINGS = 0, 1, 2


class Log:
    """The setup's log: each line printed and appended to the file (with its time); warn() also collects it."""

    def __init__(self, logfile: Path | None = None):
        self.file = Path(logfile) if logfile else None
        self.warnings: list[str] = []

    def __call__(self, msg: str) -> None:
        print(msg, flush=True)
        if self.file:
            try:
                with open(self.file, "a", encoding="utf-8") as fh:
                    fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
            except OSError:
                pass

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)
        self("WARNING: " + msg)


def exit_code(ok: bool, log: Log) -> int:
    """0 done, 1 failed, 2 done with warnings (the NSIS installer then asks to read the details)."""
    return FAILED if not ok else WARNINGS if log.warnings else DONE


def check_imports(modules, log: Log, also=()) -> bool:
    """Each module imports (its version logged); then the modules in `also` (the MCP server: it imports the rest)."""
    ok = True
    for mod in list(modules):
        try:
            m = importlib.import_module(mod)
            log(f"{mod} {getattr(m, '__version__', '')}".rstrip())
        except Exception as exc:  # noqa: BLE001 - a setup reports every failure
            log(f"FAILED: {mod}: {type(exc).__name__}: {exc}")
            ok = False
    if ok:
        for mod in also:
            try:
                importlib.import_module(mod)
                log(f"{mod} loads")
            except Exception as exc:  # noqa: BLE001
                log(f"FAILED: {mod}: {type(exc).__name__}: {exc}")
                ok = False
    return ok


def norm(p) -> str:
    return os.path.normcase(os.path.normpath(str(p))).rstrip("\\/")


def path_add(current: str, d) -> tuple[str, bool]:
    """The PATH string with d appended once (an entry with %VARIABLES% counts as d when it expands to it):
    (new, changed)."""
    parts = [p for p in (current or "").split(";") if p]
    if any(norm(os.path.expandvars(p)) == norm(d) for p in parts):
        return current or "", False
    return ";".join(parts + [str(d)]), True


def path_remove(current: str, d) -> tuple[str, bool]:
    """The PATH string without d: (new, changed)."""
    parts = [p for p in (current or "").split(";") if p]
    keep = [p for p in parts if norm(os.path.expandvars(p)) != norm(d)]
    return ";".join(keep), len(keep) != len(parts)


def _env_key(machine: bool):
    import winreg
    return (winreg.HKEY_LOCAL_MACHINE, MACHINE_ENV) if machine else (winreg.HKEY_CURRENT_USER, "Environment")


def read_path(machine: bool = False) -> tuple[str, int]:
    """PATH as stored (not expanded) and its registry type."""
    import winreg
    with winreg.OpenKey(*_env_key(machine)) as k:
        try:
            return winreg.QueryValueEx(k, "Path")
        except FileNotFoundError:
            return "", winreg.REG_EXPAND_SZ


def write_path(value: str, kind: int | None = None, machine: bool = False) -> None:
    """PATH stored, then open programs told (new terminals see it)."""
    import ctypes
    import winreg
    with winreg.OpenKey(*_env_key(machine), 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "Path", 0, kind or winreg.REG_EXPAND_SZ, value)
    res = ctypes.c_ulong()
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, ctypes.byref(res))


def add_to_path(d, machine: bool = False, log: Log | None = None) -> bool:
    """d on PATH (this account's, or every account's with machine=True: elevated). True when it changed."""
    log = log or Log()
    try:
        cur, kind = read_path(machine)
        new, changed = path_add(cur, d)
        if changed:
            write_path(new, kind, machine)
        log(f"PATH ({'every account' if machine else 'this account'}): {d} " + ("added" if changed else "already there"))
        return changed
    except OSError as exc:
        log.warn(f"PATH not changed ({type(exc).__name__}: {exc}): add {d} by hand")
        return False


def remove_from_path(d, machine: bool = False, log: Log | None = None) -> bool:
    log = log or Log()
    try:
        cur, kind = read_path(machine)
        new, changed = path_remove(cur, d)
        if changed:
            write_path(new, kind, machine)
        log(f"PATH ({'every account' if machine else 'this account'}): {d} " + ("removed" if changed else "not there"))
        return changed
    except OSError as exc:
        log.warn(f"PATH not changed ({type(exc).__name__}: {exc})")
        return False


# ---------------------------------------------------------------- the desktop session (bridge.py)
# A bridge must run in the desktop session where the instrument's software runs. Two ways to start it there:
#   - at log-in: a shortcut in the Startup folder (the installer's, as dsxt's), or a scheduled task with a log-in
#     trigger (register_at_logon; registering a log-in trigger may need an elevated prompt);
#   - now, from anywhere (SSH too, while the account is logged on at the PC): a scheduled task with an Interactive
#     log-on runs in that account's desktop session (start_in_desktop; ftirt's tools/dde_desktop.ps1 showed it,
#     2026-12-11). A task, not a child of the SSH session: it outlives the SSH connection.

def _ps(s) -> str:
    """A PowerShell single-quoted string."""
    return "'" + str(s).replace("'", "''") + "'"


def desktop_task_script(name: str, command, arguments: str = "", at_logon: bool = False, start: bool = False,
                        workdir=None, user: str | None = None) -> str:
    """The PowerShell that registers task `name` (replacing one of the same name) to run `command arguments` in the
    account's desktop session (an Interactive log-on: it runs only while the account is logged on, in that session),
    with no time limit and one instance at a time; at_logon: also at each log-in of the account; start: start it
    now."""
    who = _ps(user) if user else "[Security.Principal.WindowsIdentity]::GetCurrent().Name"
    act = f"New-ScheduledTaskAction -Execute {_ps(command)}"
    if arguments:
        act += f" -Argument {_ps(arguments)}"
    if workdir:
        act += f" -WorkingDirectory {_ps(workdir)}"
    lines = [
        "$ErrorActionPreference = 'Stop'",
        f"$me = {who}",
        f"$action = {act}",
        "$principal = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive",
        "$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew "
        "-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries",
    ]
    reg = f"Register-ScheduledTask -TaskName {_ps(name)} -Action $action -Principal $principal -Settings $settings"
    if at_logon:
        lines.append("$trigger = New-ScheduledTaskTrigger -AtLogOn -User $me")
        reg += " -Trigger $trigger"
    lines.append(reg + " -Force | Out-Null")
    if start:
        lines.append(f"Start-ScheduledTask -TaskName {_ps(name)}")
    lines.append(f"'{{0}} for {{1}}' -f (Get-ScheduledTask -TaskName {_ps(name)}).State, $me")
    return "\n".join(lines)


def task_workdir(workdir, command, log: Log | None = None):
    """The task's working folder, made if it is missing: a scheduled task whose -WorkingDirectory does not exist
    fails to start with 0x8007010B, "The directory name is invalid" (instront 2026.12.14.1: a first `bridge start`
    over SSH, before the account had ever run the tool). If it cannot be made: the command's own folder (the install
    folder), else none (the task starts in the system's default)."""
    if not workdir:
        return None
    log = log or Log()
    try:
        Path(workdir).mkdir(parents=True, exist_ok=True)
        return str(workdir)
    except OSError as exc:
        here = Path(str(command)).parent
        fallback = str(here) if str(command) and here.is_dir() else None
        log.warn(f"{workdir} could not be made ({type(exc).__name__}: {exc}): the task starts in "
                 f"{fallback or 'the default folder'}")
        return fallback


def run_powershell(script: str, timeout_s: float = 60.0) -> tuple[bool, str]:
    """(ok, what it printed or the error): Windows PowerShell, no profile."""
    import subprocess
    if os.name != "nt":
        return False, "Windows only"
    try:
        p = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-Command", script], capture_output=True, text=True, timeout=timeout_s,
                           stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"{type(exc).__name__}: {exc}"
    out = (p.stdout or "").strip()
    return p.returncode == 0, out if p.returncode == 0 else ((p.stderr or "").strip() or out)


def start_in_desktop(name: str, command, arguments: str = "", log: Log | None = None, workdir=None) -> bool:
    """Start `command arguments` now in this account's desktop session, from anywhere (SSH too): the task `name`
    is registered (or replaced) and started. The account must be logged on at the PC (locked is fine)."""
    log = log or Log()
    workdir = task_workdir(workdir, command, log)
    ok, out = run_powershell(desktop_task_script(name, command, arguments, start=True, workdir=workdir))
    if ok:
        log(f"started {name} in this account's desktop session ({out})")
    else:
        log.warn(f"{name} not started in the desktop session: {out}")
    return ok


def register_at_logon(name: str, command, arguments: str = "", log: Log | None = None, workdir=None,
                      start: bool = False) -> bool:
    """Run `command arguments` at each log-in of this account, in its desktop session (start: now too)."""
    log = log or Log()
    workdir = task_workdir(workdir, command, log)
    ok, out = run_powershell(desktop_task_script(name, command, arguments, at_logon=True, start=start,
                                                 workdir=workdir))
    if ok:
        log(f"{name}: at each log-in, in the desktop session ({out})")
    else:
        log.warn(f"{name} not registered at log-in ({out}): an elevated prompt may be needed, or a shortcut in the "
                 "Startup folder instead")
    return ok


def remove_task(name: str, log: Log | None = None) -> bool:
    """Stop and remove the task `name` (not there: nothing to do)."""
    log = log or Log()
    ok, out = run_powershell(f"Stop-ScheduledTask -TaskName {_ps(name)} -ErrorAction SilentlyContinue; "
                             f"Unregister-ScheduledTask -TaskName {_ps(name)} -Confirm:$false "
                             "-ErrorAction SilentlyContinue; 'removed'")
    log(f"{name}: {out}") if ok else log.warn(f"{name} not removed: {out}")
    return ok


# ==================================================================== the installer's common steps (labt 2026.12.10.22)
# What instront's and ftirt's winsetup.py had alike (both from dsxt's): the checks of the installed Python, the
# Claude app's entry on another computer (<tool>-mcp started over SSH), precompiling. The template's winsetup.py
# calls them; the instrument's own checks stay the translator's.

def console_python(python) -> Path:
    """python.exe beside pythonw.exe: what a command over SSH must run (pythonw has no output)."""
    s = str(python)
    return Path(s[:-len("pythonw.exe")] + "python.exe") if s.lower().endswith("pythonw.exe") else Path(s)


def check_tk(log: Log, what: str = "labt's session window (pairing, the go-ahead, STOP)", without: str = "") -> bool:
    """tkinter loads (a warning when not: the installer was built without it)."""
    try:
        import tkinter
        log(f"tkinter {tkinter.TkVersion}: {what} can open")
        return True
    except Exception as exc:  # noqa: BLE001
        log.warn(f"no tkinter ({exc}): {what} cannot open" + (f"; {without}" if without else ""))
        return False


def precompile(python, log: Log) -> None:
    """The installed packages compiled once, for every account (Program Files is not theirs to write)."""
    import compileall
    import re
    site = Path(python).parent / "Lib" / "site-packages"
    log(f"precompiling {site}")
    compileall.compile_dir(str(site), quiet=1, rx=re.compile(r"[\\/](tests?|testing)[\\/]"), workers=0)


def ssh_shell() -> str:
    """The shell Windows' OpenSSH server runs a command in: HKLM\\SOFTWARE\\OpenSSH DefaultShell, else cmd (ftirt,
    2026-12-11: PowerShell there, where a quoted path followed by `-m` is a parse error)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\OpenSSH") as k:
            return str(winreg.QueryValueEx(k, "DefaultShell")[0] or "cmd")
    except (ImportError, OSError):
        return "cmd"


def quote_exe(path, shell: str = "cmd") -> str:
    """A program's path as the SSH server's shell runs it: bare without spaces; with spaces quoted, and in PowerShell
    after `&` (a quoted string alone is not a command there)."""
    path = str(path)
    if " " not in path:
        return path
    return f'& "{path}"' if "powershell" in shell.lower() or "pwsh" in shell.lower() else f'"{path}"'


def this_host(limit_s: float | None = None) -> str:
    """The PC's full name (brkrspc-dsx.mit.edu): a short name resolves only where the other computer's DNS search
    list has the domain. Bounded via tls._within so offline LANs or macOS without reverse DNS do not stall."""
    import socket
    from . import tls
    host = socket.gethostname()
    full = tls._within(socket.getfqdn, host, limit_s=limit_s) or host
    return full if "." in full else host


def _machine_path() -> list:
    """The machine's PATH as the registry has it (Windows): what an SSH log-in starts with, even when this console
    was opened before the setup added to it."""
    if os.name != "nt":
        return []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment") as k:
            return str(winreg.QueryValueEx(k, "Path")[0]).split(";")
    except OSError:
        return []


def installed_on_path(tool: str, python=None, path: str | None = None) -> bool:
    """True when this Python is an installed setup's (<install>\\python\\python.exe), its <install>\\bin holds
    <tool>-mcp.cmd, and that bin is on the PATH (this process's, or the machine's in the registry): `<tool> connect`
    then gives `<tool>-mcp`, as the installer's connect.txt does, shorter and good after the setup folder moves
    (duettat, 2026-12-16: its connect printed the full python.exe form, ftirt's entry `ftirt-mcp`). A pip install:
    False (its Python is not in a setup's python folder). `path`: the PATH to look in (tests)."""
    exe = Path(str(console_python(python or sys.executable)))
    if exe.parent.name.lower() != "python":
        return False
    bindir = exe.parent.parent / "bin"
    if not (bindir / f"{tool}-mcp.cmd").is_file():
        return False
    entries = (path.split(os.pathsep) if path is not None
               else os.environ.get("PATH", "").split(os.pathsep) + _machine_path())

    def same(e: str) -> bool:
        e = os.path.expandvars(e.strip().strip('"'))
        return bool(e) and os.path.normcase(os.path.normpath(e)) == os.path.normcase(os.path.normpath(str(bindir)))
    return any(same(e) for e in entries)


def remote_command(tool: str, package: str, python, on_path: bool, module: str = "mcp_server",
                   shell: str | None = None) -> str:
    """What the other computer runs here over SSH: `<tool>-mcp` (or `<tool>`) when the installer put them on the
    machine's PATH, else this Python with the module (an SSH log-in does not see an account's own PATH entries)."""
    if on_path:
        return f"{tool}-mcp" if module == "mcp_server" else tool
    return f"{quote_exe(console_python(python), ssh_shell() if shell is None else shell)} -m {package}.{module}"


def connect_entry(tool: str, package: str, python, on_path: bool, target: str | None = None,
                  shell: str | None = None) -> dict:
    """The Claude app's MCP entry on another computer: SSH to this PC and start <tool>-mcp."""
    import getpass
    target = target or f"{getpass.getuser()}@{this_host()}"
    return {"mcpServers": {tool: {"command": "ssh", "args": [
        "-T", "-x", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=30", target,
        remote_command(tool, package, python, on_path, shell=shell)]}}}


def connect_text(tool: str, package: str, entry: dict, python=None, on_path: bool = False, needs: str = "",
                 shell: str | None = None) -> str:
    """connect.txt: the entry, where it goes, and the command that checks it from the other computer. needs: what
    must run at the PC first (the bridge, the instrument's software)."""
    import json
    args = entry["mcpServers"][tool]["args"]
    check = ""
    if python is not None:
        cli = remote_command(tool, package, python, on_path, "cli", shell=shell)
        check = ("From the other computer's terminal, the check (the instrument's JSON, no password asked):\n"
                 f"  ssh -T -x -o BatchMode=yes {args[-2]} '{cli} instrument'\n\n")
    return (f"{tool} from another computer (the Claude app on a Mac): the entry for its MCP settings\n"
            f"(Claude desktop: Settings > Developer > Edit Config, claude_desktop_config.json; add \"{tool}\" beside the\n"
            "entries already there). The account is the one that ran this: use the name you log in with over SSH\n"
            "(OpenSSH Server on, your SSH key in that account's authorized_keys; an administrator account:\n"
            "C:\\ProgramData\\ssh\\administrators_authorized_keys)." + (f" {needs}" if needs else "") + "\n"
            f"Replace any older \"{tool}\" entry: one that names a python.exe (a pip install, before this setup) "
            "starts a\nPython the setup does not update, and its tools vanish once that Python is gone (ftirt, "
            "2026-12-11).\n"
            "Quit the Claude app completely and open it again: the tools appear in chats started after that, and again\n"
            "after each update of this PC's setup (it ends the running server; the app does not always reconnect).\n\n"
            f"On the PC itself, the entry is {{\"mcpServers\": {{\"{tool}\": {{\"command\": \"{tool}-mcp\"}}}}}}.\n\n"
            + check + json.dumps(entry, indent=2) + "\n")


def write_connect(folder, text: str, log: Log) -> Path | None:
    p = Path(folder) / "connect.txt"
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        log(f"how to connect from another computer: {p}")
        return p
    except OSError as exc:
        log.warn(f"connect.txt not written ({exc})")
        return None
