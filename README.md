# 测试用例生成 Agent

命令行 ReAct agent。读取需求文档和原型截图，用 LangGraph 驱动 Thought / Action / Observation 循环，输出 JSON 测试用例。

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
