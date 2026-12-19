"""build_client: labt-client built for any instrument (labt's own release) or for one instrument (each translator's
release, from the translator's own repository). Everything comes from the labt the translator pins: nothing of the
translator lives in labt, and nothing is copied between repositories.

    python -m lab_translator.build_client [--tool dsxt --tools client_tools/dsxt.json --title "the DSX"
                                           --keywords microscope,olympus --repo https://github.com/<you>/<repo>
                                           --version 2026.12.10.1] [--out dist]
        dist/labt-client[-<tool>].js     the client as one script (`node labt-client-dsxt.js`)
        dist/labt-client[-<tool>].mcpb   the Claude desktop extension
        dist/install-labt-client[-<tool>].sh   the one-line installer for macOS and Linux (downloads from --repo's
                                         latest release)
      add --exe TARGET (windows-x64 | macos-arm64 | macos-x64 | linux-x64) [--node PATH] [--postject CMD]:
        dist/labt-client[-<tool>]-<target>[.exe] with .sha256 (and .gz but on Windows): one program, no Node needed
      add --setup MAKENSIS [--nsi installer/<tool>-client.nsi] (with --exe windows-x64):
        dist/labt-client[-<tool>]-setup.exe

    python -m lab_translator.build_client init --tool dsxt [--dir installer]
        installer/dsxt-client.nsi from labt's template, the translator's own from then on

    python -m lab_translator.build_client ci [--exe ... --setup ...]
        the same, its arguments from LABT_CLIENT_TOOL, _TOOLS, _TITLE, _KEYWORDS, _REPO, _VERSION, _NSI and GitHub's
        own variables (labt's reusable workflow, .github/workflows/client.yml); PRODUCT into $GITHUB_ENV

    python -m lab_translator.build_client tools --instrument <package.module>:INSTRUMENT --out client_tools/dsxt.json
        the tool list a session of that instrument serves (`INSTRUMENT.tools.list()`): what the chat sees before
        pairing; `stale_tools(path, INSTRUMENT)` in a translator's test says when the file is out of date

Per instrument, the client is the entry <tool> by default, keeps ~/.labt-client/<tool>, installs as
labt-client-<tool>[.exe] (its own folder on Windows), and pairs only with that instrument's sessions. Each instrument's
setup carries its own program on purpose: most people install labt's entry for any instrument; those who use several
instruments at once install only the instruments they need.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import importlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import zipfile
import zlib
from pathlib import Path

from . import PROTOCOL, __version__

KIT = Path(__file__).with_name("client_kit")
LABT_REPO = "https://github.com/feranick/lab_translator"
TARGETS = ("windows-x64", "macos-arm64", "macos-x64", "linux-x64")
FUSE = "NODE_SEA_FUSE_fce680ab2cc467b6e072b8b5df1996b2"
POSTJECT = "postject@1.0.0-alpha.6"
NSI_TEMPLATE = KIT / "client.nsi"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
LOCAL = ("pair", "check_connection", "instrument_tools", "call")     # labt-client's own: never an instrument's


def template_number(path) -> int:
    """The template a setup script came from: its first line, `; labt-client setup template N`."""
    first = Path(path).read_text(encoding="utf-8").splitlines()[:1]
    m = re.match(r";\s*labt-client setup template (\d+)", first[0] if first else "")
    return int(m.group(1)) if m else 0


def semver(v: str) -> str:
    """YYYY.MM.DD.N -> YYYY.MMDD.N (semver, as the extension's manifest needs; still in order)."""
    p = [int(x) for x in v.split(".")]
    if len(p) == 4:
        return f"{p[0]}.{p[1] * 100 + p[2]}.{p[3]}"
    return ".".join(str(x) for x in (p + [0, 0, 0])[:3])


def product(tool: str | None) -> str:
    return f"labt-client-{tool}" if tool else "labt-client"


_MAPS = ("properties", "patternProperties", "$defs", "definitions")      # keys whose keys are names, not schema words


def plain_schema(s):
    """An input schema without its "title" labels (pydantic's "Request", "get_fileArguments"): MCP SDK 2.4.0 stopped
    writing them, and a list made before it would read as changed (labt 2026.12.19.1, macOS CI). An argument named
    "title" is kept: only a schema's own label goes."""
    if isinstance(s, list):
        return [plain_schema(x) for x in s]
    if not isinstance(s, dict):
        return s
    return {k: ({n: plain_schema(v) for n, v in s[k].items()} if k in _MAPS and isinstance(s[k], dict)
                else plain_schema(s[k]))
            for k in s if not (k == "title" and isinstance(s[k], str))}


def read_tools(tools) -> list:
    """A tool list: a list, or a JSON file of one. Only names, descriptions and input schemas are kept (the schemas
    without their "title" labels: plain_schema)."""
    if tools is None:
        return []
    if not isinstance(tools, list):
        tools = json.loads(Path(tools).read_text(encoding="utf-8"))
    if not isinstance(tools, list) or not all(isinstance(t, dict) and t.get("name") for t in tools):
        raise SystemExit("--tools: a JSON list of tools, each with a name (python -m lab_translator.build_client tools)")
    return [{k: (plain_schema(t[k]) if k == "inputSchema" else t[k]) for k in ("name", "description", "inputSchema")
             if k in t} for t in tools if t["name"] not in LOCAL]


def script(tool: str | None = None, tools: list | None = None, title: str | None = None,
           repo: str | None = None) -> str:
    """The client as one script: labt's version and protocol put in, and the instrument it is for."""
    src = (KIT / "index.js").read_text(encoding="utf-8")
    built = {"tool": tool, "title": title or tool, "release": f"{repo.rstrip('/')}/releases/latest" if repo else None}
    embedded = {tool: tools or []} if tool else {}
    for old, new in (("'__LABT_VERSION__'", json.dumps(__version__)), ("'__LABT_PROTOCOL__'", json.dumps(str(PROTOCOL))),
                     ("/*__LABT_TOOLS__*/null", json.dumps(embedded)),
                     ("/*__LABT_INSTRUMENT__*/null", json.dumps(built) if tool else "null")):
        assert src.count(old) == 1, old
        src = src.replace(old, new)
    return src


def manifest(tool: str | None, tools: list, title: str | None, keywords, repo: str | None, version: str) -> dict:
    """The Claude desktop extension's manifest."""
    from . import client as CL
    title = title or (tool or "any facility instrument")
    home = repo or LABT_REPO
    args = ["${__dirname}/server/index.js"] + (["--name", tool] if tool else [])
    local = list(CL.LOCAL_TOOLS) + ([] if tool else list(CL.PROXY_TOOLS))   # instrument_tools, call: any instrument
    listed = local + [t for t in tools if t.get("name") not in CL.LOCAL_NAMES]
    return {
        "manifest_version": "0.3",
        "name": product(tool),
        "display_name": f"labt: {title}",
        "version": semver(version),
        "description": f"Use a shared instrument from Claude: {title}. Pair with a session started at the "
                       "instrument's PC, then ask for measurements.",
        "long_description": (
            f"labt-client for {title} ({product(tool)} {version}, labt {__version__}).\n\nStart the session at the "
            "instrument's PC and type the line its window shows in the chat (address, code, fingerprint), or scan its "
            "QR code. The PC's certificate is checked against the fingerprint before the code is sent. Nothing is "
            "asked at install: the same extension serves every user. It keeps the session's token and each PC's "
            f"certificate fingerprint in ~/.labt-client/{tool or 'default'}."),
        "author": {"name": "Nicola Ferralis", "url": LABT_REPO},
        "repository": {"type": "git", "url": home + ".git"},
        "homepage": home,
        "documentation": f"{LABT_REPO}/blob/main/USER_GUIDE.md",
        "support": f"{home}/issues",
        "icon": "icon.png",
        "server": {"type": "node", "entry_point": "server/index.js",
                   "mcp_config": {"command": "node", "args": args, "env": {}}},
        "tools": [{"name": t["name"], "description": t.get("description", "")} for t in listed],
        "tools_generated": True,
        "keywords": ["labt", "facility", "instrument", *keywords] + ([tool] if tool else []),
        "license": "MIT",
        "compatibility": {"platforms": ["darwin", "win32", "linux"], "runtimes": {"node": ">=16.0.0"}},
    }


def icon_png(size: int = 128) -> bytes:
    """A plain icon (a lens over a slide), made here: no image files."""
    rows = []
    c, r_out, r_in = size / 2, size * 0.42, size * 0.30
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            d = ((x - c) ** 2 + (y - c * 0.9) ** 2) ** 0.5
            if abs(y - size * 0.82) < size * 0.05 and size * 0.12 < x < size * 0.88:
                px = (60, 70, 90, 255)
            elif r_in < d < r_out:
                px = (31, 94, 160, 255)
            elif d <= r_in:
                px = (214, 232, 248, 255)
            else:
                px = (0, 0, 0, 0)
            row += bytes(px)
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


def one_line_installer(tool: str | None, title: str | None, repo: str | None) -> str:
    base = f"{(repo or LABT_REPO).rstrip('/')}/releases/latest/download"
    src = (KIT / "install.sh").read_text(encoding="utf-8")
    for k, v in (("__PRODUCT__", product(tool)), ("__FOR__", f"for {title or tool}" if tool else
                                                    "for any facility instrument, one at a time"),
                 ("__BASE__", base), ("__SCRIPT__", f"install-{product(tool)}.sh"),
                 ("__ENTRY__", tool or "labt"), ("__LABT__", __version__)):
        src = src.replace(k, v)
    return src


def check_tool(tool: str | None) -> str | None:
    if tool is not None and (not NAME_RE.match(tool) or tool == "labt"):
        raise SystemExit(f"--tool {tool!r}: 1-32 letters, digits, - and _, not 'labt' (the translator's name: dsxt)")
    return tool


def build(out_dir, tool: str | None = None, tools=None, title: str | None = None, keywords=(),
          repo: str | None = None, version: str | None = None) -> list[Path]:
    """The script, the Claude desktop extension and the one-line installer."""
    tool = check_tool(tool)
    if tool and tools is None:
        raise SystemExit("--tool needs --tools (the translator's client_tools/<tool>.json)")
    tools = read_tools(tools)
    version = version or __version__
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    name = product(tool)
    made = []
    src = script(tool, tools, title, repo)
    (out / f"{name}.js").write_text(src, encoding="utf-8", newline="\n")
    made.append(out / f"{name}.js")
    icon = icon_png()
    with zipfile.ZipFile(out / f"{name}.mcpb", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest(tool, tools, title, keywords, repo, version), indent=2))
        z.writestr("server/index.js", src)
        z.writestr("icon.png", icon)
    made.append(out / f"{name}.mcpb")
    sh = out / f"install-{name}.sh"
    sh.write_text(one_line_installer(tool, title, repo), encoding="utf-8", newline="\n")
    os.chmod(sh, 0o755)
    made.append(sh)
    return made


def _run(cmd: list, **kw):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def exe(target: str, script_path, out_dir, node: str | None = None, postject: list | None = None) -> Path:
    """One program with no Node needed: Node's single executable application made from the script (Node's
    documentation, "Single executable applications"): a sea-config.json, `node --experimental-sea-config` makes the
    blob, a copy of the Node binary gets it with postject (npx), and on macOS the signature is removed before and an
    ad-hoc one made after (an unsigned arm64 binary does not run). For another architecture of the same OS (macos-x64
    on Apple Silicon), --node is the official node of the SAME version for it. Then its .sha256 (the one-line
    installer checks it) and, but on Windows, a .gz (what the one-line installer downloads)."""
    if target not in TARGETS:
        raise SystemExit(f"--exe: one of {', '.join(TARGETS)}")
    script_path, out = Path(script_path), Path(out_dir)
    work = out / f"sea-{target}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    shutil.copy(script_path, work / "client.js")
    (work / "sea-config.json").write_text(json.dumps({
        "main": "client.js", "output": "sea-prep.blob", "disableExperimentalSEAWarning": True,
        "useSnapshot": False, "useCodeCache": False}), encoding="utf-8")
    here = shutil.which("node") or "node"
    _run([here, "--experimental-sea-config", "sea-config.json"], cwd=work)
    prog = out / (f"{script_path.stem}-{target}" + (".exe" if target.startswith("windows") else ""))
    shutil.copy(node or here, prog)
    os.chmod(prog, 0o755)
    mac = target.startswith("macos")
    if mac:
        _run(["codesign", "--remove-signature", prog])
    npx = shutil.which("npx.cmd") or shutil.which("npx") or "npx"
    cmd = (postject or [npx, "--yes", POSTJECT]) + [prog, "NODE_SEA_BLOB", work / "sea-prep.blob",
                                                    "--sentinel-fuse", FUSE]
    if mac:
        cmd += ["--macho-segment-name", "NODE_SEA"]
    _run(cmd)
    if mac:
        _run(["codesign", "--sign", "-", prog])
    digest = hashlib.sha256(prog.read_bytes()).hexdigest()
    prog.with_name(prog.name.replace(".exe", "") + ".sha256").write_text(f"{digest}  {prog.name}\n", encoding="utf-8")
    if not target.startswith("windows"):
        with open(prog, "rb") as src, gzip.open(f"{prog}.gz", "wb", compresslevel=9) as dst:
            shutil.copyfileobj(src, dst)
    shutil.rmtree(work, ignore_errors=True)
    return prog


def nsis_version(v: str) -> str:
    """VIProductVersion needs four numbers."""
    p = [str(int(x)) for x in v.split(".")][:4]
    return ".".join(p + ["0"] * (4 - len(p)))


def setup(prog, version: str, tool: str | None = None, title: str | None = None, nsi=None,
          makensis: str = "makensis") -> Path:
    """The Windows setup around the built program, from the translator's own .nsi (or labt's template)."""
    nsi = Path(nsi) if nsi else NSI_TEMPLATE
    have, labt = template_number(nsi), template_number(NSI_TEMPLATE)
    if have < labt:
        print(f"WARNING: {nsi} came from labt's setup template {have or '(none)'}; labt {__version__} has template "
              f"{labt}: compare it with `python -m lab_translator.build_client init --tool {tool or '<tool>'} "
              "--print` and take what applies", flush=True)
    prog = Path(prog)
    out = prog.with_name(f"{product(tool)}-setup.exe")
    cmd = [makensis, "-V2", f"-DVERSION={nsis_version(version)}", f"-DLABT={__version__}", f"-DEXE={prog.resolve()}",
           f"-DOUTFILE={out.resolve()}"]
    if tool:
        cmd += [f"-DTOOL={tool}", f"-DTITLE={title or tool}"]
    _run(cmd + [nsi.resolve()])
    return out


def init(tool: str, folder="installer", force: bool = False) -> Path:
    """The translator's own setup script, from labt's template (kept as it is if there already, unless force)."""
    check_tool(tool)
    dest = Path(folder) / f"{tool}-client.nsi"
    if dest.exists() and not force:
        raise SystemExit(f"{dest} is there already (yours now): --force to replace it with labt's template "
                         f"{template_number(NSI_TEMPLATE)}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(NSI_TEMPLATE, dest)
    return dest


def load_instrument(spec: str):
    """`package.module:NAME` -> the Instrument."""
    mod, _, attr = spec.partition(":")
    return getattr(importlib.import_module(mod), attr or "INSTRUMENT")


def session_tools(instrument) -> list:
    """What a session of this instrument lists (its `tools`), without pair and check_connection."""
    if instrument.tools is None:
        raise SystemExit(f"{instrument.tool}: Instrument.tools is not set (the session's tools)")
    return read_tools(instrument.tools.list())


def stale_tools(path, instrument) -> list[str]:
    """The tools whose name, description or input differ between the file and what the session lists ([] when
    the file is up to date). For a translator's test: `assert not build_client.stale_tools(...)`."""
    have = {t["name"]: t for t in read_tools(path)} if Path(path).exists() else {}
    now = {t["name"]: t for t in session_tools(instrument)}
    return sorted(n for n in set(have) | set(now) if have.get(n) != now.get(n))


def ci_args(env=None) -> list[str]:
    """The build's arguments in CI (labt's reusable workflow client.yml), from LABT_CLIENT_* and GitHub's own
    variables: --tool, --tools (default client_tools/<tool>.json), --title, --keywords, --repo (default this
    repository), --version (default the tag, when it is a version), --nsi (default installer/<tool>-client.nsi when
    there)."""
    env = os.environ if env is None else env
    g = lambda k: (env.get(f"LABT_CLIENT_{k}") or "").strip()  # noqa: E731
    tool = g("TOOL")
    out = []
    if tool:
        out += ["--tool", tool, "--tools", g("TOOLS") or f"client_tools/{tool}.json"]
        nsi = g("NSI") or (f"installer/{tool}-client.nsi" if Path(f"installer/{tool}-client.nsi").exists() else "")
        if nsi:
            out += ["--nsi", nsi]
    for k in ("TITLE", "KEYWORDS"):
        if g(k):
            out += [f"--{k.lower()}", g(k)]
    repo = g("REPO") or (f"{env['GITHUB_SERVER_URL']}/{env['GITHUB_REPOSITORY']}"
                         if env.get("GITHUB_SERVER_URL") and env.get("GITHUB_REPOSITORY") else "")
    if repo:
        out += ["--repo", repo]
    version = g("VERSION") or (env.get("GITHUB_REF_NAME", "") if env.get("GITHUB_REF_TYPE") == "tag" else "")
    if re.fullmatch(r"\d+(\.\d+){2,3}", version or ""):
        out += ["--version", version]
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["ci"]:
        tool = (os.environ.get("LABT_CLIENT_TOOL") or "").strip() or None
        if os.environ.get("GITHUB_ENV"):                 # the later steps' file names
            with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as f:
                f.write(f"PRODUCT={product(tool)}\n")
        argv = ci_args() + argv[1:]
    if argv[:1] == ["init"]:
        ap = argparse.ArgumentParser(prog="python -m lab_translator.build_client init")
        ap.add_argument("--tool", required=True)
        ap.add_argument("--dir", default="installer")
        ap.add_argument("--force", action="store_true")
        ap.add_argument("--print", action="store_true", help="print labt's template instead of writing it")
        a = ap.parse_args(argv[1:])
        if a.print:
            print(NSI_TEMPLATE.read_text(encoding="utf-8"), end="")
            return 0
        print(init(a.tool, a.dir, a.force))
        return 0
    if argv[:1] == ["tools"]:
        ap = argparse.ArgumentParser(prog="python -m lab_translator.build_client tools")
        ap.add_argument("--instrument", required=True, help="package.module:INSTRUMENT")
        ap.add_argument("--out", help="the file (default: print)")
        a = ap.parse_args(argv[1:])
        text = json.dumps(session_tools(load_instrument(a.instrument)), indent=1) + "\n"
        if a.out:
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.out).write_text(text, encoding="utf-8", newline="\n")
            print(a.out)
        else:
            print(text, end="")
        return 0
    ap = argparse.ArgumentParser(prog="python -m lab_translator.build_client", description=__doc__.splitlines()[0])
    ap.add_argument("--tool", help="the instrument (the translator's tool name); none: the entry for any instrument")
    ap.add_argument("--tools", help="its tool list (the translator's client_tools/<tool>.json)")
    ap.add_argument("--title", help="what people call it: 'Digital microscope (Olympus DSX1000)'")
    ap.add_argument("--keywords", default="", help="comma-separated, for the extension")
    ap.add_argument("--repo", help="the translator's repository (its releases hold this client)")
    ap.add_argument("--version", help="the translator's version (default labt's)")
    ap.add_argument("--out", default="dist")
    ap.add_argument("--exe", choices=TARGETS, help="also the program for this target")
    ap.add_argument("--node", help="the Node binary built into the program (default: this one)")
    ap.add_argument("--postject", help="a postject command already installed (default: npx postject)")
    ap.add_argument("--setup", metavar="MAKENSIS", help="with --exe windows-x64: also the setup")
    ap.add_argument("--nsi", help="the setup script (the translator's installer/<tool>-client.nsi)")
    a = ap.parse_args(argv)
    if a.setup and a.exe != "windows-x64":
        ap.error("--setup needs --exe windows-x64")
    words = [w.strip() for w in a.keywords.split(",") if w.strip()]
    made = build(a.out, a.tool, a.tools, a.title, words, a.repo, a.version)
    if a.exe:
        prog = exe(a.exe, made[0], a.out, a.node, [a.postject] if a.postject else None)
        made.append(prog)
        if a.setup:
            made.append(setup(prog, a.version or __version__, a.tool, a.title, a.nsi, a.setup))
    for p in made:
        print(f"{p}  ({p.stat().st_size} bytes)")
    print(f"labt {__version__}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
