from __future__ import annotations

from typing import Callable

from mcp.server.fastmcp import FastMCP

from testcase_agent.llm import ChatModel, LLMClient, load_settings
from testcase_agent.react import AgentFailure, run_agent
from testcase_agent.schema import dump_suite
from testcase_agent.tools import InputError, InputFiles

INSTRUCTIONS = (
    "根据需求文档和原型截图生成 JSON 测试用例。"
    "调用 generate_testcases 传入文档与截图路径，得到带 schema 校验的用例。"
)


def build_server(**kwargs) -> FastMCP:
    """Build a FastMCP server and register the generate_testcases tool."""
    server = FastMCP(name="testcase-agent", instructions=INSTRUCTIONS, **kwargs)

    @ server.tool()
    def generate_testcases(
        documents: list[str],
        screenshots: list[str],
        max_steps: int = 8,
    ) -> str:
        """Generate JSON test cases from requirement documents and screenshots.

        Args:
            documents: 需求文档路径数组。支持 md、txt、docx、pdf。
            screenshots: 原型或页面截图路径数组。支持 png、jpg、jpeg、webp。
            max_steps: ReAct 最大步数，默认 8。

        Returns:
            符合 schema 的 JSON 测试用例（TestCaseSuite）字符串。
        """
        try:
            return _generate(documents, screenshots, max_steps)
        except (InputError, AgentFailure) as exc:
            return f"错误：{exc}"

    return server


# A single MCP stdio transport session can only be started once, so the server
# and the tool registration are created at import time and shared.
mcp = build_server()


def default_llm_factory() -> ChatModel:
    settings = load_settings()
    if not settings.api_key:
        raise InputError("缺少环境变量 OPENAI_API_KEY。")
    return LLMClient(settings.api_key, settings.base_url, settings.model)


def set_llm_factory(factory: Callable[[], ChatModel] | None) -> None:
    """Override how the chat model is built. Pass None to restore the default."""
    global _llm_factory
    _llm_factory = factory if factory is not None else default_llm_factory


_llm_factory: Callable[[], ChatModel] = default_llm_factory


def _generate(documents: list[str], screenshots: list[str], max_steps: int) -> str:
    if not documents and not screenshots:
        raise InputError("至少传入一个文档或截图路径。")
    files = InputFiles.from_paths(documents, screenshots)

    llm = _llm_factory()
    suite = run_agent(llm, files, max_steps=max_steps)
    return dump_suite(suite)


def main() -> None:
    # MCP JSON-RPC lives on stdio, so progress lines must stay on stderr.
    mcp.run("stdio")


def main_http(
    host: str = "127.0.0.1",
    port: int = 8085,
    *,
    stateless: bool = False,
    json_response: bool = True,
) -> None:
    """Serve MCP over Streamable HTTP (uvicorn on host:port, endpoint /mcp).

    Defaults to stateful (session) mode: the client sends ``initialize`` first,
    receives an ``Mcp-Session-Id`` header, and echoes it on subsequent requests.
    Pass ``stateless=True`` for a sessionless request/response server.
    """
    server = build_server(
        host=host,
        port=port,
        stateless_http=stateless,
        json_response=json_response,
    )
    server.run("streamable-http")
