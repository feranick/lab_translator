"""The translator template (template/, copier.yml): a project generated from it passes its own tests on the
simulator, against this labt checkout; and it pins this labt."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import lab_translator

ROOT = Path(__file__).resolve().parents[1]


def test_the_template_pins_this_labt():
    m = re.search(r'labt_version:.*?default:\s*"([0-9.]+)"', (ROOT / "copier.yml").read_text(encoding="utf-8"), re.S)
    assert m and m.group(1) == lab_translator.__version__, "copier.yml's labt_version: move it with __version__"


@pytest.mark.timeout(600)
def test_a_generated_translator_passes_its_tests(tmp_path):
    copier = pytest.importorskip("copier")
    pytest.importorskip("mcp")
    out = tmp_path / "demot"
    copier.run_copy(str(ROOT), str(out), data={"tool": "demot", "title": "the Demo"}, defaults=True,
                    unsafe=True, vcs_ref="HEAD" if (ROOT / ".git").exists() else None, quiet=True)
    assert (out / "demot_translator" / "runner.py").exists() and (out / ".copier-answers.yml").exists()
    left = [p for p in out.rglob("*") if p.is_file() and ("{{" in p.name or p.suffix == ".jinja")]
    assert not left, left
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(out), str(ROOT)])}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=out, env=env,
                       capture_output=True, text=True, timeout=540)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]


def test_an_update_keeps_the_project_s_own_files():
    """duettat 2026-12-16: CHANGELOG.md's first row named the labt version, so every `copier update` marked the
    project's whole table as a conflict; planning.md and README.md are the project's own from the start too."""
    yaml = pytest.importorskip("yaml")
    skip = yaml.safe_load((ROOT / "copier.yml").read_text(encoding="utf-8"))["_skip_if_exists"]
    assert {"tests/this_instrument.py", "CHANGELOG.md", "planning.md", "README.md"} <= set(skip)
