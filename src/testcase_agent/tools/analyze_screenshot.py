from __future__ import annotations

from testcase_agent.llm import ChatModel
from testcase_agent.tools import InputFiles, ToolError, require_path


def analyze_screenshot(payload: object, files: InputFiles, llm: ChatModel) -> str:
    if not isinstance(payload, dict):
        raise ToolError("Action Input 必须是 JSON 对象。")
    path_value = require_path(payload)
    path = files.match_screenshot(path_value)
    if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise ToolError(f"不支持的截图类型：{path.suffix}")
    focus = payload.get("focus")
    focus_text = focus.strip() if isinstance(focus, str) and focus.strip() else None
    try:
        text = llm.describe_image(path, focus_text).strip()
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(f"截图观察失败：{exc}") from exc
    if not text:
        raise ToolError("截图观察结果为空。")
    return f"路径：{path_value}\n{text}"
