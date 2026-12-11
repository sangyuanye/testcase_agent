from __future__ import annotations

import argparse
import sys
from pathlib import Path

from testcase_agent.llm import LLMClient, load_settings
from testcase_agent.react import AgentFailure, run_agent
from testcase_agent.schema import dump_suite
from testcase_agent.tools import InputError, InputFiles


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else 0
    if args.command == "generate":
        return cmd_generate(args)
    if args.command == "serve":
        from testcase_agent.mcp_server import main as serve_main
        from testcase_agent.mcp_server import main_http

        if args.http:
            main_http(host=args.host, port=args.port, stateless=args.stateless)
        else:
            serve_main()
        return 0
    parser.print_help(sys.stderr)
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="testcase-agent",
        description="用 ReAct 和 LangGraph 根据需求文档与截图生成 JSON 测试用例。",
    )
    sub = parser.add_subparsers(dest="command")
    generate = sub.add_parser("generate", help="读取文档和截图，输出 JSON 测试用例")
    serve = sub.add_parser("serve", help="启动 MCP 服务，对外暴露 generate_testcases 工具")
    serve.add_argument(
        "--http", action="store_true",
        help="用 Streamable HTTP 启动（默认 stdio）。端点 /mcp",
    )
    serve.add_argument("--host", default="127.0.0.1", help="HTTP 监听地址，默认 127.0.0.1")
    serve.add_argument("--port", type=int, default=8085, help="HTTP 监听端口，默认 8085")
    serve.add_argument(
        "--stateless", action="store_true",
        help="HTTP 用无状态模式（默认 stateful/会话模式）",
    )
    generate.add_argument("--doc", action="append", default=[], help="需求文档，可重复。支持 md、txt、docx、pdf")
    generate.add_argument("--image", action="append", default=[], help="原型或页面截图，可重复。支持 png、jpg、webp")
    generate.add_argument("--out", help="把 JSON 写入该文件。标准输出仍会打印 JSON")
    generate.add_argument("--trace", help="把每一步 Thought / Action / Observation 写入 JSONL")
    generate.add_argument("--max-steps", type=int, default=8, help="ReAct 最大步数，默认 8")
    return parser


def cmd_generate(args: argparse.Namespace) -> int:
    if not args.doc and not args.image:
        print("至少传入一个 --doc 或 --image。", file=sys.stderr)
        return 2
    if args.max_steps < 1:
        print("max-steps 必须大于 0。", file=sys.stderr)
        return 2
    try:
        files = InputFiles.from_paths(list(args.doc), list(args.image))
    except InputError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    settings = load_settings()
    if not settings.api_key:
        print("缺少环境变量 OPENAI_API_KEY。", file=sys.stderr)
        return 2
    llm = LLMClient(settings.api_key, settings.base_url, settings.model)
    try:
        suite = run_agent(
            llm,
            files,
            max_steps=args.max_steps,
            trace_path=Path(args.trace) if args.trace else None,
        )
    except AgentFailure as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"写入结果失败：{exc}", file=sys.stderr)
        return 1

    text = dump_suite(suite)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


def _utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        isatty = getattr(stream, "isatty", None)
        if isatty is None or not isatty():
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8")
        except Exception:
            continue
