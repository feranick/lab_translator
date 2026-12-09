"""Builds labt-client for the chat apps (from phnt's build_mcpb.py, for every instrument):

  dist/labt-client.js              client/index.js with labt's version, protocol and every instrument's shipped tools
                                   put in: one script that runs wherever Node runs (`node labt-client.js --name dsxt`)
  dist/labt-client-<tool>.mcpb     a Claude desktop extension per instrument (ls6t, phnt, dsxt: lab_translator/
                                   client_tools/<tool>.json): Claude installs each extension once, so one per instrument
                                   keeps them apart, each running the client with --name <tool>
  dist/labt-client.mcpb            one more for any instrument (one at a time)

None holds anything of a PC or a user: the address, the code and the certificate check come through the chat at
pairing. The single programs and the Windows setup: installer/build_client_exe.py.

    python installer/build_client.py [--out DIR]
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/feranick/lab_translator"
SCRIPT = "labt-client.js"
# the instruments the release makes an extension for: what Claude desktop shows
INSTRUMENTS = {"ls6t": ("Raman (HORIBA XploRA Plus, ls6t)", ["raman", "spectroscopy", "horiba"]),
               "phnt": ("SEM (Thermo Phenom XL, phnt)", ["sem", "electron microscopy", "phenom"]),
               "dsxt": ("Digital microscope (Olympus DSX1000, dsxt)", ["microscope", "optical microscopy", "olympus"])}


def labt_version() -> str:
    t = (ROOT / "lab_translator" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r"__version__\s*=\s*[\"']([^\"']+)", t).group(1)


def labt_protocol() -> int:
    t = (ROOT / "lab_translator" / "__init__.py").read_text(encoding="utf-8")
    return int(re.search(r"PROTOCOL\s*=\s*(\d+)", t).group(1))


def semver(v: str) -> str:
    """YYYY.MM.DD.N -> YYYY.MMDD.N (semver, as the manifest needs; still in order)."""
    p = [int(x) for x in v.split(".")]
    if len(p) == 4:
        return f"{p[0]}.{p[1] * 100 + p[2]}.{p[3]}"
    return ".".join(str(x) for x in (p + [0, 0, 0])[:3])


def shipped_tools() -> dict:
    """{tool: [its tools]} from lab_translator/client_tools/*.json."""
    return {p.stem: json.loads(p.read_text(encoding="utf-8"))
            for p in sorted((ROOT / "lab_translator" / "client_tools").glob("*.json"))}


def script(version: str, protocol: int, tools: dict) -> str:
    src = (ROOT / "client" / "index.js").read_text(encoding="utf-8")
    for old, new in (("'__LABT_VERSION__'", json.dumps(version)), ("'__LABT_PROTOCOL__'", json.dumps(str(protocol))),
                     ("/*__LABT_TOOLS__*/null", json.dumps(tools))):
        assert src.count(old) == 1, old
        src = src.replace(old, new)
    return src


def manifest(version: str, tool: str | None, tools: list) -> dict:
    title, words = INSTRUMENTS.get(tool, ("any facility instrument", [])) if tool else ("any facility instrument", [])
    name = f"labt-client-{tool}" if tool else "labt-client"
    args = ["${__dirname}/server/index.js"] + (["--name", tool] if tool else [])
    return {
        "manifest_version": "0.3",
        "name": name,
        "display_name": f"labt: {title}",
        "version": semver(version),
        "description": f"Use a shared instrument from Claude: {title}. Pair with a session started at the "
                       "instrument's PC, then ask for measurements.",
        "long_description": (
            f"labt-client {version} for {title}.\n\nStart the session at the instrument's PC (Start > <tool> > <tool> "
            "session) and type the line its window shows in the chat (address, code, fingerprint), or scan its QR "
            "code. The PC's certificate is checked against the fingerprint before the code is sent. Nothing is asked "
            "at install: the same extension serves every user. It keeps the session's token and each PC's "
            f"certificate fingerprint in ~/.labt-client/{tool or 'default'}."),
        "author": {"name": "Nicola Ferralis", "url": REPO},
        "repository": {"type": "git", "url": REPO + ".git"},
        "homepage": REPO,
        "documentation": f"{REPO}/blob/main/USER_GUIDE.md",
        "support": f"{REPO}/issues",
        "icon": "icon.png",
        "server": {"type": "node", "entry_point": "server/index.js",
                   "mcp_config": {"command": "node", "args": args, "env": {}}},
        "tools": [{"name": t["name"], "description": t.get("description", "")} for t in tools],
        "tools_generated": True,
        "keywords": ["labt", "facility", "instrument", *words] + ([tool] if tool else []),
        "license": "MIT",
        "compatibility": {"platforms": ["darwin", "win32", "linux"], "runtimes": {"node": ">=16.0.0"}},
    }


def icon_png(size: int = 128) -> bytes:
    """A plain icon (a lens over a slide), made here: no image files in the repository."""
    rows = []
    c, r_out, r_in = size / 2, size * 0.42, size * 0.30
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            d = ((x - c) ** 2 + (y - c * 0.9) ** 2) ** 0.5
            if abs(y - size * 0.82) < size * 0.05 and size * 0.12 < x < size * 0.88:
                px = (60, 70, 90, 255)                          # the slide
            elif r_in < d < r_out:
                px = (31, 94, 160, 255)                         # the lens' rim
            elif d <= r_in:
                px = (214, 232, 248, 255)                       # the lens
            else:
                px = (0, 0, 0, 0)
            row += bytes(px)
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


def build(out_dir: Path | None = None) -> list[Path]:
    sys.path.insert(0, str(ROOT))
    from lab_translator import client as CL               # the two local tools
    version, protocol, tools = labt_version(), labt_protocol(), shipped_tools()
    src = script(version, protocol, tools)
    out_dir = Path(out_dir or ROOT / "dist")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / SCRIPT).write_text(src, encoding="utf-8", newline="\n")
    made = [out_dir / SCRIPT]
    icon = icon_png()
    for tool in [None, *[t for t in INSTRUMENTS if t in tools]]:
        listed = list(CL.LOCAL_TOOLS) + [t for t in tools.get(tool, []) if t.get("name") not in CL.LOCAL_NAMES]
        m = manifest(version, tool, listed)
        out = out_dir / (f"{m['name']}.mcpb")
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps(m, indent=2))
            z.writestr("server/index.js", src)
            z.writestr("icon.png", icon)
        made.append(out)
    return made


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", help="folder (default: dist/)")
    a = ap.parse_args(argv)
    for p in build(Path(a.out) if a.out else None):
        print(f"{p}  ({p.stat().st_size} bytes)")
    print(f"labt {labt_version()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
