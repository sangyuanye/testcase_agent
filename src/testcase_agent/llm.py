from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from dotenv import load_dotenv

IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

VISION_SYSTEM = (
    "你是页面观察器。只根据截图输出 JSON，不要输出其它文字。"
    "字段：page_title, regions[{name, controls[{type, label, state}]}], visible_text[], notes[]。"
    "只描述看得见的内容。看不见的交互不要编造。"
)


class ChatModel(Protocol):
    def complete(self, messages: list[dict[str, Any]]) -> str: ...

    def describe_image(self, path: Path, focus: str | None = None) -> str: ...


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str | None
    model: str


def load_settings() -> Settings:
    load_dotenv()
    base_url = os.environ.get("OPENAI_BASE_URL", "").strip() or None
    model = os.environ.get("OPENAI_MODEL", "").strip() or "gpt-4o"
    return Settings(
        api_key=os.environ.get("OPENAI_API_KEY", "").strip(),
        base_url=base_url,
        model=model,
    )


def image_part(path: Path) -> dict[str, Any]:
    mime = IMAGE_MIME.get(path.suffix.lower(), "application/octet-stream")
    encoded = base64.standard_b64encode(path.read_bytes()).decode("ascii")
    return {
        "type": "image_url",
        "image_url": {"url": f"data:{mime};base64,{encoded}"},
    }


def message_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict):
                parts.append(str(part.get("text") or ""))
            else:
                parts.append(str(getattr(part, "text", "") or ""))
        return "".join(parts)
    return str(content)


class LLMClient:
    def __init__(self, api_key: str, base_url: str | None, model: str) -> None:
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise RuntimeError("需要安装 openai 包") from exc
        kwargs: dict[str, Any] = {"api_key": api_key, "timeout": 120}
        if base_url:
            kwargs["base_url"] = base_url
        self._client = OpenAI(**kwargs)
        self.model = model

    def complete(self, messages: list[dict[str, Any]]) -> str:
        response = self._client.chat.completions.create(
            model=self.model,
            messages=messages,
        )
        return message_text(response.choices[0].message.content).strip()

    def describe_image(self, path: Path, focus: str | None = None) -> str:
        instruction = "请描述这张原型或页面截图。"
        if focus:
            instruction += f"\n重点关注：{focus}"
        messages = [
            {"role": "system", "content": VISION_SYSTEM},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": instruction},
                    image_part(path),
                ],
            },
        ]
        return self.complete(messages)
