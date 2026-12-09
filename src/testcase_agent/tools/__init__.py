from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

DOC_SUFFIXES = {".md", ".txt", ".docx", ".pdf"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


class InputError(Exception):
    """User input cannot be used. The CLI should exit before calling the model."""


class ToolError(Exception):
    """A tool call failed. The ReAct loop feeds this back as an Observation."""


@dataclass(frozen=True)
class InputFiles:
    documents: tuple[tuple[str, Path], ...]
    screenshots: tuple[tuple[str, Path], ...]

    @classmethod
    def from_paths(cls, documents: list[str], screenshots: list[str]) -> InputFiles:
        return cls(
            documents=tuple(_collect(documents, DOC_SUFFIXES, "文档")),
            screenshots=tuple(_collect(screenshots, IMAGE_SUFFIXES, "截图")),
        )

    def match_document(self, given: str) -> Path:
        return _match(given, self.documents)

    def match_screenshot(self, given: str) -> Path:
        return _match(given, self.screenshots)


def _collect(raw_paths: list[str], suffixes: set[str], kind: str) -> list[tuple[str, Path]]:
    items: list[tuple[str, Path]] = []
    for raw in raw_paths:
        path = Path(raw).expanduser()
        try:
            resolved = path.resolve()
        except OSError as exc:
            raise InputError(f"无法解析{kind}路径：{raw}") from exc
        if not resolved.is_file():
            raise InputError(f"找不到{kind}：{raw}")
        if resolved.suffix.lower() not in suffixes:
            allowed = ", ".join(sorted(suffixes))
            raise InputError(f"不支持的{kind}类型 {resolved.suffix}：{raw}。可用类型：{allowed}")
        items.append((raw, resolved))
    return items


def _match(given: str, items: tuple[tuple[str, Path], ...]) -> Path:
    given_path = Path(given).expanduser()
    try:
        resolved = given_path.resolve()
    except OSError:
        resolved = given_path
    exact = [path for raw, path in items if raw == given or str(path) == given or path == resolved]
    if exact:
        return exact[0]
    by_name = [path for _, path in items if path.name == given_path.name]
    if len(by_name) == 1:
        return by_name[0]
    if len(by_name) > 1:
        raise ToolError(f"路径不明确：{given}")
    raise ToolError(f"不允许读取该路径：{given}。只能读取本次命令传入的文件。")


def require_path(payload: Any) -> str:
    if not isinstance(payload, dict):
        raise ToolError("Action Input 必须是 JSON 对象。")
    raw = payload.get("path")
    if not isinstance(raw, str) or not raw.strip():
        raise ToolError("缺少 path。")
    return raw.strip()


@dataclass
class ToolResult:
    observation: str
    suite: Any = None
    done: bool = False


def execute_tool(name: str, payload: Any, files: InputFiles, llm: Any) -> ToolResult:
    # Imported lazily so tool modules can import InputFiles from this package.
    from testcase_agent.tools.analyze_screenshot import analyze_screenshot
    from testcase_agent.tools.read_document import read_document
    from testcase_agent.tools.validate_cases import submit_testcases

    if name == "read_document":
        return ToolResult(read_document(payload, files))
    if name == "analyze_screenshot":
        return ToolResult(analyze_screenshot(payload, files, llm))
    if name == "submit_testcases":
        suite, error = submit_testcases(payload)
        if error:
            return ToolResult(error)
        count = len(suite.cases)
        return ToolResult(f"已接受 {count} 条测试用例。", suite=suite, done=True)
    raise ToolError(
        "未知工具："
        f"{name}。可用工具：read_document、analyze_screenshot、submit_testcases。"
    )
