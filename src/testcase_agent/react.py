from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from testcase_agent.llm import ChatModel, image_part
from testcase_agent.prompts import SYSTEM_PROMPT
from testcase_agent.schema import TestCaseSuite
from testcase_agent.tools import InputFiles, ToolError, execute_tool

_FENCE = re.compile(r"```(?:\w+)?\s*(.*?)\s*```", re.DOTALL)


class AgentFailure(Exception):
    """The graph stopped without a valid test-case suite."""

    def __init__(self, message: str, trace: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.trace = trace or []


@dataclass
class ParsedAction:
    thought: str
    action: str | None
    action_input: Any
    error: str | None = None


class AgentState(TypedDict, total=False):
    messages: list[dict[str, Any]]
    step: int
    max_steps: int
    pending: dict[str, Any]
    done: bool
    error: str | None
    suite: dict[str, Any] | None
    trace: list[dict[str, Any]]


def parse_react_output(text: str) -> ParsedAction:
    raw = _strip_wrapping_fence(text.strip())
    thought_lines: list[str] = []
    input_lines: list[str] = []
    action: str | None = None
    mode: str | None = None

    for line in raw.splitlines():
        thought_rest = _split_label(line, "Thought")
        action_rest = _split_label(line, "Action")
        input_rest = _split_label(line, "Action Input")
        if input_rest is not None:
            mode = "input"
            if input_rest:
                input_lines.append(input_rest)
            continue
        if action_rest is not None and mode != "input":
            mode = "action"
            action = action_rest.strip().strip("`").rstrip(".").strip() or None
            continue
        if thought_rest is not None and mode != "input" and action is None:
            mode = "thought"
            thought_lines.append(thought_rest)
            continue
        if mode == "thought":
            thought_lines.append(line)
        elif mode == "input":
            input_lines.append(line)

    thought = "\n".join(thought_lines).strip()
    if action:
        body = "\n".join(input_lines).strip()
        if not body:
            return ParsedAction(thought, action, None, "缺少 Action Input。请提供 JSON 对象。")
        try:
            payload = extract_json(body)
        except ValueError:
            return ParsedAction(thought, action, None, "Action Input 不是合法 JSON。")
        return ParsedAction(thought, action, payload, None)

    try:
        payload = extract_json(raw)
    except ValueError:
        payload = None
    if isinstance(payload, dict) and "cases" in payload:
        return ParsedAction(thought, "submit_testcases", payload, None)
    return ParsedAction(
        thought,
        None,
        None,
        "无法解析模型输出。请严格使用 Thought / Action / Action Input。",
    )


def extract_json(text: str) -> Any:
    stripped = text.strip()
    fence = _FENCE.search(stripped)
    if fence:
        stripped = fence.group(1).strip()
    start = next((index for index, char in enumerate(stripped) if char in "{["), None)
    if start is None:
        raise ValueError("no json")
    try:
        value, _ = json.JSONDecoder().raw_decode(stripped[start:])
    except json.JSONDecodeError as exc:
        raise ValueError("invalid json") from exc
    return value


def build_task(files: InputFiles) -> str:
    lines = ["请根据以下材料生成 JSON 测试用例。"]
    if files.documents:
        lines.append("需求文档：")
        lines.extend(f"- {raw}" for raw, _ in files.documents)
    else:
        lines.append("没有需求文档。")
    if files.screenshots:
        lines.append("原型或页面截图：")
        lines.extend(f"- {raw}" for raw, _ in files.screenshots)
    else:
        lines.append("没有截图。")
    lines.append("先读取全部文档，再观察全部截图，然后提交测试用例。")
    return "\n".join(lines)


def user_content(task: str, files: InputFiles) -> str | list[dict[str, Any]]:
    if not files.screenshots:
        return task
    parts: list[dict[str, Any]] = [{"type": "text", "text": task}]
    for raw, path in files.screenshots:
        parts.append({"type": "text", "text": f"截图：{raw}"})
        parts.append(image_part(path))
    return parts


def build_graph(
    llm: ChatModel,
    files: InputFiles,
    on_step: Any | None = None,
):
    """Compile the ReAct loop.

    ``agent`` asks the model for one Thought/Action. ``tools`` runs that
    action and writes the Observation. Edges return to ``agent`` until
    submit_testcases validates or the step budget is spent.
    """

    def agent_node(state: AgentState) -> dict[str, Any]:
        step = state.get("step", 0)
        max_steps = state["max_steps"]
        if step >= max_steps:
            return {
                "error": _step_limit_message(max_steps),
            }
        try:
            reply = llm.complete(state["messages"])
        except Exception as exc:
            event = _event(step + 1, "", "", None, f"模型调用失败：{exc}", "")
            return {
                "error": f"模型调用失败：{exc}",
                "step": step + 1,
                "trace": _append_trace(state, event, on_step),
            }
        parsed = parse_react_output(reply)
        messages = list(state["messages"])
        messages.append({"role": "assistant", "content": reply})
        return {
            "messages": messages,
            "step": step + 1,
            "pending": {
                "thought": parsed.thought,
                "action": parsed.action,
                "action_input": parsed.action_input,
                "error": parsed.error,
                "raw": reply,
            },
        }

    def tools_node(state: AgentState) -> dict[str, Any]:
        pending = state.get("pending") or {}
        step = state.get("step", 0)
        if pending.get("error") or not pending.get("action"):
            observation = pending.get("error") or "无法解析动作。"
            done = False
            suite = None
        else:
            try:
                result = execute_tool(str(pending["action"]), pending.get("action_input"), files, llm)
            except ToolError as exc:
                observation = str(exc)
                done = False
                suite = None
            else:
                observation = result.observation
                done = result.done
                suite = result.suite.model_dump(mode="json") if result.suite is not None else None

        messages = list(state["messages"])
        error: str | None = None
        if done:
            pass
        else:
            messages.append({"role": "user", "content": f"Observation: {observation}"})
            if step >= state["max_steps"]:
                error = _step_limit_message(state["max_steps"])
        event = _event(
            step,
            str(pending.get("thought") or ""),
            str(pending.get("action") or ""),
            pending.get("action_input"),
            observation,
            str(pending.get("raw") or ""),
        )
        return {
            "messages": messages,
            "done": done,
            "error": error,
            "suite": suite,
            "trace": _append_trace(state, event, on_step),
        }

    def route_after_agent(state: AgentState) -> Literal["tools", "__end__"]:
        if state.get("error"):
            return END
        return "tools"

    def route_after_tools(state: AgentState) -> Literal["agent", "__end__"]:
        if state.get("done") or state.get("error"):
            return END
        return "agent"

    graph = StateGraph(AgentState)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", tools_node)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", route_after_agent)
    graph.add_conditional_edges("tools", route_after_tools)
    return graph.compile()


def run_agent(
    llm: ChatModel,
    files: InputFiles,
    *,
    max_steps: int = 8,
    trace_path: Path | None = None,
) -> TestCaseSuite:
    if max_steps < 1:
        raise AgentFailure("max_steps 必须大于 0。")
    trace_file = None
    if trace_path is not None:
        trace_path.parent.mkdir(parents=True, exist_ok=True)
        trace_file = trace_path.open("w", encoding="utf-8")

    def on_step(event: dict[str, Any]) -> None:
        action = event.get("action") or "-"
        print(f"step {event['step']} action={action}", file=sys.stderr, flush=True)
        if trace_file is not None:
            trace_file.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
            trace_file.flush()

    graph = build_graph(llm, files, on_step)
    initial: AgentState = {
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content(build_task(files), files)},
        ],
        "step": 0,
        "max_steps": max_steps,
        "done": False,
        "error": None,
        "suite": None,
        "trace": [],
    }
    try:
        final = graph.invoke(initial, config={"recursion_limit": max_steps * 2 + 5})
    finally:
        if trace_file is not None:
            trace_file.close()

    trace = list(final.get("trace") or [])
    if final.get("error"):
        raise AgentFailure(str(final["error"]), trace)
    suite_payload = final.get("suite")
    if not suite_payload:
        raise AgentFailure("未生成测试用例。", trace)
    payload = dict(suite_payload)
    payload["sources"] = {
        "documents": [raw for raw, _ in files.documents],
        "screenshots": [raw for raw, _ in files.screenshots],
    }
    return TestCaseSuite.model_validate(payload)


def _strip_wrapping_fence(text: str) -> str:
    match = re.fullmatch(r"```(?:\w+)?\s*(.*?)\s*```", text, re.DOTALL)
    if match:
        return match.group(1).strip()
    return text


def _split_label(line: str, label: str) -> str | None:
    for separator in (":", "："):
        prefix = f"{label}{separator}"
        if line.startswith(prefix):
            return line[len(prefix) :]
    return None


def _step_limit_message(max_steps: int) -> str:
    return f"已达到最大步数 {max_steps}，未提交通过校验的测试用例。"


def _event(
    step: int,
    thought: str,
    action: str,
    action_input: Any,
    observation: str,
    raw: str,
) -> dict[str, Any]:
    return {
        "step": step,
        "thought": thought,
        "action": action,
        "action_input": action_input,
        "observation": observation,
        "raw": raw,
    }


def _append_trace(
    state: AgentState,
    event: dict[str, Any],
    on_step: Any | None,
) -> list[dict[str, Any]]:
    if on_step is not None:
        on_step(event)
    return list(state.get("trace") or []) + [event]
