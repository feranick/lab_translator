"""winsetup.py: what every translator's Windows installer does beyond its own steps (labt 2026.12.10.6: these were
the same functions in ls6t's, phnt's and dsxt's winsetup.py).

    from lab_translator import winsetup as W
    log = W.Log(logfile)                       # prints, writes the file, collects warnings
    W.check_imports(["numpy", "mcp", "dsx_translator", "lab_translator"], log, also=["dsx_translator.mcp_server"])
    W.add_to_path(install / "bin", machine=True, log=log)      # every account (elevated); machine=False: this one
    sys.exit(W.exit_code(ok, log))            # 0 done, 1 failed, 2 done with warnings (the installer says so)

The instrument's own steps (LabSpec's scripts, PyPhenom, DSX-BSW's checks, the chat apps' entries) stay the
translator's. PATH: the registry's value (HKCU\\Environment, or HKLM's Session Manager\\Environment with machine=True),
its type kept (REG_EXPAND_SZ), then open programs told (WM_SETTINGCHANGE) so new terminals see it.
"""
from __future__ import annotations

import importlib
import os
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
