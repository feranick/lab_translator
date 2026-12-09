"""MCPTools: the translator's own MCP server's tools, served by the session (mcp 1.x FastMCP or 2.x MCPServer)."""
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
    assert not r.get("isError") and '"sum": 3' in r["content"][0]["text"].replace("\n", "").replace("  ", " ")
    bad = t.call("add", {"a": "x"})
    assert bad.get("isError") or "error" in bad["content"][0]["text"].lower()
    assert t.call("admin_only", {})["isError"]
