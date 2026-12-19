"""MCPTools: the translator's own MCP server's tools, served by the session (mcp 1.x FastMCP or 2.x MCPServer)."""
import json

import pytest

from lab_translator import sessions

try:
    from mcp.server.mcpserver import MCPServer as Server
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP as Server
    except ImportError:
        Server = None


@pytest.mark.skipif(Server is None, reason="no mcp")
def test_lists_and_calls_only_the_user_tools():
    s = Server("fake")

    @s.tool()
    def study_format() -> dict:
        """The format."""
        return {"kinds": ["image"]}

    @s.tool()
    def add(a: int, b: int = 2) -> dict:
        """Adds."""
        return {"sum": a + b}

    @s.tool()
    def admin_only() -> str:
        """Not for users."""
        return "secret"

    t = sessions.MCPTools(s, ("study_format", "add"))
    tools = {x["name"]: x for x in t.list()}
    assert set(tools) == {"study_format", "add"}
    assert tools["add"]["inputSchema"]["required"] == ["a"] and tools["add"]["description"] == "Adds."
    r = t.call("add", {"a": 1})
    assert not r.get("isError") and json.loads(r["content"][0]["text"]) == {"sum": 3}   # mcp 2.4.0: compact JSON
    bad = t.call("add", {"a": "x"})
    assert bad.get("isError") or "error" in bad["content"][0]["text"].lower()
    assert t.call("admin_only", {})["isError"]


def test_descriptions_are_the_same_on_every_python():
    """phnt (2026-12-09): Python 3.12 keeps a docstring's indentation, 3.13 strips it: the same tool listed with two
    descriptions. MCPTools gives the cleaned text on both."""
    from lab_translator.sessions import MCPTools

    class Server:
        async def list_tools(self):
            return [{"name": "a", "description": "First line.\n    the second,\n      indented more.\n    "},
                    {"name": "b"}]
    tools = MCPTools(Server()).list()
    assert tools[0]["description"] == "First line.\nthe second,\n  indented more." and "description" not in tools[1]


def test_the_shipped_tool_lists_are_clean():
    """What labt-client lists before pairing: no indented continuation lines."""
    import json
    from pathlib import Path
    import lab_translator
    for f in (Path(lab_translator.__file__).parent / "client_tools").glob("*.json"):
        for t in json.loads(f.read_text(encoding="utf-8")):
            assert t["name"] != "pair", f.name
            for line in (t.get("description") or "").split("\n")[1:]:
                assert not line.startswith(" "), (f.name, t["name"])
