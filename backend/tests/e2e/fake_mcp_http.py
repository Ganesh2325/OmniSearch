"""A real HTTP server on loopback that speaks MCP, backed by tests.mcp_fakes.FakeMcpServer.

Test infrastructure only. Used by test_mcp_http.py and by the browser check (run_ui_check.sh), which points the
product at it through a config file. Run: python -m tests.e2e.fake_mcp_http PORT
"""

import asyncio
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from omnisearch.providers.base import HttpRequest
from tests.mcp_fakes import FakeMcpServer, search_tool, text_result

EXA_TEXT = """Title: Multi-agent frameworks survey
URL: https://arxiv.org/abs/2501.00001
Published: 2025-02-01
Author: A. Author
Text: A survey of orchestration patterns for multi-agent LLM systems.

Title: Building reliable agents <img src=x onerror=window.__xss=1>
URL: https://blog.example.com/reliable-agents
Text: <script>window.__xss=2</script> Practical notes on retries and evaluation.

Title: Hostile link
URL: https://docs.example.org/agents
Text: Reference documentation.
"""
PARALLEL_TEXT = """[Agent frameworks compared](https://docs.example.org/agents) - A neutral comparison of agent frameworks.
[Orchestration patterns](https://patterns.example.net/orchestration)
Notes on supervisors and workers.
"""


GATEWAY_KEY = "jk_e2e_not_a_real_key"


def _gateway(engine: str) -> FakeMcpServer:
    """Behaves like an API-gateway MCP server: stateless, lists tools to anyone, needs the key to call."""
    body = json.dumps({"results": [{"title": f"{engine} result one", "link": f"https://one.example/{engine}", "description": "First listing."}]})
    return FakeMcpServer(tools=[search_tool("search", query_prop="q", limit_prop="num")], handlers={"search": lambda a: text_result(body)},
                         stateless=True, key_for_calls=GATEWAY_KEY, server_name=f"fake-{engine}")


def make_servers() -> dict[str, FakeMcpServer]:
    def exa(args):
        if "fail-exa" in str(args):
            return text_result("Rate limit exceeded", is_error=True)
        return text_result(EXA_TEXT)

    ip_tool = {"name": "check_ip", "inputSchema": {"type": "object", "properties": {"ip": {"type": "string"}}, "required": ["ip"]}}
    return {
        "/google": _gateway("google"),
        "/duckduckgo": _gateway("duckduckgo"),
        "/yahoo": FakeMcpServer(tools=[ip_tool], server_name="fake-slurp"),
        "/exa": FakeMcpServer(handlers={"web_search_exa": exa}, tools=[search_tool("web_search_exa")], server_name="fake-exa"),
        "/parallel": FakeMcpServer(handlers={"web_search": lambda a: text_result(PARALLEL_TEXT)}, sse=True, server_name="fake-parallel"),
        "/firecrawl": FakeMcpServer(tools=[search_tool("firecrawl_search")], handlers={"firecrawl_search": lambda a: text_result("No results found.")}, server_name="fake-firecrawl"),
    }


def make_http_server(servers: dict[str, FakeMcpServer], port: int = 0) -> ThreadingHTTPServer:
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_POST(self):
            srv = servers.get(self.path)
            if srv is None:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"null")
            req = HttpRequest("POST", self.path, headers={k: v for k, v in self.headers.items()}, json_body=body)
            resp = asyncio.run(srv(req))
            self.send_response(resp.status)
            for k, v in resp.headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(resp.body)))
            self.end_headers()
            self.wfile.write(resp.body)

    return ThreadingHTTPServer(("127.0.0.1", port), H)


if __name__ == "__main__":
    httpd = make_http_server(make_servers(), int(sys.argv[1]))
    print(f"fake MCP servers on http://127.0.0.1:{httpd.server_address[1]} (/exa /parallel /firecrawl)", flush=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
