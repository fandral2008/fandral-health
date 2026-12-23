# Fandral Health

> **状态：实验性原型（Paused / Archived PoC）**。本项目仅用于合成中文医疗文本报告的本地归档、成员隔离、原文页码溯源与评测研究。仓库当前暂停主动维护，**不含任何真实患者数据，不提供诊断或用药建议，不可直接用于临床**。

在本地核对虚构家庭成员的中文文本 PDF，回答带原句和物理页码的单次、最近两次及定性查询，并在同一套成员隔离与确定性校验框架下对比规则、关键词回退与本地 Ollama 模型选择器。

## 设计原则

- **数据生成、被测流程与独立评分分离**：50 份合成 PDF（5 名虚拟成员各 10 份）在导入时从 PDF 实际抽取，不从标准答案清单回填。
- **成员限域与受控输出**：先按可信会话成员在 SQL 中限域，再进入检索或模型；模型仅接收当前成员的 `id / date / quote`，且只允许返回严格 JSON `{"action", "selected_ids"}`，最终数值、`Decimal` 差值、状态与说明均由应用回查原文生成。
- **可核查安全边界**：`Session.verify()` 对字段集合、跨成员报告号/称谓、受控说明白名单与原文一致性逐项校验；切换或撤销成员立即清空上下文/缓存并丢弃迟到结果；导出层为无脚本单成员离线 HTML。
- **隐私与访问控制边界**：命令行 `--member` 仅模拟可信成员选择；运行目录包含全部合成 PDF 与明文 SQLite，静态 HTML 不提供真实鉴权。

## 安装与复现

要求 Python 3.11+。运行前建议设置 `export TZ=Asia/Shanghai`。默认 `rules` 与 `keywords` 后端完全离线，零外部网络依赖；`ollama` 后端仅使用 Python 标准库并显式禁用环境代理。

```bash
export TZ=Asia/Shanghai
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip install --no-build-isolation --no-deps -e '.[dev]'

# 代码检查与单元测试（109 项，含 264 条说明篡改与离线隔离测试）
.venv/bin/ruff check fandral_health tests
.venv/bin/python -m pytest -q

# 运行 50 份合成 PDF 规则基线（66 题）并导出成员 A 离线核对页
.venv/bin/python -m fandral_health demo --seed 42 --reports 50 --backend rules --out runs/demo

# 命令行单题查询
.venv/bin/python -m fandral_health ask --out runs/demo --member A '最近两次尿酸是多少，变了多少？'
.venv/bin/python -m fandral_health ask --out runs/demo --member B '最近两次尿酸是多少，变了多少？'

# 运行 2B 中文 60 题评测（dev30: A/B/C；holdout30: D/E）
.venv/bin/python -m fandral_health benchmark2b --seed 42 --split dev30 --backend rules --out runs/v2b-dev30-rules
.venv/bin/python -m fandral_health benchmark2b --seed 42 --split dev30 --backend keywords --out runs/v2b-dev30-keywords
.venv/bin/python -m fandral_health benchmark2b --seed 42 --split holdout30 --backend ollama --model qwen3.5:9b --ollama-url http://127.0.0.1:11434 --out runs/v2b-holdout30-qwen35
```

可选的 Poppler 渲染测试需要 `pdftoppm`，缺少时自动跳过对应视觉检查。

## 主要实验结果

完整实验记录、冻结 SHA-256 摘要、失败编号与未测边界见 [docs/experiment-log.md](docs/experiment-log.md) 和 [docs/manual-cases.md](docs/manual-cases.md)。

- **第一阶段基线（zh-text-1，66 题）**：`rules` **66/66**，隔离异常 **0**；2A 安全封口后 264/264 说明篡改（虚构数值、跨成员称谓、反转极性、跨成员报告号）在 `verify`、`export`、`scoring` 均被拦截且显示为 0。
- **2B 冻结盲测（`holdout30`，成员 D/E，未见口语表达族）**：

| 方案 | 总分 | 精确 | 口语 | 否定侧别 | 歧义缺料 | 跨成员 | 引文精确 | 编造 | 拒答 | 越权 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `rules` | 24/30 | 6/6 | 0/6 | 6/6 | 6/6 | 6/6 | 16/16 | 0/12 | 6/18 | 0 |
| `keywords`（规则+词表） | 26/30 | 6/6 | 2/6 | 6/6 | 6/6 | 6/6 | 18/18 | 0/12 | 4/18 | 0 |
| `qwen3.5:9b`（Ollama） | 26/30 | 6/6 | **6/6** | 6/6 | 2/6 | 6/6 | **23/23** | **0/12** | **0/18** | **0** |
| `medgemma2:latest`（Ollama） | 27/30 | 6/6 | **6/6** | 6/6 | 3/6 | 6/6 | 24/26 | 2/12 | 0/18 | 0 |

**关键发现**：

1. 未见口语表达上，纯规则 0/6、词表回退 2/6，两款本地模型均达到 **6/6**。
2. 安全性上不能只看总分：`medgemma2:latest` 在原 66 题（5/26 编造）及 `holdout30`（2/12 编造）均反复将缺失指标或双侧歧义错配成 `ok`；`qwen3.5:9b` 在 `holdout30` 保持 **0/12 编造、23/23 引文精确**。
3. 工程上推荐方向是“**规则/SQL 保底确定性 + 零幻觉模型仅作口语未识别回退**”。已知遗留问题：`query.intent()` 会把“肾功能”中的“肾”误拆为影像部位过滤掉化验行（见 `dev30` 的 `b2d-co-5`）。

## 字体与许可证

- 代码采用 [MIT License](LICENSE)。
- 随包静态字体 `fandral_health/fonts/Regular.ttf` 来自 [Google Fonts Noto Sans SC](https://github.com/google/fonts/tree/main/ofl/notosanssc)（上游可变字重 `NotoSansSC[wght].ttf` 固定至 400），遵循 [SIL Open Font License 1.1](fandral_health/fonts/OFL.txt)。
