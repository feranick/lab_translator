"""labt's guides that travel with every translator (lab_translator/guides; labt 2026.12.19.4: the administrator's
guide). A translator's setup renders them beside its own, with its name, prefix and port in place of `<tool>`,
`<PREFIX>` and `<port>`."""
import re
from importlib import resources

GUIDES = resources.files("lab_translator") / "guides"


def _prose(text: str) -> str:
    """The text outside code (fenced blocks and inline code)."""
    return re.sub(r"`[^`\n]*`", "", re.sub(r"```.*?```", "", text, flags=re.S))


def test_the_administrators_guide_is_in_the_package():
    text = (GUIDES / "ADMIN_GUIDE.md").read_text(encoding="utf-8")
    assert text.startswith("# The administrator's guide")
    for part in ("## 5. SSH: the administrator's route", "administrators_authorized_keys", "AllowGroups administrators",
                 "admin init", "--ssh"):
        assert part in text, part


def test_the_guides_name_a_translator_only_inside_code():
    """`<tool>` outside code would be an HTML tag to Markdown (and vanish); inside code the setup fills it in."""
    for g in GUIDES.iterdir():
        if g.name.endswith(".md"):
            prose = _prose(g.read_text(encoding="utf-8"))
            for word in ("<tool>", "<PREFIX>", "<port>"):
                assert word not in prose, (g.name, word)


def test_the_guides_link_only_whole_addresses():
    """A relative link would point into the translator's repository, where the guide is installed: only https links
    and anchors."""
    for g in GUIDES.iterdir():
        if g.name.endswith(".md"):
            for link in re.findall(r"\]\(([^)]+)\)", g.read_text(encoding="utf-8")):
                assert link.startswith(("https://", "#")), (g.name, link)


def test_no_code_block_inside_a_list():
    """The setup's Markdown (python-markdown) runs a fenced block inside a list item into one line, so a command could
    not be pasted: code blocks stand on their own (GitHub would show either)."""
    for g in GUIDES.iterdir():
        if g.name.endswith(".md"):
            assert not re.findall(r"^ +```", g.read_text(encoding="utf-8"), re.M), g.name


def test_what_only_labt_s_copy_says_is_marked_in_pairs():
    """The setup leaves out what is between <!-- labt only ... --> and <!-- /labt only --> (the note on `<tool>`)."""
    for g in GUIDES.iterdir():
        if g.name.endswith(".md"):
            t = g.read_text(encoding="utf-8")
            assert t.count("<!-- labt only") == t.count("<!-- /labt only -->"), g.name
