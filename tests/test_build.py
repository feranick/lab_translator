"""labt-client built by lab_translator.build_client: for any instrument (labt's release) and for one instrument (a
translator's release, from its own tool list and setup script): the script, the extension, the one-line installer,
the Windows setup, the per-instrument program's own entry, name and folder, and the stale-list check."""
import json
import os
import shutil
import subprocess
import zipfile

import pytest

from lab_translator import __version__, build_client as B

NODE = shutil.which("node")
TOOLS = [{"name": "study_format", "description": "The format.", "inputSchema": {"type": "object", "properties": {}}},
         {"name": "run_studies", "description": "Runs.", "inputSchema": {"type": "object", "properties": {}}},
         {"name": "pair", "description": "a translator's own pair is never listed twice"}]
REPO = "https://github.com/someone/fake_translator"


@pytest.fixture()
def tools_file(tmp_path):
    p = tmp_path / "client_tools" / "fake.json"
    p.parent.mkdir()
    p.write_text(json.dumps(TOOLS), encoding="utf-8")
    return p


def test_the_entry_for_any_instrument(tmp_path):
    made = {p.name for p in B.build(tmp_path)}
    assert made == {"labt-client.js", "labt-client.mcpb", "install-labt-client.sh"}
    src = (tmp_path / "labt-client.js").read_text(encoding="utf-8")
    assert "__LABT_" not in src and __version__ in src and "const BUILT = null" in src
    with zipfile.ZipFile(tmp_path / "labt-client.mcpb") as z:
        m = json.loads(z.read("manifest.json"))
        assert z.read("icon.png")[:4] == b"\x89PNG" and "--name" not in m["server"]["mcp_config"]["args"]
    assert m["name"] == "labt-client" and m["homepage"] == B.LABT_REPO
    assert [t["name"] for t in m["tools"]][:4] == ["pair", "check_connection", "instrument_tools", "call"]
    sh = (tmp_path / "install-labt-client.sh").read_text(encoding="utf-8")
    assert 'PROG="labt-client"' in sh and f"{B.LABT_REPO}/releases/latest/download" in sh and "__" not in sh.replace(
        "__dirname", "")


def test_one_instruments_client_from_the_translators_files(tmp_path, tools_file):
    made = {p.name for p in B.build(tmp_path, "fake", tools_file, "the Fake (FK-1)", ["fakes"], REPO, "2026.12.10.3")}
    assert made == {"labt-client-fake.js", "labt-client-fake.mcpb", "install-labt-client-fake.sh"}
    src = (tmp_path / "labt-client-fake.js").read_text(encoding="utf-8")
    assert '"tool": "fake"' in src and f"{REPO}/releases/latest" in src
    m = json.loads(zipfile.ZipFile(tmp_path / "labt-client-fake.mcpb").read("manifest.json"))
    assert m["name"] == "labt-client-fake" and m["version"] == "2026.1210.3" and m["homepage"] == REPO
    assert [t["name"] for t in m["tools"]] == ["pair", "check_connection", "study_format", "run_studies"]
    assert "fakes" in m["keywords"] and "the Fake (FK-1)" in m["display_name"]
    sh = (tmp_path / "install-labt-client-fake.sh").read_text(encoding="utf-8")
    assert 'PROG="labt-client-fake"' in sh and f"{REPO}/releases/latest/download" in sh
    if shutil.which("sh"):
        assert subprocess.run(["sh", "-n", str(tmp_path / "install-labt-client-fake.sh")]).returncode == 0


def test_bad_names_and_a_missing_list(tmp_path, tools_file):
    for bad in ("labt", "a b", "x" * 40, "-x"):
        with pytest.raises(SystemExit):
            B.build(tmp_path, bad, tools_file)
    with pytest.raises(SystemExit, match="--tools"):
        B.build(tmp_path, "fake")


@pytest.mark.skipif(NODE is None, reason="no Node.js")
def test_the_instruments_program_is_its_own_entry(tmp_path, tools_file):
    """Without --name it is the instrument's entry: its tools before pairing, the entry named after it, installed as
    labt-client-<tool> (an instrument's install never replaces labt's or another instrument's program)."""
    B.build(tmp_path, "fake", tools_file, "the Fake", (), REPO)
    js = tmp_path / "labt-client-fake.js"
    home = tmp_path / "home"
    (home / ".gemini").mkdir(parents=True)
    (home / ".gemini" / "settings.json").write_text('{"mcpServers": {}}', encoding="utf-8")
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home)}
    env.pop("LABT_CLIENT_DIR", None)
    out = subprocess.run([NODE, str(js)], input=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n",
                         capture_output=True, text=True, env=env, timeout=30, encoding="utf-8").stdout
    assert [t["name"] for t in json.loads(out.splitlines()[0])["result"]["tools"]] == [
        "pair", "check_connection", "study_format", "run_studies"]
    r = json.loads(subprocess.run([NODE, str(js), "install", "--apps", "gemini", "--home", str(home), "--json"],
                                  capture_output=True, text=True, env=env, timeout=30, encoding="utf-8").stdout)
    assert r["ok"] and r["entry"] == "fake"
    entry = json.loads((home / ".gemini" / "settings.json").read_text(encoding="utf-8"))["mcpServers"]["fake"]
    assert entry["args"] == [str(home / ".labt-client" / "bin" / "labt-client-fake.js")]       # no --name needed
    assert (home / ".labt-client" / "bin" / "labt-client-fake.js").exists()
    subprocess.run([NODE, str(js), "uninstall", "--apps", "gemini", "--home", str(home)], env=env, timeout=30)
    assert json.loads((home / ".gemini" / "settings.json").read_text(encoding="utf-8"))["mcpServers"] == {}
    v = subprocess.run([NODE, str(js), "--version"], capture_output=True, text=True, env=env, encoding="utf-8").stdout.strip()
    assert v == __version__


@pytest.mark.skipif(not shutil.which("makensis"), reason="no NSIS")
def test_the_windows_setups_compile(tmp_path):
    prog = tmp_path / "labt-client-fake-windows-x64.exe"
    prog.write_bytes(b"MZ")
    assert B.setup(prog, "2026.12.10.3", "fake", "the Fake (FK-1)").name == "labt-client-fake-setup.exe"
    generic = tmp_path / "labt-client-windows-x64.exe"
    generic.write_bytes(b"MZ")
    assert B.setup(generic, __version__).stat().st_size > 1000


def test_init_writes_the_translators_own_setup_script(tmp_path, capsys):
    dest = B.init("fake", tmp_path / "installer")
    assert dest.name == "fake-client.nsi" and B.template_number(dest) == B.template_number(B.NSI_TEMPLATE) >= 1
    with pytest.raises(SystemExit, match="yours now"):
        B.init("fake", tmp_path / "installer")
    old = tmp_path / "old.nsi"
    old.write_text("; labt-client setup template 0\n", encoding="utf-8")
    assert B.template_number(old) == 0
    if shutil.which("makensis"):
        prog = tmp_path / "p.exe"
        prog.write_bytes(b"MZ")
        B.setup(prog, "2026.12.10.3", "fake", nsi=dest)
        assert "WARNING" not in capsys.readouterr().out


def test_stale_tools(tmp_path, tools_file):
    class Tools:
        def __init__(self, t):
            self.t = t

        def list(self):
            return self.t

    class Inst:
        tool = "fake"
        tools = Tools(TOOLS)
    assert B.stale_tools(tools_file, Inst) == []
    Inst.tools = Tools([dict(TOOLS[0], description="Changed."), TOOLS[1], {"name": "new_tool"}])
    assert B.stale_tools(tools_file, Inst) == ["new_tool", "study_format"]
    assert B.stale_tools(tmp_path / "missing.json", Inst) == ["new_tool", "run_studies", "study_format"]


def test_a_list_made_before_mcp_2_4_is_current(tmp_path):
    """macOS CI, 2026-12-19 (labt 2026.12.19.1): mcp 2.4.0 writes input schemas without pydantic's "title" labels,
    and every tool of a list made before it read as changed. The labels are left out on both sides; an argument named
    "title" is not a label and stays."""
    old = {"name": "get_file", "description": "A file.", "inputSchema": {
        "type": "object", "title": "get_fileArguments", "required": ["request", "title"],
        "properties": {"request": {"title": "Request", "type": "string"},
                       "title": {"title": "Title", "type": "string"},
                       "opts": {"anyOf": [{"$ref": "#/$defs/O"}, {"type": "null"}], "title": "Opts"}},
        "$defs": {"O": {"title": "O", "type": "object", "properties": {"title": {"type": "string"}}}}}}
    new = {"name": "get_file", "description": "A file.", "inputSchema": {
        "type": "object", "required": ["request", "title"],
        "properties": {"request": {"type": "string"}, "title": {"type": "string"},
                       "opts": {"anyOf": [{"$ref": "#/$defs/O"}, {"type": "null"}]}},
        "$defs": {"O": {"type": "object", "properties": {"title": {"type": "string"}}}}}}
    assert B.read_tools([old]) == B.read_tools([new]) == [new]
    f = tmp_path / "tools.json"
    f.write_text(json.dumps([old]), encoding="utf-8")

    class Inst:
        tool = "fake"

        class tools:
            @staticmethod
            def list():
                return [new]
    assert B.stale_tools(f, Inst) == []
    Inst.tools.list = staticmethod(lambda: [dict(new, inputSchema=dict(new["inputSchema"], required=["request"]))])
    assert B.stale_tools(f, Inst) == ["get_file"]


def test_semver_and_nsis_version():
    assert B.semver("2026.12.09.5") == "2026.1209.5" and B.nsis_version("2026.12.09.25") == "2026.12.9.25"


def test_the_arguments_in_ci(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    gh = {"GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "someone/fake_translator",
          "GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": "2026.12.10.3"}
    assert B.ci_args(gh) == ["--repo", REPO, "--version", "2026.12.10.3"]           # labt's own: any instrument
    (tmp_path / "installer").mkdir()
    (tmp_path / "installer" / "fake-client.nsi").write_text("x", encoding="utf-8")
    a = B.ci_args({**gh, "LABT_CLIENT_TOOL": "fake", "LABT_CLIENT_TITLE": "the Fake (FK-1)", "GITHUB_REF_NAME": "v2"})
    assert a == ["--tool", "fake", "--tools", "client_tools/fake.json", "--nsi", "installer/fake-client.nsi",
                 "--title", "the Fake (FK-1)", "--repo", REPO]                       # "v2" is not a version
    (tmp_path / "client_tools").mkdir()
    (tmp_path / "client_tools" / "fake.json").write_text(json.dumps(TOOLS), encoding="utf-8")
    env_file = tmp_path / "env"
    monkeypatch.setattr(os, "environ", {**gh, "LABT_CLIENT_TOOL": "fake", "GITHUB_ENV": str(env_file)})
    assert B.main(["ci", "--out", str(tmp_path / "dist")]) == 0
    assert env_file.read_text(encoding="utf-8") == "PRODUCT=labt-client-fake\n" and (tmp_path / "dist" / "labt-client-fake.mcpb").exists()


@pytest.mark.skipif(NODE is None, reason="no Node.js")
def test_labts_uninstall_leaves_an_instruments_own_entry(tmp_path, tools_file):
    """Uninstalling labt's Windows setup removes the per-instrument entries its older versions added (--if-mine), but
    not an entry of the same name that an instrument's own setup put there since."""
    B.build(tmp_path, "fake", tools_file, "the Fake", (), REPO)
    B.build(tmp_path)
    home = tmp_path / "home"
    cfg = home / ".gemini" / "settings.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text('{"mcpServers": {}}', encoding="utf-8")
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home)}
    run = lambda js, *a: subprocess.run([NODE, str(tmp_path / js), *a, "--apps", "gemini", "--home", str(home)],  # noqa: E731
                                        capture_output=True, text=True, env=env, timeout=30, encoding="utf-8")
    run("labt-client-fake.js", "install", "--no-copy")                   # the instrument's own setup
    assert "fake" in json.loads(cfg.read_text(encoding="utf-8"))["mcpServers"]
    run("labt-client.js", "uninstall", "--name", "fake", "--if-mine")     # labt's setup removed: left
    assert "fake" in json.loads(cfg.read_text(encoding="utf-8"))["mcpServers"]
    run("labt-client.js", "install", "--no-copy", "--name", "fake")       # an old labt setup's entry
    run("labt-client.js", "uninstall", "--name", "fake", "--if-mine")     # removed
    assert "fake" not in json.loads(cfg.read_text(encoding="utf-8"))["mcpServers"]
