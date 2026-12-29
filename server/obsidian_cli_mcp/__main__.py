"""Run the MCP server on standard input and output."""

from .server import build_server

build_server().run("stdio")
