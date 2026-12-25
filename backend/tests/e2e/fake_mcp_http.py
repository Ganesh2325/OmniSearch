"""A real HTTP server on loopback that speaks MCP, backed by tests.mcp_fakes.FakeMcpServer.

Test infrastructure only. Used by test_mcp_http.py and by the browser check (run_ui_check.sh), which points the
product at it through a config file. Run: python -m tests.e2e.fake_mcp_http PORT
"""

import asyncio
import json
import sys
import threading
import time
from datetime import date, timedelta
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


def _listing(prefix: str, count: int) -> str:
    """Mostly recent results, plus two old and one undated, to exercise paging and the recency choice."""
    out = []
    for i in range(count):
        when = "2020-01-01" if i >= count - 2 else (date.today() - timedelta(days=i)).isoformat()
        published = "" if i == 3 else f"Published: {when}\n"
        out.append(f"Title: {prefix} story {i + 1}\nURL: https://news.example.com/{i + 1}\n{published}Text: Story number {i + 1}.\n")
    return "\n".join(out)


def make_servers() -> dict[str, FakeMcpServer]:
    def exa(args):
        q = str(args)
        if "fail-exa" in q:
            return text_result("Rate limit exceeded", is_error=True)
        if "messy" in q:
            body = "## Quick answer **LangGraph** | Framework | Languages | | --- | --- | " + "A very long excerpt about agent frameworks and orchestration. " * 40
            return text_result(json.dumps({"results": [{"title": "A long page", "url": "https://long.example.com/a", "text": body, "highlights": [body]}]}))
        if "many" in q:
            return text_result(_listing("Exa", 16))
        return text_result(EXA_TEXT)

    def tavily(args):
        if "slow-tavily" in str(args):
            time.sleep(4)
        today = date.today().isoformat()
        rows = [{"title": "Tavily only", "url": "https://tavily.example.net/x", "content": "Only here.", "published_date": today},
                {"title": "Shared", "url": "https://news.example.com/1", "content": "Also found by Exa.", "published_date": today}]
        return text_result(json.dumps({"results": rows}))

    def parallel(args):
        if "slow-parallel" in str(args):
            time.sleep(4)
        return text_result(PARALLEL_TEXT)

    def serp(args):
        engine = args["params"]["engine"]
        return text_result(json.dumps({"organic_results": [
            {"position": 1, "title": f"{engine} listing", "link": f"https://{engine}.example.net/a", "snippet": "A listing."}]}))

    return {
        "/exa": FakeMcpServer(handlers={"web_search_exa": exa}, tools=[search_tool("web_search_exa")], server_name="fake-exa"),
        "/parallel": FakeMcpServer(handlers={"web_search": parallel}, sse=True, server_name="fake-parallel"),
        "/firecrawl": FakeMcpServer(tools=[search_tool("firecrawl_search")], handlers={"firecrawl_search": lambda a: text_result("No results found.")},
                                    server_name="fake-firecrawl"),
        "/serp": FakeMcpServer(server_name="fake-serpapi", require_header=("authorization", "Bearer e2e-serp-not-a-real-key"), handlers={"search": serp},
                               tools=[{"name": "search", "inputSchema": {"type": "object", "properties": {"params": {"type": "object"}, "mode": {"type": "string"}}}}]),
        "/you": FakeMcpServer(tools=[search_tool("you-search", limit_prop="count")], server_name="fake-you", handlers={
            "you-search": lambda a: text_result(json.dumps({"results": {"web": [{"url": "https://you.example.net/a", "title": "You result", "snippets": ["text"]}]}}))}),
        "/tavily": FakeMcpServer(tools=[search_tool("tavily_search")], handlers={"tavily_search": tavily}, server_name="fake-tavily"),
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
