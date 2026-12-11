import json
from pathlib import Path

import httpx
import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from testcase_agent.schema import TestCaseSuite
from test_schema import sample_suite

import testcase_agent.mcp_server as mcp_module


class FakeLLM:
    """Drives the ReAct loop to a validated submit, recording image calls."""

    def __init__(self, doc: str) -> None:
        self._replies = [
            f'Thought: 读取需求\nAction: read_document\nAction Input: {{"path": {json.dumps(doc)}}}',
            "Thought: 提交用例\nAction: submit_testcases\nAction Input: "
            + json.dumps(sample_suite(), ensure_ascii=False),
        ]
        self.images: list[Path] = []

    def complete(self, messages):
        if not self._replies:
            raise RuntimeError("no replies left")
        return self._replies.pop(0)

    def describe_image(self, path, focus=None) -> str:
        self.images.append(path)
        return '{"page_title":"登录"}'


def _make_files(tmp_path: Path) -> tuple[str, str]:
    doc = tmp_path / "req.md"
    doc.write_text("用户可以登录", encoding="utf-8")
    image = tmp_path / "login.png"
    image.write_bytes(b"png")
    return str(doc), str(image)


@pytest.mark.asyncio
async def test_tool_is_registered():
    manager = mcp_module.mcp._tool_manager  # type: ignore[attr-defined]
    tool = manager.get_tool("generate_testcases")
    assert tool is not None
    schema = tool.parameters
    assert set(schema["properties"].keys()) == {"documents", "screenshots", "max_steps"}
    assert "documents" in schema.get("required", [])
    assert "screenshots" in schema.get("required", [])


@pytest.mark.asyncio
async def test_generate_returns_valid_suite(tmp_path: Path, monkeypatch):
    doc, image = _make_files(tmp_path)
    fake = FakeLLM(doc)
    monkeypatch.setattr(mcp_module, "_llm_factory", lambda: fake)

    async with create_connected_server_and_client_session(mcp_module.mcp) as session:
        result = await session.call_tool(
            "generate_testcases", {"documents": [doc], "screenshots": [image]}
        )

    assert result.isError is False
    suite = TestCaseSuite.model_validate(json.loads(result.content[0].text))
    assert suite.title == "登录"
    assert suite.cases[0].id == "TC-001"
    assert suite.sources.documents == [doc]
    assert suite.sources.screenshots == [image]


@pytest.mark.asyncio
async def test_generate_requires_input(tmp_path: Path, monkeypatch):
    doc, _ = _make_files(tmp_path)
    monkeypatch.setattr(mcp_module, "_llm_factory", lambda: FakeLLM(doc))

    async with create_connected_server_and_client_session(mcp_module.mcp) as session:
        result = await session.call_tool(
            "generate_testcases", {"documents": [], "screenshots": []}
        )

    assert result.isError is True or "至少传入" in result.content[0].text


@pytest.mark.asyncio
async def test_generate_missing_file_is_error(tmp_path: Path, monkeypatch):
    doc, _ = _make_files(tmp_path)
    monkeypatch.setattr(mcp_module, "_llm_factory", lambda: FakeLLM(doc))

    async with create_connected_server_and_client_session(mcp_module.mcp) as session:
        result = await session.call_tool(
            "generate_testcases", {"documents": [doc], "screenshots": ["nope.png"]}
        )

    assert result.isError is True or "错误" in result.content[0].text


def _http_app():
    from mcp.server.transport_security import TransportSecuritySettings

    from testcase_agent.mcp_server import build_server

    # Stateful (session) mode so initialize -> call_tool works; transport
    # security disabled because the in-process client isn't a real browser.
    return build_server(
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        )
    ).streamable_http_app()


@pytest.mark.asyncio
async def test_http_lists_generate_testcases(tmp_path: Path, monkeypatch):
    """The Streamable HTTP app exposes the same tool over /mcp."""
    doc, _image = _make_files(tmp_path)
    monkeypatch.setattr(mcp_module, "_llm_factory", lambda: FakeLLM(doc))
    app = _http_app()

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            headers={"Accept": "application/json, text/event-stream"},
        ) as client:
            init = await client.post("/mcp", json=_init_request())
            assert init.status_code == 200, init.text
            session = init.headers.get("Mcp-Session-Id")
            assert session
            tools = await client.post(
                "/mcp", json=_rpc(2, "tools/list", {}), headers={"Mcp-Session-Id": session}
            )
            assert tools.status_code == 200, tools.text
            names = [t["name"] for t in _rpc_result(tools)["tools"]]
            assert names == ["generate_testcases"]


@pytest.mark.asyncio
async def test_http_generate_returns_valid_suite(tmp_path: Path, monkeypatch):
    """A full initialize -> tools/call round-trip over HTTP returns the suite."""
    doc, image = _make_files(tmp_path)
    monkeypatch.setattr(mcp_module, "_llm_factory", lambda: FakeLLM(doc))
    app = _http_app()

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            headers={"Accept": "application/json, text/event-stream"},
        ) as client:
            init = await client.post("/mcp", json=_init_request())
            assert init.status_code == 200, init.text
            session = init.headers.get("Mcp-Session-Id")
            assert session
            hdrs = {"Mcp-Session-Id": session}
            await client.post("/mcp", json=_notify_initialized(), headers=hdrs)
            call = await client.post(
                "/mcp",
                json=_rpc(
                    3,
                    "tools/call",
                    {
                        "name": "generate_testcases",
                        "arguments": {"documents": [doc], "screenshots": [image]},
                    },
                ),
                headers=hdrs,
            )
            assert call.status_code == 200, call.text
            result = _rpc_result(call)
            assert result.get("isError") in (None, False)
            suite = TestCaseSuite.model_validate(json.loads(result["content"][0]["text"]))
            assert suite.title == "登录"
            assert suite.sources.documents == [doc]


def test_main_http_defaults_to_stateful(monkeypatch, tmp_path: Path):
    """The production HTTP entrypoint defaults to stateful (session) mode."""
    captured: dict = {}

    class _StubServer:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

        def run(self, transport: str) -> None:
            captured["transport"] = transport

    monkeypatch.setattr(mcp_module, "build_server", lambda **kwargs: _StubServer(**kwargs))
    mcp_module.main_http(host="127.0.0.1", port=8085)

    assert captured["stateless_http"] is False
    assert captured["transport"] == "streamable-http"


def _rpc(rpc_id: int, method: str, params: dict) -> dict:
    return {"jsonrpc": "2.0", "id": rpc_id, "method": method, "params": params}


def _init_request() -> dict:
    return _rpc(
        1,
        "initialize",
        {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "pytest-http", "version": "0"},
        },
    )


def _notify_initialized() -> dict:
    return {"jsonrpc": "2.0", "method": "notifications/initialized"}


def _rpc_result(response) -> dict:
    import json as _json

    body = response.content.decode("utf-8")
    if body.startswith("{"):
        return _json.loads(body)["result"]
    # SSE framing: take the first data: payload that carries a result.
    for line in body.splitlines():
        if line.startswith("data:"):
            payload = _json.loads(line[len("data:"):].strip())
            if "result" in payload:
                return payload["result"]
    raise AssertionError(f"no result in HTTP response: {body[:500]}")
