"""The API's settings: where the MCP server is, and which addresses may call the API."""

from agent_api.api import mcp_connection
from agent_api.api_settings import ApiSettings


def test_without_an_mcp_address_the_api_starts_the_server_itself():
    connection = mcp_connection(ApiSettings(_env_file=None, agent_database="olist"))
    assert connection["transport"] == "stdio"
    assert connection["args"] == ["-m", "mcp_server"]
    assert connection["env"]["MCP_DATABASE"] == "olist"


def test_with_an_mcp_address_the_api_connects_over_http():
    settings = ApiSettings(_env_file=None, agent_mcp_url="http://mcp:8765/mcp")
    assert mcp_connection(settings) == {
        "transport": "streamable_http",
        "url": "http://mcp:8765/mcp",
    }


def test_the_web_origins_are_read_comma_separated(monkeypatch):
    monkeypatch.setenv("WEB_ORIGINS", "http://localhost:3000, https://demo.example.com")
    settings = ApiSettings(_env_file=None)
    assert settings.web_origins == ["http://localhost:3000", "https://demo.example.com"]
