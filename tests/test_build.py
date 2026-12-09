"""The client's packages build: the script, one Claude desktop extension per instrument, the shell installer."""
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "installer"))
import build_client as B  # noqa: E402


def test_the_script_and_the_extensions(tmp_path):
    made = {p.name for p in B.build(tmp_path)}
    assert {"labt-client.js", "labt-client.mcpb", "labt-client-ls6t.mcpb", "labt-client-phnt.mcpb",
            "labt-client-dsxt.mcpb"} <= made
    src = (tmp_path / "labt-client.js").read_text()
    assert "__LABT_" not in src and B.labt_version() in src
    m = json.loads(zipfile.ZipFile(tmp_path / "labt-client-dsxt.mcpb").read("manifest.json"))
    assert m["name"] == "labt-client-dsxt" and m["server"]["mcp_config"]["args"][-2:] == ["--name", "dsxt"]
    assert m["version"] == B.semver(B.labt_version()) and {"pair", "check_connection", "run_studies"} <= {
        t["name"] for t in m["tools"]}
    with zipfile.ZipFile(tmp_path / "labt-client.mcpb") as z:
        assert z.read("icon.png")[:4] == b"\x89PNG" and "--name" not in json.loads(z.read("manifest.json"))[
            "server"]["mcp_config"]["args"]
    if shutil.which("node"):
        assert subprocess.run(["node", "--check", str(tmp_path / "labt-client.js")]).returncode == 0
        out = subprocess.run(["node", str(tmp_path / "labt-client.js"), "--version"], capture_output=True, text=True)
        assert out.stdout.strip() == B.labt_version()


def test_semver():
    assert B.semver("2026.12.09.5") == "2026.1209.5"


@pytest.mark.skipif(not shutil.which("sh"), reason="no sh")
def test_the_shell_installer_parses():
    assert subprocess.run(["sh", "-n", str(ROOT / "installer" / "install-labt-client.sh")]).returncode == 0


@pytest.mark.skipif(not shutil.which("makensis"), reason="no NSIS")
def test_the_windows_setup_compiles(tmp_path):
    exe = tmp_path / "fake.exe"
    exe.write_bytes(b"MZ")
    r = subprocess.run(["makensis", "-V2", "-DVERSION=2026.12.9.5", f"-DEXE={exe}",
                        f"-DOUTFILE={tmp_path / 'setup.exe'}", str(ROOT / "installer" / "labt-client.nsi")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
