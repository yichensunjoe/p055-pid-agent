# 自定义模型 API

P&ID-Agent 网页内置 Agent 支持任意 OpenAI-compatible 模型服务。用户可以在右侧 **自定义模型 API** 面板填写：

- Base URL，可包含主机、端口和 `/v1` 路径；
- API Key，本地无鉴权服务可留空；
- Model，必须使用服务端实际识别的模型名称；
- Timeout，范围 10～600 秒。

示例：

```text
Base URL: http://127.0.0.1:11434/v1
API Key:  留空
Model:    qwen3.6:35b
```

云端兼容服务示例：

```text
Base URL: https://provider.example.com/v1
API Key:  sk-...
Model:    provider-model-name
```

## 连接测试

点击 **测试连接** 后，后端优先请求：

```text
{base_url}/models
```

如果供应商没有实现模型列表接口并返回 404 或 405，P&ID-Agent 会改用一次最小 `/chat/completions` 请求验证模型调用能力。

测试结果会显示：

- 连接是否成功；
- 指定模型是否出现在模型列表中；
- 使用的测试方式；
- 请求耗时；
- 鉴权、超时或连接错误。

## 模型验收矩阵

`POST /api/v2/acceptance/model-matrix` 对每个候选模型先调用与连接测试相同的最小 completion，再运行同一 corpus；不是只检查 `/models` 能否列出名称。最小验证失败时不会执行任何场景，也不会形成通过结论。

报告的 `minimum_completion` 明确记录 `ok / method / model_available / available_model_count / latency_ms / message`。默认场景为新增并连接、移动、替换、重连和连接感知删除；可额外启用 30～50 元素的复杂整图，包含真实端口、OPC、第二介质和仪表测点检查。复杂场景在规划前提供已存在的目标图纸、四个反向 OPC、唯一 `connection_id` 和固定元素 ID；模型只规划当前图事务，不能虚构跨图目标。每个场景重复至少 3 次且全部通过后，`accepted` 才为真。局部修复另记录 `attempts / issue_codes / convergence_rate`，大型图面另由既有 500 元素浏览器性能验收覆盖。

获得明确授权并配置目标 provider 后，可用 CLI 执行同一矩阵；密钥通过环境变量名引用，不放进命令行：

```bash
PYTHONPATH=backend python -m agentcad.cli model-matrix \
  --base-url "$PID_AGENT_LLM_BASE_URL" \
  --model "$PID_AGENT_LLM_MODEL" \
  --api-key-env PID_AGENT_MATRIX_API_KEY \
  --repetitions 3 \
  --provider-retries 1 \
  --include-complex-diagram \
  --output reports/model-matrix-candidate.json
```

`--provider-retries` 只对可重试的瞬时 planner/provider 连接失败生效，模型语义 replan 次数仍由 `--max-replans` 单独计数，不能用它绕过真实模型失败。历史报告中的 `accepted=true` 不能脱离 schema 和 corpus 单独继承：缺少 typed `minimum_completion`，或只有 15 个局部场景而未含复杂整图的 18 个场景，均不构成当前 C6 正式资格。旧证据必须经当前模型重新执行，不能离线补写字段。

## 密钥处理

API Key：

- 只保存在当前网页组件的内存状态；
- 只随“测试连接”或“生成并应用”请求发送；
- 不写入 SQLite 文档数据库；
- 不写入浏览器 localStorage；
- 不包含在成功响应或结构化错误响应中。

关闭或刷新页面后，需要重新输入 API Key。

## 环境变量模式

也可以不在网页填写连接信息，改为在服务端设置：

```bash
export PID_AGENT_LLM_BASE_URL=http://127.0.0.1:11434/v1
export PID_AGENT_LLM_MODEL=qwen3.6:35b
export PID_AGENT_LLM_API_KEY=optional
```

网页字段优先于环境变量。通过 MCP 使用外部 Agent 时，不需要填写网页中的自定义模型 API。

## Kimi CLI 受管登录后端

如果本机已经通过 `kimi login` 完成受管登录，可以复用这套凭据运行模型矩阵，不必再向 P&ID-Agent 提供一份 API Key。K2.8 Preview 对应模型 ID `kimi-for-coding`；直接在 Kimi CLI 中使用时，完整别名是 `kimi-code/kimi-for-coding`。

```bash
PYTHONPATH=backend KIMI_MODEL_THINKING_EFFORT=max python -m agentcad.cli model-matrix \
  --base-url https://api.kimi.com/coding/v1 \
  --model kimi-for-coding \
  --backend kimi-cli \
  --thinking-level max \
  --repetitions 3 \
  --include-complex-diagram \
  --output reports/model-matrix-kimi-k28.json
```

- `provider_backend="kimi_cli"` 明确记录实际调用方式，不冒充 OpenAI HTTP 请求；报告同时记录 `thinking_level="max"`。
- 最小生成、语义规划与重规划都通过 Kimi CLI 的真实模型完成，随后仍由既有语义编译、事务和图面校验决定场景是否通过。
- 受管凭据由 Kimi CLI 管理，不放入命令行、P&ID 数据库、浏览器存储或验收报告。运行前先用 `kimi --model kimi-code/kimi-for-coding --output-format text --prompt '只回复 OK'` 做最小真实验证；仅能看到模型列表不代表能够生成。
- `KIMI_MODEL_THINKING_EFFORT=max` 是 Kimi CLI 的思考强度配置；`--thinking-level max` 同时把配置写入矩阵报告。K2.8 Preview 支持 `low / high / max`。
