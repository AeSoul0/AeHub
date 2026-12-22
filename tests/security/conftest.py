"""
@file tests/security/conftest.py
@description Manage loopback HTTP servers for browser and MCP isolation tests.
"""

import threading
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


@pytest.fixture
def serve_http():
    """Close each test server even if a later bind or fixture setup fails."""
    with ExitStack() as cleanup:

        def start(host: str, handler: type[BaseHTTPRequestHandler]) -> ThreadingHTTPServer:
            server = cleanup.enter_context(ThreadingHTTPServer((host, 0), handler))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            cleanup.callback(thread.join)
            cleanup.callback(server.shutdown)
            return server

        yield start
