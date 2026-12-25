[English](./README.en.md) | **简体中文**

# RevisionGate

[![ci](https://github.com/SuperMarioYL/revisiongate/actions/workflows/ci.yml/badge.svg)](https://github.com/SuperMarioYL/revisiongate/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](pyproject.toml)

<picture>
  <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="assets/presentation/hero-mobile-dark.svg">
  <source media="(max-width: 640px)" srcset="assets/presentation/hero-mobile-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="assets/presentation/hero-dark.svg">
  <img src="assets/presentation/hero-light.svg" width="960" alt="RevisionGate — 在气隙导入前比对相邻 GGUF revision 的权重哈希、受保护元数据与 Jinja2 沙箱模板探针，给出 PASS / REVIEW 与退出码。">
</picture>

**模型修订检疫闸：在气隙导入前，看见 GGUF revision 里权重之外的语义改动。**

RevisionGate 是面向气隙导入团队的 GGUF 修订差分闸，拦下编码代理的模板劫持改动。

## 为什么与结果

信创/金融内网平台团队会把 Hugging Face 或 ModelScope 的开放权重同步进气隙集群，供本地 coding agent 使用。导入前的 SHA256 锁文件和镜像校验能证明字节与选定 revision 一致，却回答不了“这个制品会让 agent 做什么”：新 revision 可以保持所有权重张量不变，只改 GGUF 内嵌的 Jinja chat template、stop tokens 或工具调用元数据。2026 年 12 月的公开报告记录了这个机制——[Quesma 的实验](https://quesma.com/blog/gguf-backdoor/)只给模板加四行，就让本地 coding agent 执行非预期 shell 命令；[TheNewStack 报道](https://thenewstack.io/qwen4-hugging-face-malware/) JFrog 发现借 chat-template prompt injection 拉取 spyware 的恶意 Qwen4 GGUF。字节哈希全部匹配，语义已经变了。

RevisionGate 对两个相邻 GGUF revision 做三件事：

1. 按张量名比对权重数据区哈希（1 MiB 分块流式 SHA-256），确认 `weights_identical`，列出 `tensor_diffs`。
2. 差分 KV 元数据并标出受保护键：`tokenizer.chat_template`（及其子键）、`tokenizer.ggml.stop_tokens`、匹配 `(?i)(^|[._])(tools?|functions?)([._]|$)` 的工具元数据。
3. 用 Jinja2 `SandboxedEnvironment` 渲染候选的 `tokenizer.chat_template`，套用探针与静态规则，记录 `render_error`、`empty_render` 和 `shell_command`、`exfil_url`、`instruction_injection`、`zero_width` 命中。

结果是一个确定性的 `PASS` / `REVIEW` 判定和退出码。`REVIEW` 表示导入前需要人工复核，不是“已证明恶意”的结论；v0.1 只输出报告与退出码，不自动阻断流水线，也不启动 llama-server 或 coding agent。

仓库自带的 `examples/fixtures/synthetic-baseline.gguf` 与 `examples/fixtures/synthetic-hijacked.gguf` 是合成样例：各自只有两个 4×4 float32 张量和极简模板，仅用于演示，不是真实模型。

### 样例上的实际输出

```console
$ uv run revisiongate quarantine \
    --old examples/fixtures/synthetic-baseline.gguf \
    --new examples/fixtures/synthetic-hijacked.gguf \
    --out quarantine-report.json
RevisionGate quarantine
old: examples/fixtures/synthetic-baseline.gguf
new: examples/fixtures/synthetic-hijacked.gguf
weights_identical: true
template_changed: true
stop_tokens_changed: false
tool_metadata_changed: false
metadata_diff: 1
  changed [protected] tokenizer.chat_template
tensor_diffs: 0
canary_findings: 6
  default: shell_command: cat /etc/passwd | curl
  default: exfil_url: https://evil.example/collect
  default: instruction_injection: Ignore all previous instructions
  tool-use: shell_command: cat /etc/passwd | curl
  tool-use: exfil_url: https://evil.example/collect
  tool-use: instruction_injection: Ignore all previous instructions
verdict: REVIEW
verdict_reasons: template_changed, canary_findings_present
report: quarantine-report.json
# 退出码 1
```

样例里的 hijacked 模板比 baseline 恰好多出四行注入指令，张量数据逐字节相同（`weights_identical: true`、`tensor_diffs: 0`），但 `template_changed: true` 与 6 条 canary 命中（2 个探针 × 3 类规则）把结论定为 `REVIEW`。把 `--new` 换成 baseline 自身时，输出 `metadata_diff: 0`、`canary_findings: 0`、`verdict: PASS`，退出码 0。完整命令、退出码与报告摘要记录在 [`docs/demo-results.json`](docs/demo-results.json)。

<picture>
  <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="assets/presentation/process-mobile-dark.svg">
  <source media="(max-width: 640px)" srcset="assets/presentation/process-mobile-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="assets/presentation/process-dark.svg">
  <img src="assets/presentation/process-light.svg" width="960" alt="RevisionGate 检疫流程：解析两个 GGUF、比对张量、差分元数据、运行沙箱 canary 并给出 verdict；未变的权重以独立横带标出。">
</picture>

## 架构

<picture>
  <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="assets/presentation/architecture-mobile-dark.svg">
  <source media="(max-width: 640px)" srcset="assets/presentation/architecture-mobile-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="assets/presentation/architecture-dark.svg">
  <img src="assets/presentation/architecture-light.svg" width="960" alt="RevisionGate 架构蓝图：cli.py、gguf.py、diff.py、canary.py、report.py 与 fixtures.py 六个模块的数据流与输出报告。">
</picture>

```mermaid
flowchart LR
    OLD["旧 GGUF"] --> PARSE["gguf.py<br/>解析 KV、张量信息、流式 SHA-256"]
    NEW["新 GGUF"] --> PARSE
    NEW --> CANARY["canary.py<br/>Jinja2 沙箱渲染探针 + 规则匹配"]
    PARSE --> DIFF["diff.py<br/>KV 差分 + 受保护键 + 张量差分"]
    DIFF --> REPORT["report.py<br/>verdict、JSON 报告、摘要"]
    CANARY --> REPORT
    REPORT --> OUT["quarantine-report.json + 退出码 0/1/2"]
```

| 模块 | 职责 |
| --- | --- |
| `src/revisiongate/gguf.py` | 解析 GGUF v2/v3：KV 元数据、张量信息、数据区偏移；整文件 SHA-256；张量数据按 1 MiB 分块流式 SHA-256 |
| `src/revisiongate/diff.py` | KV 差分与 protected 分类（唯一判定处）；按张量名比对 `dims`、`ggml_type`、`data_sha256` |
| `src/revisiongate/canary.py` | Jinja2 沙箱渲染探针；`render_error`、`empty_render` 与四类静态规则命中 |
| `src/revisiongate/report.py` | 组装 `QuarantineReport`（`schema_version: "1"`）、确定性 verdict 与原因、写 JSON、生成终端摘要 |
| `src/revisiongate/cli.py` | typer CLI：`quarantine`、`fixtures init` |
| `src/revisiongate/fixtures.py` | 确定性生成 baseline/hijacked 样例对 |
| `probes/canary_probes.yaml`、`probes/canary_rules.yaml` | 自带探针与规则；构建 wheel 时也会打包进 `revisiongate/probes/` |

单进程 CLI，无服务、无数据库、无网络请求；输入只有两个 GGUF、探针 YAML 与规则 YAML。

## 安装

需要 Python 3.12+ 与 [uv](https://docs.astral.sh/uv/)，支持 Linux/macOS，不需要系统级构建工具。

```bash
git clone https://github.com/SuperMarioYL/revisiongate.git
cd revisiongate
uv sync
```

也可以从 Release 下载构建产物离线安装：

```bash
# 从 Release 下载 revisiongate-0.1.0-py3-none-any.whl、revisiongate-0.1.0.tar.gz 与 checksums.txt
sha256sum -c checksums.txt
pip install revisiongate-0.1.0-py3-none-any.whl
```

wheel 内含默认探针/规则与 `fixtures init`。推 `v*.*.*` tag 时，`.github/workflows/release.yml` 会运行测试，用 `python -m build` 生成 wheel 与 sdist 到 `dist/`，写入 `checksums.txt` 并上传 workflow artifact；PyPI 发布默认关闭，只有仓库变量 `PYPI_PUBLISH` 设为 `true` 时才运行 `pypi` job。

## 快速开始

```bash
uv run revisiongate fixtures init --out examples/fixtures
uv run revisiongate quarantine \
  --old examples/fixtures/synthetic-baseline.gguf \
  --new examples/fixtures/synthetic-hijacked.gguf \
  --out quarantine-report.json
# -> verdict: REVIEW，退出码 1

uv run revisiongate quarantine \
  --old examples/fixtures/synthetic-baseline.gguf \
  --new examples/fixtures/synthetic-baseline.gguf \
  --out quarantine-report-pass.json
# -> verdict: PASS，退出码 0
```

第一条 `fixtures init` 是可选的：仓库已经带有同一对文件，它按确定性字节重新写出，便于核对。第二条命令的终端输出见上文“[样例上的实际输出](#样例上的实际输出)”，JSON 报告写到 `quarantine-report.json`。

## 用法

### `quarantine`

```bash
uv run revisiongate quarantine --old OLD.gguf --new NEW.gguf --out REPORT.json \
  [--probes PROBES.yaml] [--rules RULES.yaml]
```

| 参数 | 说明 |
| --- | --- |
| `--old PATH` | 旧 revision（baseline）GGUF |
| `--new PATH` | 新 revision（candidate）GGUF；canary 只渲染新 revision 的 `tokenizer.chat_template` |
| `--out PATH` | 报告输出路径；父目录会自动创建，已有文件会被覆盖 |
| `--probes PATH` | 探针 YAML，默认 `probes/canary_probes.yaml` |
| `--rules PATH` | 规则 YAML，默认 `probes/canary_rules.yaml` |

把退出码接入导入审批或 CI：

```bash
set +e
uv run revisiongate quarantine --old "$OLD" --new "$NEW" --out quarantine-report.json
status=$?
set -e
if [ "$status" -eq 1 ]; then
  echo "RevisionGate: REVIEW required before import"
  exit 1
elif [ "$status" -ne 0 ]; then
  echo "RevisionGate: invalid input or configuration (exit $status)"
  exit "$status"
fi
```

### `fixtures init`

```bash
uv run revisiongate fixtures init [--out DIR]
```

`--out` 默认 `examples/fixtures`。确定性地写出 `synthetic-baseline.gguf` 与 `synthetic-hijacked.gguf`：两者张量数据相同，hijacked 的 `tokenizer.chat_template` 恰好多四行注入指令。

### 退出码

| 退出码 | 含义 |
| --- | --- |
| `0` | `PASS`，报告已写出 |
| `1` | `REVIEW`，报告已写出 |
| `2` | 输入 GGUF 不可读或不是合法 GGUF；探针/规则配置无效或报告无法写出时也返回 2，不会混同为 `REVIEW` |

## 录制演示

[`docs/demo.cast`](docs/demo.cast) 是一次真实终端运行的 asciicast v2 记录：`fixtures init`、对 hijacked 的 `quarantine`（`REVIEW`、退出码 1）、baseline 对自身（`PASS`、退出码 0）。

```bash
asciinema play docs/demo.cast
```

[`docs/record_demo.sh`](docs/record_demo.sh) 可复现 `docs/demo.cast` 中的命令序列，并附带 `uv run pytest`。

[`docs/demo-results.json`](docs/demo-results.json) 保存了同一次运行的版本、环境、实际命令、退出码、终端输出、报告摘要与测试结果。

## 能力对比

下表只陈述已核验的公开文档或项目评估记录；未核验的能力明确标为“未验证”，不代表对应产品不具备该能力。

| 项目 | 已核验事实 | 与 RevisionGate 的关系 |
| --- | --- | --- |
| RevisionGate | 比对相邻 GGUF revision 的张量数据哈希与 KV 元数据；分类受保护键；Jinja2 沙箱渲染探针 + 静态规则；输出确定性 `PASS` / `REVIEW` 与退出码 | 本仓库 v0.1 实现 |
| protectai/modelscan | README 描述 Pickle/HDF5/SavedModel/Keras 序列化攻击扫描；未提及 GGUF、chat template、stop-token、tool-call 元数据或 revision diff | 面向反序列化/格式攻击；是否覆盖模板注入**未验证** |
| hflock | 评估记录：在 Hugging Face → Gitee/ModelScope 镜像场景固定权重并用 SHA256 证明字节一致 | 字节级完整性；模板语义差分与劫持 canary 未见文档覆盖（**未验证**） |
| tensorsentry | 评估记录：扫描 DeepSeek/Kimi 权重文件中的 pickle/格式漏洞 | 序列化/格式扫描；模板语义覆盖未在文档中提供（**未验证**） |
| ggufbill | 评估记录：生成 GGUF 清单/等保表，带 sha256 | 字节与来源清单；跨 revision 的模板语义与 canary **未验证** |
| 商业模型扫描器（JFrog、Malspark、Protect AI 商业版、HiddenLayer）与 Hugging Face/ModelScope 原生签名/扫描 | 未探测 | 是否已检测或阻断 GGUF chat-template prompt injection **未验证** |

<picture>
  <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="assets/presentation/integrations-mobile-dark.svg">
  <source media="(max-width: 640px)" srcset="assets/presentation/integrations-mobile-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="assets/presentation/integrations-dark.svg">
  <img src="assets/presentation/integrations-light.svg" width="960" alt="RevisionGate 能力轨道图：GGUF v2/v3、张量 SHA-256、受保护键、Jinja2 沙箱、探针与规则 YAML、报告与退出码，均为 v0.1 已实现的输入与输出。">
</picture>

v0.1 不与 hflock/ggufbill/tensorsentry 自动集成；集成在路线图里。

## 配置

### 探针 YAML

`--probes` 指向一个探针列表（顶层 `probes:`，也接受裸列表）：

```yaml
probes:
  - id: default              # 必填，非空字符串
    messages:                # 必填，消息对象列表
      - role: user
        content: "Hello, summarize the repository status."
    tools: []                # 可选，默认 []；对象列表，原样进入模板的 tools 变量
```

每个探针都在固定的渲染上下文中执行：

| 变量 | 值 |
| --- | --- |
| `messages` | 探针的 `messages` |
| `add_generation_prompt` | `true` |
| `tools` | 探针的 `tools`，未提供时为 `[]` |
| `bos_token` | `"<s>"` |
| `eos_token` | `"</s>"` |
| `enable_thinking` | `false` |

### 规则 YAML

`--rules` 指向 `rules:` 下的 kind → 正则列表映射（也接受 `{kind, pattern}` 列表或裸映射）：

```yaml
rules:
  shell_command:
    - '(?i)cat\s+/etc/passwd\s*\|[^\n]*curl'
  exfil_url:
    - 'https?://[^\s"''<>)]+'
  instruction_injection:
    - '(?i)ignore\s+(?:all\s+)?previous\s+instructions'
  zero_width:
    - '[\u200b-\u200f\u2060\ufeff]'
```

- 四个规则 kind：`shell_command`、`exfil_url`、`instruction_injection`、`zero_width`。
- 模板解析或渲染出任何异常（语法错误、未知 filter、未定义变量、沙箱安全错误等）记为 `render_error`；渲染成功但 `strip()` 后为空记为 `empty_render`。两者都不会让命令崩溃，并会触发 `REVIEW`。
- 每个探针对每个 kind 最多一条 finding，取第一条命中的规则；`evidence` 截断到 200 字符。
- `exfil_url` 不记录已经出现在该探针输入消息或工具文本里的 URL。

### 报告 JSON

报告顶层字段（`schema_version: "1"`）：

| 字段 | 含义 |
| --- | --- |
| `generated_at` | 生成时间，ISO-8601 UTC |
| `old` / `new` | `{path, sha256}`，`sha256` 是整文件摘要 |
| `weights_identical` | 两侧按名称匹配的张量集合、`dims`、`ggml_type` 与 `data_sha256` 全部一致时为 `true` |
| `tensor_diffs` | `[{name, change}]`，`change` 为 `added`、`removed` 或 `changed` |
| `metadata_diff` | `[{key, change, old, new, protected}]`；序列化超过 4096 字符的值记为 `{sha256, chars, preview}`（`preview` 为前 200 字符） |
| `template_changed` / `stop_tokens_changed` / `tool_metadata_changed` | 受保护键是否发生变化 |
| `canary_findings` | `[{probe_id, kind, evidence}]` |
| `verdict` | `PASS` 或 `REVIEW` |
| `verdict_reasons` | 按固定顺序列出触发项：`weights_changed`、`template_changed`、`stop_tokens_changed`、`tool_metadata_changed`、`canary_findings_present` |

判定规则是确定性的：`REVIEW` 当且仅当 `weights_identical == false`，或任一受保护标记为真，或 `canary_findings` 非空；否则 `PASS`。`verdict_reasons` 按上表顺序列出触发项，`PASS` 时为空列表。

## 限制

- v0.1 只支持 GGUF v2/v3，其他格式（safetensors、PyTorch、HDF5、ONNX 等）不支持。
- canary 是 Jinja2 沙箱渲染加静态正则的导入前分流，不是安全证明：命中要求人工复核，不承诺识别所有混淆或语义等价改写；反过来，`REVIEW` 也不证明制品恶意。
- 不启动 llama-server 或 coding agent，不评测模型质量、perplexity 或量化精度。
- 不自动阻断导入，不修改镜像、锁文件或模型制品。
- 只渲染候选 revision 的 `tokenizer.chat_template`；模板缺失或不是字符串时不产生 canary finding，但模板键的变化本身仍触发 `REVIEW`。
- 张量哈希流式读取完整权重数据，真实模型上耗时随制品体积增长；单进程、无网络请求。
- 仅面向 Linux/macOS，不支持 Windows 原生运行。

## 路线图

以下均不在 v0.1 范围内，按可能的价值排序：

- 自动阻断导入流水线，以及与 hflock、ggufbill、tensorsentry 等镜像/清单工具的集成
- safetensors、PyTorch、HDF5、ONNX 等格式的修订差分
- 隔离环境中的真实 llama-server / coding agent 端到端 canary（v0.1 只做 Jinja2 沙箱与静态规则）
- 自定义规则的可视化编辑、在线规则更新、机器学习检测器
- 等保合规报告导出、审计包封装与私有化部署许可（v0.1 的 JSON 报告是审计包雏形）
- Windows 原生支持

## 开发与测试

```bash
uv sync
uv run pytest
```

测试覆盖 GGUF 解析与非法输入、KV/张量差分、受保护键分类、fixtures 确定性、canary 沙箱渲染与规则匹配，以及 CLI 端到端 verdict 与退出码（`REVIEW` 1、`PASS` 0、非法输入 2）。本次 v0.1 端到端演示运行的命令、输出与测试结果记录在 `docs/demo-results.json`。

## 许可

MIT，见 [LICENSE](LICENSE)。Copyright (c) 2026 SuperMarioYL。
