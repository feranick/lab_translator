"""instrument.py: how a translator describes itself to labt (labt never imports a translator).

    INSTRUMENT = labt.Instrument(
        tool="dsxt", title="the DSX", prefix="DSXT", port=8873,
        home=config.home, facility_dir=config.facility_dir, profile=profile.load,
        limits=[labt.Limit("z_range_um_max", "largest 3D range", "um", "z_travel_um"),
                labt.Limit("series_count_max", "most images in a series", "", "series_count_max", integer=True),
                labt.Limit("request_hours_max", "longest request", "h", "max_minutes", factor=60.0)],
        kinds=("image", "focus", "efi", "series", "calibration", "measure"),
        default_kinds=("image", "focus", "measure"))

Every callable is called when needed (never at import), so a translator's environment variables and test fixtures
apply as they change.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class Limit:
    """A limit an admin can lower: its policy key (in the person's units), what it is and its unit (the admin page,
    refusals), and where the instrument's own maximum is in the profile (profile["limits"][profile_key], in the
    translator's units: policy value x factor). `integer`: shown and applied as a whole number. `lowers`: other
    profile limits this one also caps (phnt: kv_max lowers kv_max_sensitive)."""
    key: str
    label: str
    unit: str
    profile_key: str
    factor: float = 1.0
    integer: bool = False
    lowers: tuple = ()


@dataclass
class Instrument:
    tool: str                                   # "dsxt": names, files, the header X-<Tool>
    title: str                                  # "the DSX": "... to run the DSX through dsxt"
    prefix: str                                 # "DSXT": DSXT_ACCESS=user, DSXT_FACILITY, DSXT_HOME
    home: Callable[[], Path]                    # this account's folder (single mode, and the source of `admin init`)
    facility_dir: Callable[[], Path | None]     # the facility folder (None: not on this computer)
    profile: Callable[[], dict]                 # the profile (its "limits": the instrument's own maxima)
    limits: list = field(default_factory=list)  # [Limit]
    kinds: tuple = ()                           # every study kind
    default_kinds: tuple = ()                   # what the policy's defaults allow at first
    port: int = 8643                            # the session's HTTPS port
    version: str = ""                           # the translator's own version (shown with labt's)
    repo: str = ""                              # the translator's repository: its releases hold this instrument's
                                                # own labt-client (the session window names it)
    # optional
    profile_checked: Callable[[], tuple] | None = None   # -> (profile, read well): a check against a bad read is not cached
    profile_path: Callable[[], Path | None] | None = None
    kind_of: Callable[[dict], str | None] = lambda s: (s or {}).get("kind") if isinstance(s, dict) else None
    kind_errors: Callable | None = None         # (name, study, allowed kinds, user) -> [errors] or None (labt's rule)
    live_names: tuple = ()                      # what changes while the instrument runs: in live\ (top-level names
                                                # or glob patterns: "lock.json", "*.jsonl", "bridge"; each also
                                                # as sim_<name>)
    live_exclude: tuple = ()                    # names or patterns never live, though a pattern matches them (the
                                                # profile's file is never live in any case)
    init_skip: tuple = ()                       # not copied from an account's folder by `admin init`, to the root
                                                # or to live\ (a lock, a cache)
    usage_columns: tuple = ()                   # extra CSV columns of the usage lines (phnt: beam_on_s); a session's
                                                # line sums them over its requests
    # the session (labt.sessions): what it needs of the translator
    tools: object = None                        # a ToolSet: the translator's own MCP tools for users (sessions.py)
    instructions: str = ""                      # the MCP server's instructions for the chat's LLM
    instrument_name: Callable[[], str] | None = None    # the instrument's own name ("DSX10-UZH")
    lock_holder: Callable[[], dict | None] | None = None  # {request, user, since, pid} of the running request
    cancel: Callable | None = None              # (request, by) -> STOP, as the translator's cancel
    reach_check: Callable[[], dict] | None = None   # can this account reach the instrument? {ok, error, note}
    interrupted: Callable[[], list] | None = None   # this account's requests a log-off cut short

    @property
    def header(self) -> str:
        return self.tool[:1].upper() + self.tool[1:]

    def limit(self, key: str) -> Limit | None:
        return next((x for x in self.limits if x.key == key), None)
