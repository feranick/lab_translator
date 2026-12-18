"""labt.lifecycle: a translator's processes ending when they should (dsxt's, from phnt's; 2026.12.09).

Two cases, both found in the field:

- **The installer replaces the files.** The setup must end the translator's processes first and cannot always see or
  end them (on Windows, processes the SSH server started elevated for an administrator: the MCP server the Claude
  app runs over SSH). So the request goes the other way: the setup writes `<this Python's folder>/<tool>-exit` and
  every long-running process started before it ends by itself within a second or two (`watch_exit`). A request
  being run does not just end: its runner checks `exit_requested(its start)` between steps, stops, and puts the
  instrument back first. The file sits next to this Python (`sys.prefix`), which only the translator's own
  installation uses; with a pip install nobody writes it.
- **The MCP server outliving its connection.** The Claude app starts `<tool>-mcp` over SSH. When the app quits or
  the connection drops, Windows' SSH server ends its own session process but not what it started, and the server's
  stdin does not always reach end of file (dsxt, 2026-12-09: four dsxt-mcp.exe running with the Claude app closed,
  holding files pip had to replace). So the server notes the processes above it when it starts (sshd's session, the
  shell, a launcher) and ends when any of them is gone (`watch_parents`).

    LIFE = Lifecycle("dsxt")
    LIFE.watch_exit(on_exit=put_back)       # the bridge, the session window, the MCP server
    LIFE.watch_parents()                    # the MCP server over SSH
    if LIFE.exit_requested(run_started): stop()
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

STARTED = time.time()           # this process (the module is imported at start)


class Lifecycle:
    def __init__(self, tool: str, prefix: str | None = None):
        self.tool = tool
        if prefix:
            self.prefix = Path(prefix)

    def __getattr__(self, name: str):
        if name == "prefix":
            return Path(sys.prefix)
        raise AttributeError(f"{type(self).__name__!r} object has no attribute {name!r}")

    # ------------------------------------------------------------ the installer's request
    def exit_file(self) -> Path:
        return Path(self.prefix) / f"{self.tool}-exit"

    def request_exit(self) -> Path:
        """What the setup does (and tests): write the file now."""
        p = self.exit_file()
        p.write_text(str(time.time()), encoding="utf-8")
        return p

    def exit_requested(self, since: float = STARTED) -> bool:
        """True when the setup asked the processes started before it to end."""
        try:
            return self.exit_file().stat().st_mtime >= since - 1.0
        except OSError:
            return False

    def _end(self, why: str) -> None:
        if sys.stderr:                  # None under pythonw (the session window, the windows at the PC)
            try:
                sys.stderr.write(f"{self.tool}: ending, {why}\n")
                sys.stderr.flush()
            except (OSError, ValueError):
                pass
        os._exit(0)

    def watch_exit(self, every_s: float = 1.0, on_exit=None, since: float = STARTED) -> threading.Thread:
        """A daemon thread: when the setup asks, run on_exit (best effort) and end this process."""
        def loop():
            while True:
                time.sleep(every_s)
                if self.exit_requested(since):
                    try:
                        if on_exit:
                            on_exit()
                    finally:
                        self._end(f"the setup is replacing {self.tool}'s files")
        t = threading.Thread(target=loop, name=f"{self.tool}-exit-watch", daemon=True)
        t.start()
        return t

    # ------------------------------------------------------------ the processes above this one
    @staticmethod
    def ancestors() -> list[tuple[int, float]]:
        """(pid, start time) of each process above this one, nearest first."""
        import psutil
        out, p = [], psutil.Process()
        try:
            for a in p.parents():
                out.append((a.pid, a.create_time()))
        except psutil.Error:
            pass
        return out

    @staticmethod
    def gone(chain: list[tuple[int, float]]) -> tuple[int, float] | None:
        """The first process of chain that ended (its pid gone, or reused by a process started later)."""
        import psutil
        for pid, t0 in chain:
            try:
                if abs(psutil.Process(pid).create_time() - t0) > 1.0:
                    return pid, t0
            except psutil.NoSuchProcess:
                return pid, t0
            except psutil.Error:
                continue                # another user's or elevated: cannot tell, assume alive
        return None

    def watch_parents(self, every_s: float = 5.0, on_gone=None, chain=None) -> threading.Thread | None:
        """A daemon thread: when a process above this one ends, run on_gone (best effort) and end this process."""
        try:
            chain = self.ancestors() if chain is None else chain
        except ImportError:
            return None
        if not chain:
            return None

        def loop():
            while True:
                time.sleep(every_s)
                g = self.gone(chain)
                if g:
                    try:
                        if on_gone:
                            on_gone(g)
                    finally:
                        self._end(f"the process that started this one (pid {g[0]}) ended")
        t = threading.Thread(target=loop, name=f"{self.tool}-parent-watch", daemon=True)
        t.start()
        return t
