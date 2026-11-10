"""本地 stdio MCP 测试服务（仅供单测与端到端验证）。"""

import sys

from mcp.server.fastmcp import FastMCP

app = FastMCP("fixture")


@app.tool()
def echo(text: str) -> str:
    """原样返回文本。"""
    return text


@app.tool()
def add(a: int, b: int) -> int:
    """两数相加。"""
    return a + b


if __name__ == "__main__":
    if "--http" in sys.argv:
        # 仅测试用：以 streamable-http 监听本地端口，验证 HTTP 传输。
        app.settings.host = "127.0.0.1"
        app.settings.port = int(sys.argv[sys.argv.index("--http") + 1])
        app.run(transport="streamable-http")
    else:
        app.run()
