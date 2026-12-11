# 测试用例生成 Agent

ReAct agent。读取需求文档和原型截图，用 LangGraph 驱动 Thought / Action / Observation 循环，输出 JSON 测试用例。

提供两种调用方式：

- **CLI**：`python -m testcase_agent generate ...`，一次性生成。
- **MCP 服务**：`python -m testcase_agent serve`，以 stdio MCP 服务暴露 `generate_testcases` 工具，供 Claude Desktop / Qwen Code 等宿主 Agent 调用。加 `--http` 改为 Streamable HTTP 服务（端点 `/mcp`）。

图有两个节点：

- `agent`：调用视觉模型，解析一轮 Thought 和 Action
- `tools`：执行 `read_document`、`analyze_screenshot` 或 `submit_testcases`，把结果写回 Observation

`submit_testcases` 通过 schema 校验后结束。校验失败或工具报错会作为 Observation 回到 `agent`。步数用完仍未提交成功时，命令以非 0 退出。

```mermaid
flowchart TD
  startNode[START] --> agent[agent]
  agent --> tools[tools]
  tools -->|继续| agent
  tools -->|校验通过或步数用尽| endNode[END]
```

工具只能读取本次命令传入的文件。

## 安装

需要 Python 3.11 及以上。

```bash
pip install -e ".[dev]"
```

核心依赖包括 `mcp>=1.0,<2`（MCP 服务）和 `langgraph`（ReAct 循环）。

复制环境变量文件并填入密钥。模型需要能读图，例如 `gpt-4o` 或 `qwen-vl-max`。使用兼容 OpenAI 的服务时设置 `OPENAI_BASE_URL`。

```bash
copy .env.example .env
```

## 生成用例

```bash
python -m testcase_agent generate \
  --doc docs/login.md \
  --image shots/login.png \
  --out cases.json \
  --trace trace.jsonl
```

`--doc` 和 `--image` 可以重复。文档支持 `.md`、`.txt`、`.docx`、`.pdf`。截图支持 `.png`、`.jpg`、`.jpeg`、`.webp`。

标准输出是 JSON。`--out` 再写一份文件。`--trace` 把每一步写成一行 JSON，包含 `thought`、`action`、`action_input`、`observation`。`--max-steps` 默认 8。

进度打印在标准错误，避免污染 JSON。

## 作为 MCP 服务运行

MCP 服务暴露一个 `generate_testcases` 工具，内部走同一套 ReAct 循环。支持两种传输：

**stdio（默认）**——由宿主通过 stdin/stdout 启动：

```bash
python -m testcase_agent serve
```

**Streamable HTTP**——常驻 HTTP 服务，端点 `POST /mcp`（默认 `http://127.0.0.1:8085/mcp`）：

```bash
python -m testcase_agent serve --http --host 127.0.0.1 --port 8085
```

HTTP 模式默认为**有状态（stateful / 会话）**：客户端先发 `initialize`，从响应头拿到 `Mcp-Session-Id`，后续请求都带上该头；不带该头会被 400 拒绝。客户端请求需带 `Accept: application/json, text/event-stream`。如需无状态的请求/响应服务，加 `--stateless`。本地地址自动启用 DNS 重绑定防护，仅放行 localhost。

工具参数：

- `documents`（必填）：需求文档路径数组，支持 `.md`、`.txt`、`.docx`、`.pdf`。
- `screenshots`（必填）：原型或页面截图路径数组，支持 `.png`、`.jpg`、`.jpeg`、`.webp`。
- `max_steps`（可选，默认 8）：ReAct 最大步数。

返回符合 schema 的 JSON 测试用例字符串；缺少输入、文件不存在或步数用尽时返回 `错误：...`。

在 MCP 客户端里注册（`mcp.json`）：

```json
{
  "mcpServers": {
    "testcase-agent": {
      "command": "python",
      "args": ["-m", "testcase_agent", "serve"]
    }
  }
}
```

进度信息打印在标准错误，标准输出只承载 MCP JSON-RPC。

HTTP 模式下，客户端直接连远程端点：

```json
{
  "mcpServers": {
    "testcase-agent": {
      "url": "http://127.0.0.1:8085/mcp"
    }
  }
}
```

## JSON 字段

顶层：

- `title`：功能名称
- `summary`：覆盖范围
- `sources.documents` / `sources.screenshots`：本次命令传入的路径
- `assumptions`：文档和截图都没有证实的假设
- `cases`：用例列表

每条用例：

- `id`：`TC-001` 这种递增编号
- `title`、`module`
- `type`：`functional`、`ui`、`boundary`、`negative`、`exception`
- `priority`：`P0`、`P1`、`P2`、`P3`
- `preconditions`：字符串数组
- `steps`：`step`、`action`、`expected`
- `test_data`：对象
- `expected_result`
- `related_requirement`：对应的需求原文

用例语言跟随需求文档。

## 测试

```bash
pytest
```

测试使用假的模型回复，不会请求网络。
