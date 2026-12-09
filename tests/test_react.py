import json
from pathlib import Path

import pytest

from testcase_agent.react import AgentFailure, build_graph, parse_react_output, run_agent
from testcase_agent.tools import InputFiles
from test_schema import sample_suite


class FakeLLM:
    def __init__(self, replies: list[str], image_note: str = "页面：登录") -> None:
        self.replies = list(replies)
        self.image_note = image_note
        self.calls: list[list[dict]] = []
        self.images: list[Path] = []

    def complete(self, messages):
        self.calls.append(messages)
        if not self.replies:
            raise RuntimeError("no replies left")
        return self.replies.pop(0)

    def describe_image(self, path, focus=None):
        self.images.append(path)
        return self.image_note


def test_parse_fenced_action_and_raw_suite():
    fenced = """
Thought: 先读文档
还需要路径
Action: read_document
Action Input:
```json
{"path": "req.md"}
```
"""
    parsed = parse_react_output(fenced)
    assert parsed.error is None
    assert parsed.action == "read_document"
    assert parsed.action_input == {"path": "req.md"}
    assert "还需要路径" in parsed.thought

    raw = parse_react_output('说明\n{"title":"登录","cases":[]}')
    assert raw.action == "submit_testcases"
    assert raw.action_input["title"] == "登录"

    broken = parse_react_output("Thought: x\nAction: read_document\nAction Input: {bad")
    assert broken.action == "read_document"
    assert broken.error


def test_parse_fullwidth_labels():
    parsed = parse_react_output('Thought：看截图\nAction：analyze_screenshot\nAction Input：{"path": "a.png"}')
    assert parsed.action == "analyze_screenshot"
    assert parsed.action_input["path"] == "a.png"


def test_graph_has_agent_and_tools(tmp_path: Path):
    doc = tmp_path / "req.md"
    doc.write_text("用户可以登录", encoding="utf-8")
    files = InputFiles.from_paths([str(doc)], [])
    graph = build_graph(FakeLLM(["Thought: x\nAction: read_document\nAction Input: {}"]), files)
    assert {"agent", "tools"} <= set(graph.get_graph().nodes)


def test_react_loop_submits_after_tool_observations(tmp_path: Path):
    doc = tmp_path / "req.md"
    image = tmp_path / "login.png"
    doc.write_text("用户可以登录", encoding="utf-8")
    image.write_bytes(b"png")
    files = InputFiles.from_paths([str(doc)], [str(image)])
    valid = sample_suite()
    invalid = {"title": "登录", "cases": []}
    llm = FakeLLM(
        [
            f'Thought: 读取需求\nAction: read_document\nAction Input: {{"path": {json.dumps(str(doc))}}}',
            f'Thought: 看页面\nAction: analyze_screenshot\nAction Input: {{"path": {json.dumps(str(image))}}}',
            "Thought: 先交一版\nAction: submit_testcases\nAction Input: " + json.dumps(invalid, ensure_ascii=False),
            "Thought: 补全用例\nAction: submit_testcases\nAction Input: " + json.dumps(valid, ensure_ascii=False),
        ],
        image_note="PAGE_TITLE=登录页",
    )
    trace = tmp_path / "trace.jsonl"
    suite = run_agent(llm, files, max_steps=8, trace_path=trace)

    assert suite.cases[0].related_requirement == "用户可以登录"
    assert suite.sources.documents == [str(doc)]
    assert suite.sources.screenshots == [str(image)]
    assert len(llm.calls) == 4
    history = json.dumps(llm.calls[1], ensure_ascii=False)
    assert "用户可以登录" in history
    assert "PAGE_TITLE=登录页" in json.dumps(llm.calls[2], ensure_ascii=False)
    assert "校验失败" in json.dumps(llm.calls[3], ensure_ascii=False)
    assert isinstance(llm.calls[0][-1]["content"], list)
    lines = trace.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 4
    assert json.loads(lines[0])["action"] == "read_document"


def test_unknown_tool_stops_at_max_steps(tmp_path: Path):
    doc = tmp_path / "req.md"
    doc.write_text("用户可以登录", encoding="utf-8")
    files = InputFiles.from_paths([str(doc)], [])
    reply = 'Thought: 试一下\nAction: nope\nAction Input: {}'
    llm = FakeLLM([reply, reply])
    with pytest.raises(AgentFailure, match="最大步数"):
        run_agent(llm, files, max_steps=2)
    assert len(llm.calls) == 2


def test_submit_on_last_step_succeeds(tmp_path: Path):
    doc = tmp_path / "req.md"
    doc.write_text("用户可以登录", encoding="utf-8")
    files = InputFiles.from_paths([str(doc)], [])
    llm = FakeLLM(
        [
            "Thought: 直接提交\nAction: submit_testcases\nAction Input: "
            + json.dumps(sample_suite(), ensure_ascii=False)
        ]
    )
    suite = run_agent(llm, files, max_steps=1)
    assert suite.title == "登录"
    assert len(llm.calls) == 1
