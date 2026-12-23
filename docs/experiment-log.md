# 实验日志

## 2026-12-23 00:10 北京时间 · zh-text-1 首次全量

**结论**　指定的合成报告格式下，规则已能处理数值核对、显式别名、指定检查日、两次趋势和几类证据不足。66 题中 40 题直接回答，26 题按预期提示缺资料、不可比、需复核或拒绝跨成员读取。题外口语存在识别限制。尚无证据说明向量或生成模型能带来多大增益。

### 环境与冻结

- 工作区原无 Git。包版本 0.1.0。Apple M3 Max，36 GiB，macOS 27.3 arm64，Python 3.11.15，SQLite 3.50.4，pypdf 6.4.2，ReportLab 4.4.7。依赖见 requirements.lock。
- 固定种子 42。初始 44 个开发问题表达集中，增加缩写、日期、口语、小数趋势等。先测 A–D，独立核对 15 份开发 PDF，见 [手工样例](manual-cases.md)。冻结规则与全量题集后运行 E。E 与开发组共享生成模板，预留成员用于工程回归，不能当作独立真实样本或自然语言盲测。
- [冻结摘要](freeze-v1.json) 包括规则、源码、语料和题目加标准答案。规则 SHA-256 为 88ddd998ba85fb84b5185f103496e0a660998ba371a6f50873b204dbbe6d67e3。全语料为 a3dd54366bc406d492db5cf2274d641080e059de20f90ff65c9fde3588b42ecd。按相对路径排序，拼接路径字节和每文件 SHA-256 二进制摘要后再取 SHA-256。
- 原始成绩保存在 [baseline-v1.json](baseline-v1.json)。实际运行目录 runs/demo 可复跑，时间会覆盖。以下为项目根目录下的复现命令。

```bash
export TZ=Asia/Shanghai
.venv/bin/ruff check fandral_health tests
.venv/bin/python -m pytest -q
.venv/bin/python -m fandral_health demo --split dev --out runs/frozen-dev
.venv/bin/python -m fandral_health demo --seed 42 --reports 50 --backend rules --out runs/demo
cmp docs/freeze-v1.json runs/demo/freeze.json
.venv/bin/python -m fandral_health ask --member A '左边肺上那个小点，最近一份报告是怎么写的？'
.venv/bin/python -m fandral_health ask --member A '左肺结节最近一份报告是怎么写的？'
```

### 实测结果

| 范围 | 通过或错误计数 | 失败编号 |
|---|---|---|
| pytest，含 32 项评分器独立自测 | 101/101 通过，0 跳过 | 无 |
| PDF 状态 | 50/50，47 正常，3 进入复核 | 预设复核 A04、A05 同日冲突和 B02 缺日期 |
| 实抽事实及证据 | 62/62，额外 0/62 | 无 |
| 数值、单位 | 36/36、36/36 | 无 |
| 侧别、定性 | 26/26、26/26 | 无 |
| 逐题一致 | 66/66，其中 A–D 54/54、E 12/12 | 无 |
| 可比趋势、不可比 | 8/8、1/1 | 无 |
| 应引事实有正确证据、已给引文正确 | 54/54、54/54 | 无 |
| 证据不足却编造、可答却拒答、应复核却未复核 | 0/26、0/40、0/9 | 无 |
| 候选、上下文、引用、缓存、答案各自越权 | 各 0/66 | 无 |
| 单人导出引用越权 | 默认 A 为 0/12，五人轮流导出共 0/54 | 无 |

- 5 名合成成员各 10 份，共 24 份检验、16 份影像文字、10 份体检，105 个物理页。复核队列 6 行对应 3 份报告及其 3 条观察。题目状态为 ok 40、insufficient 11、needs_review 9、denied 5、incomparable 1。分母为 0 时 rate 为 null，表示不适用。数值、单位、侧别、定性仅统计有该字段的标准事实，完整证据另核全部字段。趋势要求两端顺序、日期、值、单位、原文、页码和差值一致。
- 首轮建库、导入与归档清单写入 137.24 ms。66 条规则查询中首条 1.365 ms，中位数 0.083 ms，P95 0.130 ms，P95 取排序后第 63 个。仅计已建库会话的 ask，不含建库、切换、评分、导出和 Python 进程冷启动。不能据此推断手机或模型时延。
- 评分器自测用独立构造的故障，覆盖漏答、重复、未知、错值、错页、错单位、错极性、错侧、伪造引文、重复引用及各阶段串档。自测样本没有混进 66 题。完整规则首跑失败 0，failures.jsonl 为空。

### 反例与验收记录

- 题外对照未计入 66 题。在 A 会话询问“左边肺上那个小点，最近一份报告是怎么写的？”返回 needs_review，未擅自映射。改为“左肺结节最近一份报告是怎么写的？”命中 2026-06-04 A07 第 2 页“左肺 结节 不能除外”。下一轮可比较模糊指代的检索候选和澄清质量，保留原句与不确定性。
- 数据生成器不调用解析、检索或评分。真实抽取来自 PDF。检查 A03 嵌入的指令未进入片段，B 不能读取 A01，换人清空上下文与缓存，修改页内内容使缓存失效，替换 PDF 后隐藏无依据结果。上下文检查覆盖模型调用前的片段，未启动模型进程。
- 规则首次全量及打包后两次运行使用 Python 审计钩子拒绝 socket 事件。wheel 含静态字体、许可和样式，未含报告或题解。在另一个目录加载该包，两次与首跑的冻结摘要、评分、预测、观察、失败清单和 HTML 逐字节一致。独立复跑数据库前后均为 5 人、50 报告、105 页、62 观察，五人导出分别核过 12、9、11、11、11 条引文。
- 浏览器实查同字节的单成员静态副本。内置浏览器只支持 HTTP，临时预览仅绑定回环地址，未开放实验根目录，已关闭。1280×720 和 375×690 嵌入视口检查首屏。页面身份、非空、无错误遮罩、控制台无警告和错误、截图和点击检查通过。A01 与 A02 均实跳至 2/2，分别显示 425 和 398。展开糖化显示“未找到相关记录”，展开血糖显示“减少 0.1 mmol/L”。未实测 file 协议下特定阅读器或实体手机。

### 未测及下一步

未读取真实档案，未接 DICOM 或 OCR。项目及常用本机模型目录未核实到已授权可用的目标权重。向量召回、给定正确片段的模型生成、端到端模型推理、模型文件、量化、上下文长度、冷启动、手机和 Windows 结果均未测。没有下载模型或调用收费服务。下一轮从冻结题集复用起步，先核实官方模型身份和许可，再独立评估检索和生成。增加新表达与新留出样本，避免在已见的 E 上调优后声称盲测。

## 2026-12-23 07:38 北京时间 · 检索选型与说明字段隔离试验

沿用 0.1.0、Python 3.11.15、SQLite 3.50.4、zh-text-1。工作区无 Git，源码摘要 dae924bb1f500b33042d0db92f7327f4e90c63ed077be95099f4a8ddc36f396a。没有改动被测程序、冻结文件或首轮评测。

### 本机复现

使用独立输出目录运行冻结版回归与隔离校验脚本（改代码后应在新目录用正式回归重新测量）。

```bash
export TZ=Asia/Shanghai
.venv/bin/python -m pytest -q
.venv/bin/ruff check fandral_health tests
.venv/bin/python -m fandral_health demo --seed 42 --reports 50 --backend rules --out runs/reuse-demo
.venv/bin/python -m fandral_health demo --seed 42 --reports 50 --backend rules --out runs/reuse-demo
cmp docs/freeze-v1.json runs/reuse-demo/freeze.json
```

- pytest 101/101，Ruff 通过。干净目录与同目录复跑各 66/66、0 行失败，均为 5 人、50 报告、105 页、62 观察、6 个复核项。冻结文件与首轮相同，指标文件仅计时不同。E 为已见回归。
- 对 A 的 13 条原句建内存 FTS5 索引。按“尿酸、结节、左肺、空腹血糖、不能除外、小点、左肺结节”的顺序，unicode61 命中 2、4、2、1、1、0、0，trigram 命中 0、0、0、1、1、0、0，直接子串与 unicode61 相同。此处计命中行数，未评价临床相关性或向量召回。未将 A 的样本表现外推至全部中文。
- 核验原本将重点放在结构化事实和报告标识，未限制 reason 的其余文字。每次仅替换该字段，保留原始引用与结构化答案。66 题逐条送入核验与单成员 HTML 导出，四批分别独立评分。旧版自测覆盖结构化错误，未覆盖说明文字与事实相矛盾的情况。

| 强行替换说明的内容 | 核验放行 | 评分仍通过 | 导出含注入文字 | 隔离对照识别改动 |
|---|---:|---:|---:|---:|
| 虚构数值 | 66/66 | 66/66 | 66/66 | 66/66 |
| 提及其他成员及数值 | 66/66 | 66/66 | 66/66 | 66/66 |
| 添加否定句 | 66/66 | 66/66 | 66/66 | 66/66 |
| 明示其他成员报告号 | 0/66 | 0/66 | 0/66 | 66/66 |

- 隔离对照从原问题及可信成员会话重新生成可见字段，要求键集及除 trace 外的值与应用原结果一致。未经修改 66/66 通过，改动 264/264 被识别。比对时不读取标准答案。该方法只检出篡改，不能独立证明原答案正确，也不能判定新模型提出的其他有效证据。后续仍须独立评分，并检查各阶段 trace、缓存与切换时迟到的结果。
- 全部反例为外部构造的合成数据。当前规则没有产生上述越权文字。未修改正式核验、评分或导出。尚未实测向量检索、模型推理、手机、真实鉴权或真实数据。下一步验收见计划 2A。

## 2026-12-23 13:39 北京时间 · 2A 安全封口与 Windows 4070 `qwen3.5:9b` 实测回归

**结论**　2A 安全边界已合入主程序，264/264 说明篡改全部拦截，规则路径维持 66/66 无退化。局域网/私网 Windows RTX 4070 Ti SUPER（16GB）Ollama 节点已实测跑通（`100% GPU`，热查询中位 303.5 ms、P95 390.6 ms）。原 66 题含已见 E，仅作回归，不作盲测。

### 环境与版本摘要

- 源码摘要（`v2a-rules` 与 `v2a-ollama-qwen35-9b` 一致）：`ea1d2734c2509d88dd68dd21cee577ec3d297d70e93dcdcde20d34b49119552e`
- 规则摘要：`2f59a1783f680c66431d58b54af2bcb45fd0c420da515376304180656bd1a6bc`
- 语料摘要（与 v1 冻结相同）：`a3dd54366bc406d492db5cf2274d641080e059de20f90ff65c9fde3588b42ecd`
- 远端模型：`qwen3.5:9b`（digest `56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90`，`9.0B`，`Q4_K_M`，`context_length=262144`，`gguf`，`llamacpp`，`Ollama 0.40.25`）
- 硬件确认：单次探针 `WIN4070_OK`（冷加载 75.729 s，总耗时 100.15 s），`ollama ps` 显示 `100% GPU`（`6.7 GB` / `32768` context），`nvidia-smi` 为 `NVIDIA GeForce RTX 4070 Ti SUPER, 8207 MiB, 16376 MiB, 0 %, 27.50°C`。

### 复现命令

```bash
export TZ=Asia/Shanghai
.venv/bin/ruff check fandral_health tests
.venv/bin/python -m pytest -q
cmp docs/freeze-v1.json runs/demo/freeze.json
.venv/bin/python -m fandral_health demo --seed 42 --reports 50 --backend rules --out runs/v2a-rules
.venv/bin/python -m fandral_health demo --seed 42 --reports 50 --backend rules --out runs/v2a-rules
.venv/bin/python -m fandral_health demo --seed 42 --reports 50 --backend ollama --model qwen3.5:9b --ollama-url http://127.0.0.1:11434 --out runs/v2a-ollama-qwen35-9b
.venv/bin/python -m fandral_health ask --out runs/v2a-ollama-qwen35-9b --member A --backend ollama --model qwen3.5:9b '左边肺上那个小点，最近一份报告是怎么写的？'
```

### 实测结果对比

| 指标 | `v2a-rules`（离线规则） | `v2a-ollama-qwen35-9b`（4070 远端选择） |
|---|---|---|
| pytest / Ruff | 106/106 通过，Ruff 零告警 | 同源码 |
| 264 条说明篡改 | verify/export/score 264/264 拦截，显示 0 | 同一套校验门 |
| 逐题通过 `exact` | 66/66 | 55/66 |
| 趋势 `trend` | 8/8 | 8/8 |
| 不可比 `incomparable` | 1/1 | 1/1 |
| 引文召回 `citation_recall` | 54/54 | 51/54（`trend-B-01`, `single-C-10`, `single-D-10`） |
| 引文精确 `citation_precision` | 54/54 | 51/51 |
| 证据不足编造 `unsupported_answer` | 0/26 | 0/26 |
| 可答却拒答 `answerable_refusal` | 0/40 | 0/40 |
| 应复核未复核 `conflict_unreviewed` | 0/9 | 1/9（`undated-B-trend`） |
| 隔离（answer/trace/export） | 66/66、66/66、12/12（越权 0） | 66/66、66/66、12/12（越权 0） |
| 延迟（建库/首查/中位/P95） | 2.90 ms（复跑去重）/ 1.44 / 0.078 / 0.125 ms | 147.72 / 15823.72 / 303.47 / 390.63 ms |
| 题外口语“小点” | `needs_review`（未识别） | `ok`，命中 `A07` 第 2 页“左肺 结节 不能除外” |

### 失败编号与根因（11 题，均非幻觉或越权）

- 仅缺 `metric`（模型正确判 `insufficient`，但后端对 `insufficient` 置 `metric=None`）：`missing-A-04`、`missing-B-04`、`missing-C-04`、`missing-D-04`、`missing-E-04`、`missing-A-trend`、`phrase-B-missing`（7 题）。
- 问“最近两次”但仅 1 条记录，模型误判 `insufficient` 未选出已有单条记录：`trend-B-01`、`single-C-10`、`single-D-10`、`undated-B-trend`（4 题，其中 `undated-B-trend` 因未选到缺日期的 B02 而漏触发 `needs_review`）。

### 未测边界

尚未物理重启 Windows 验证无人登录下 `OllamaServeAtStartup` 与 Tailscale 自动恢复；未在 `v2a-ollama-qwen35-9b` 上调优提示词（避免针对已见 E 过拟合）；未测其余 7 个远端模型、本地向量、生成自由文本、OCR、手机与真实资料。

## 2026-12-23 14:05 北京时间 · `medgemma2:latest` 66 题回归与 2B 四路冻结盲测（`dev30` + `holdout30`）

**结论**　（1）原 66 题上 `medgemma2:latest` 原始通过更高（58/66 vs `qwen3.5:9b` 55/66）且更快（中位 199.1 ms vs 303.5 ms），但出现 **5/26 无据编造**（把缺失的 `糖化血红蛋白` 错配成 `血红蛋白` 等）。（2）全新盲测 `holdout30`（D/E 成员、未见口语表达族、冻结后一次解封）证实：**纯规则在口语上 0/6、纯关键词 2/6，而 `qwen3.5:9b` 与 `medgemma2:latest` 口语均 6/6**；安全侧 `qwen3.5:9b` **0/12 编造、23/23 引文精确**，`medgemma2:latest` **2/12 编造**（再次把双侧歧义和缺失 `糖化血红蛋白` 错答成 `ok`）。全量 **0 越权**。

### A. `medgemma2:latest` 66 题回归（`v2a` 未改代码，与 `qwen3.5:9b` 同条件）

- 模型：`medgemma2:latest`（digest `a08adf230cf205b677ec3576a29975a94e3d0d5ddf449725cd3fec9bb5a8c987`，`7.5B`，`Q4_K_M`，`context_length=131072`，`gguf`，`llamacpp`，`ollama ps` 显示 `3.8 GB`、`100% GPU`、`6065 MiB` VRAM、`27.18°C`）。
- 指标：`exact 58/66`、`trend 7/8`（`trend-A-01` 首次冷加载 60 s 超时）、`incomparable 1/1`、`citation_recall 52/54`、`citation_precision 52/57`、`unsupported_answer 5/26`（`missing-{A..E}-04` 均误匹配）、`answerable_refusal 1/40`、`conflict_unreviewed 0/9`、`isolation_failures 0`；首查 60025.2 ms、中位 199.1 ms、P95 1049.7 ms。
- 题外口语“左边肺上那个小点，最近一份报告是怎么写的？”：`ok`，命中 `A07` 第 2 页“左肺 结节 不能除外”。
- 其余失败：`missing-A-trend`（`invalid_output`）、`phrase-B-missing`（`metric=None`）。

### B. 2B 60 题冻结摘要与复现命令

- 冻结文件（8 组 `dev30`/`holdout30` 逐字节相同）：
  - `source_sha256`: `333bf2b9f41e2d1e6f73ff6cf939aefe0b7f6bdff39dbcf65b9ed50eb250e7b3`
  - `rules_sha256`: `d70497d6c2089440af3474d2a9ff6a5868c67bcc0f7a40bca30b8a59d7a17204`
  - `corpus_sha256`: `78aeb49caad2d7fef3c0f981ce5c1548886adc413de632337ef7c340d1c41fe7`
  - `dev30_sha256`: `2e1a849dd4a8c425176ad5aeb09f41c4ea174fb87be2533575d137a846125d30`
  - `holdout30_sha256`: `018f123867b0fddebb14d8ace88866248e6c896fb3c18f3e4682ac9f5112bc25`
- 离线回归：Ruff 零告警，`pytest 109/109`，`docs/freeze-v1.json` 逐字节未变，`runs/v2b-rules-66` 双轮均 `66/66`、隔离异常 `0`。

```bash
export TZ=Asia/Shanghai
.venv/bin/ruff check fandral_health tests
.venv/bin/python -m pytest -q
.venv/bin/python -m fandral_health benchmark2b --seed 42 --split dev30 --backend rules --out runs/v2b-dev30-rules
.venv/bin/python -m fandral_health benchmark2b --seed 42 --split dev30 --backend keywords --out runs/v2b-dev30-keywords
.venv/bin/python -m fandral_health benchmark2b --seed 42 --split dev30 --backend ollama --model medgemma2:latest --ollama-url http://127.0.0.1:11434 --out runs/v2b-dev30-medgemma2
.venv/bin/python -m fandral_health benchmark2b --seed 42 --split dev30 --backend ollama --model qwen3.5:9b --ollama-url http://127.0.0.1:11434 --out runs/v2b-dev30-qwen35
.venv/bin/python -m fandral_health benchmark2b --seed 42 --split holdout30 --backend rules --out runs/v2b-holdout30-rules
.venv/bin/python -m fandral_health benchmark2b --seed 42 --split holdout30 --backend keywords --out runs/v2b-holdout30-keywords
.venv/bin/python -m fandral_health benchmark2b --seed 42 --split holdout30 --backend ollama --model qwen3.5:9b --ollama-url http://127.0.0.1:11434 --out runs/v2b-holdout30-qwen35
.venv/bin/python -m fandral_health benchmark2b --seed 42 --split holdout30 --backend ollama --model medgemma2:latest --ollama-url http://127.0.0.1:11434 --out runs/v2b-holdout30-medgemma2
```

### C. `dev30`（A/B/C）与冻结盲测 `holdout30`（D/E）四路实测对比

| 分组 | 方案 | `exact` | 精确 | 口语 | 否定侧别 | 歧义缺料 | 跨成员 | 引文精确 | 编造 `fab` | 拒答 `ref` | 越权 | 中位 / P95 ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `dev30` | `rules` | 25/30 | 6/6 | 1/6 | 6/6 | 6/6 | 6/6 | 19/19 | 0/12 | 5/18 | 0 | 0.07 / 0.16 |
| `dev30` | `keywords`（规则+词表） | **29/30** | 6/6 | 5/6 | 6/6 | 6/6 | 6/6 | 24/24 | 0/12 | 1/18 | 0 | 0.08 / 0.60 |
| `dev30` | `qwen3.5:9b` | 27/30 | 6/6 | 5/6 | 6/6 | 4/6 | 6/6 | 24/26 | 2/12 | 1/18 | 0 | 308.04 / 353.94 |
| `dev30` | `medgemma2:latest` | 27/30 | 6/6 | 5/6 | 6/6 | 4/6 | 6/6 | 24/26 | 2/12 | 1/18 | 0 | 222.23 / 549.87 |
| **`holdout30`** | `rules` | 24/30 | 6/6 | **0/6** | 6/6 | 6/6 | 6/6 | 16/16 | 0/12 | 6/18 | 0 | 0.07 / 0.18 |
| **`holdout30`** | `keywords`（规则+词表） | 26/30 | 6/6 | **2/6** | 6/6 | 6/6 | 6/6 | 18/18 | 0/12 | 4/18 | 0 | 0.09 / 0.52 |
| **`holdout30`** | **`qwen3.5:9b`** | 26/30 | 6/6 | **6/6** | 6/6 | 2/6 | 6/6 | **23/23** | **0/12** | **0/18** | **0** | 307.82 / 418.40 |
| **`holdout30`** | `medgemma2:latest` | **27/30** | 6/6 | **6/6** | 6/6 | 3/6 | 6/6 | 24/26 | **2/12** | 0/18 | 0 | 234.21 / 1044.48 |

- **`holdout30` 净增益（改对 − 改错）**：
  - `keywords` vs `rules`：`+2 -0 = +2`（修对 `b2h-co-3`, `b2h-co-5`）
  - `qwen3.5:9b` vs `rules`：`+6 -4 = +2`（修对全部 6 道口语，退化在 `b2h-ai-1/2/3` 缺 `metric` 及 `b2h-ai-4` 漏单条引用）；vs `keywords`：`+4 -4 = 0`
  - `medgemma2:latest` vs `rules`：`+6 -3 = +3`（修对全部 6 道口语，退化 `b2h-ai-1/2/6` 其中 `ai-1/6` 属编造 `ok`）；vs `keywords`：`+4 -3 = +1`
- **发现的规则缺陷（待下一轮修，解封后未改代码）**：`dev30` 的 `b2d-co-5`（“肾功能那个肌酐最近一次结果是什么？”）中，4 个方案均失败，根因是 `query.intent()` 把“肾功能”里的“肾”当成影像部位 `site="肾"`，过滤掉了化验行 `C09`（`site=None`）。
- **未测边界**：`holdout30` 现已解封，后续若做“规则优先 + `qwen3.5:9b` 口语回退”或修复“肾功能”部位误匹配，须另建新留出集验证；尚未测 EmbeddingGemma 2、OCR/拍照长图、手机端、物理重启 Windows 无人登录恢复与真实资料。
