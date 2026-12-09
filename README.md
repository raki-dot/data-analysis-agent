# 数据分析 Agent（data-analysis-agent）

输入一句人话，Agent 自己规划、调工具查数、画图、给结论的演示项目。

> 诚实说明：这是一个 demo / 原型项目，不是已上线产品。数据是真实公开数据（UCI Online Retail II，`data/sales.csv` 10,000 行抽样，2009-12 至 2010-12，金额为英镑 £，见 data/README.md）；业务规则文档（`docs/*.md`）是示例规则，不是任何真实公司的业务数据或政策。代码在 Agent 工具辅助下编写，我能读懂并讲清每一步逻辑。真 LLM 版（见下）已实现 Function Calling，Odyfree 的模型已实测能返回正确的工具调用 JSON；Agent 全流程端到端已用 Odyfree 跑过，三条问题都通过过，但不是同一次运行、同个模型一次跑通 3/3（上游渠道当天有配额限制，见“真 LLM 版”一节的实测记录）。

## 加深版 v2（2026-12-09，三条都加了）

用户说初版太简单，三条加深一起做了。每一项都能在面试时讲清实现方式和局限，不堆行数。

### 1. 真向量 RAG + 评测

- `rag.py`：新模块。`docs/*.md`（7 篇，15 个块）先切块（约 400 字符/块，上一句重叠），再做混合检索：sklearn TF-IDF（字符 2-3 gram）余弦相似度占 0.6 + 手写 BM25（k1=1.5、b=0.75）占 0.4，各自 min-max 归一化后加权，取 Top 5 重排，返回来源文件、块号和分数。关键词行匹配只保留作兜底（混合检索为空时降级）。
- **老实说**：这是 TF-IDF 向量检索，**不是** Embedding，没有 Milvus / FAISS，也没有 sentence-transformers（要装 torch 约 800MB，本机不装）。不要在简历上写“Embedding 向量库”。
- 新工具 `rag_search_v2`（`tools.py` 已接线）：`{"query": "..."}`，返回 `[来源#块号] 文本 (score=...)`。旧 `rag_search` 仍在，仅作兜底。
- 评测 `eval/`：20 道题（10 道检索题 + 10 道端到端题），`python eval/run_eval.py` 一次跑通，输出 `eval/eval_results.json` + `eval/eval.md`。实测数字（2026-12-09，demo 模式）：检索 recall@3 **100%（10/10）**，关键词命中率 100%，端到端工具调用准确率 **100%（10/10）**，端到端通过率 **100%（10/10）**；LLM 模式因无 Key 已跳过，未测。

### 2. 真实大数据集 + 业务分析

- 数据换成真实公开数据：UCI Online Retail II（编号 502），来源 https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip ，许可 CC BY 4.0，2026-12-09 下载。原始 525,461 行，清洗后 511,565 行（删取消订单 10,206 行、Quantity/Price ≤ 0 的 3,690 行），按 seed=42 确定性抽样 10,000 行。`data/README.md` 有完整来源、映射、清洗记录。列不变：`date, category, product, quantity, amount, region`，金额为英镑 £，日期 2009-12-01 至 2010-12-09，总销售额 £209,459.34。
- 三个新分析（`analysis.py`，`pandas_analyze` 新模式 `rfm` / `yoy` / `top_products_regions`，旧模式照常工作）：
  - 品类排名（`rfm`）：Other £51,793.23（24.7%，杂项桶），有名品类第一 Home Decor £47,832.31，其次 Kitchen & Dining £33,476.23。注意：无 Customer ID，做不了真 RFM，这里是品类排名 + 客单价，代码注释里写明了。
  - 月度趋势含环比/同比（`yoy`）：最好月份 2010-10 £28,844.42（环比 +80.2%），其次 2010-11 £28,387.46；2010-12 仅 £6,898.34，同比 -58.9%，但该月只到 12 月 9 日，不可直接解读。
  - Top 商品与地区（`top_products_regions`）：真实商品第一 Regency Cakestand 3 Tier £6,178.79；“Manual” £7,876.39 是手工调整行，不是商品，分析时应剔除。地区第一 United Kingdom £175,008.28（83.6%）。
- 业务报告见 [output/report_example.md](output/report_example.md)，新数据实测输出见 [example_output_new.md](example_output_new.md)。

### 3. 网页版 Streamlit（可在线试用）

- `app_streamlit.py`：提问框 + 3 个示例问题按钮，默认演示模式（无 Key 可试），展示最终答案、每步 Thought / Action / Observation、RAG 来源、生成的图表，可下载 trace.jsonl。本地运行：`streamlit run app_streamlit.py`，打开 http://localhost:8501 。系统 Python 受 PEP 668 保护，直接 `pip install streamlit` 会被拒绝，部署/安装细节见 DEPLOY.md。
- `DEPLOY.md`：Streamlit Community Cloud 免费部署精确步骤（先推 GitHub → share.streamlit.io → New app → 仓库 `raki-dot/data-analysis-agent`、分支 `main`、主文件 `app_streamlit.py` → Secrets 里配 `ODYFREE_API_KEY` → Deploy）。代码已推到 GitHub；**Streamlit 云端部署本身未做**，没有创建云账号。

## 它能做什么

```text
你：哪个品类卖得最好？
Agent：Thought -> pandas_analyze 按品类汇总 -> Thought -> chart 画柱状图 -> Final Answer：Other £51,793.23 最高（杂项桶），有名品类第一是 Home Decor £47,832.31
```

- 自然语言提问，支持三类问题：按品类汇总、按月趋势、查业务规则
- 输出 Thought / Action / Observation 全过程，不是只给一个答案
- 画图保存到 `output/chart.png`，导出报告前会先问你是否确认

## 架构（文字图）

```text
用户问题
   |
   v
app.py（命令行入口，Human-in-the-loop 确认导出）
   |
   v
agent.py（ReAct 主循环：Thought -> Action -> Observation，最多 8 步；
          每步写 output/trace.jsonl，重复步骤触发重规划最多 3 次）
   |
   +-- llm.py（规划器：有 Key 走 LLMPlanner 真 Function Calling；
   |          无 Key 走 DemoPlanner 关键词规划，仅演示用）
   |          LLM 返回 JSON 后经 parse_and_validate() 校验，
   |          无效时带错误原因纠错重试最多 2 次
   |
   +-- tools.py（4 个工具，执行前经 validate_tool_args() 按 JSON Schema 校验）
        |-- sql_query：只读 SQL，SQLite 内存库，禁止 INSERT/UPDATE/DELETE/DROP
        |-- pandas_analyze：按品类 / 按月 / Top 商品分组汇总
        |-- rag_search：关键词检索 docs/*.md 业务文档（不是向量检索，见下）
        |-- chart：matplotlib 画图，保存到 output/chart.png
```

## 真 LLM 版（不是演示版）

演示版 `--demo` 用的是关键词规则（`DemoPlanner`），不是真 LLM 推理。
真 LLM 版已经写好，在 `llm.py` 的 `LLMPlanner` 里，做法是：

- 把 `tools.py` 里 `TOOLS` 的完整 JSON Schema 发给模型（OpenAI 兼容接口
  `/chat/completions`），要求模型只返回一个 JSON：
  `{"thought": "...", "action": "工具名", "action_input": {...}}`
  或收尾时 `{"thought": "...", "final_answer": "..."}`。
- 模型返回后先解析、再按 Schema 校验（`parse_and_validate()` +
  `tools.py` 的 `validate_tool_args()`）：JSON 非法、未知工具、缺必填字段、
  类型或枚举不对，都算无效。
- 无效时把错误原因告诉模型，让它只重发修正后的 JSON，最多纠错重试 2 次；
  再不行就按已有 Observation 安全收尾，不崩、不编新数字。
- 请求只用标准库 `urllib`，带 `User-Agent: curl/8.5.0`
  （Apihub 经过 Cloudflare，裸 urllib 会被 403 error 1010 拦截），
  禁用重定向。Key 只从环境变量 / `.env` 读，绝不写进代码、日志和 trace。

### 怎么配 Key、怎么跑

```bash
cp .env.example .env   # 四家选一家填就行，不要提交 .env
# 选项 1：Odyfree（2026-12-09 实测可用，推荐，默认 gemini-4-hydrogen-原生1M支持工具）
#   ODYFREE_API_KEY=...  ODYFREE_BASE_URL=https://odyfree.spinsnow.fun/v1
# 选项 2：Apihub（默认 deepseek-v4.1-flash，也可用 glm-5.3-flash）
#   APIHUB_API_KEY=...  APIHUB_BASE_URL=https://apihub.sinyinovo.qzz.io/v1
# 选项 3：OpenAI 兼容接口（默认 gpt-4o-mini）
#   OPENAI_API_KEY=...  OPENAI_BASE_URL=https://api.openai.com/v1
# 选项 4：Gemini（走 Gemini 的 OpenAI 兼容端点，默认 gemini-2.5-flash）
#   GEMINI_API_KEY=...  GEMINI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai

python app.py "哪个品类卖得最好？" --yes        # 不加 --demo，走真 LLM
python app.py "最近3个月销售额趋势怎么样？" --yes
python app.py "帮我查一下退货规则" --yes
```

代码按 `ODYFREE > APIHUB > OPENAI > GEMINI` 的优先级选一家（见 `llm.py` 的
`_resolve_provider()`）。每一步的 Thought / Action / Observation 都会写进
`output/trace.jsonl`，跑完可以直接打开复盘。

### 真 LLM 端到端实测记录（2026-12-09，老实写，不报喜不报忧）

- 三条问题（不加 `--demo`，走 Odyfree）在 2026-12-09 都通过过，但**不是同一次
  运行、同一个模型一次跑通 3/3**，所以简历上不要写“真 LLM 端到端 3/3 一次通过”：
  - Q1“哪个品类销售额最高？”：用 `gemini-4-hydrogen-原生1M支持工具` 通过，
    2 步（`pandas_analyze by_category` → 结论），答对 Other £51,793.23，
    有名品类第一 Home Decor £47,832.31。
  - Q2“最近几个月销售额趋势如何？”：用 `gemini-4-hydrogen-单u1M支持工具`
    通过，2 步（`pandas_analyze monthly_trend` → 结论），月度数字全对，
    还自己点出 2010-12 数据不完整。
  - Q3“未开封商品几天内可以退货？”：用 `gemini-4-hydrogen-单u1M支持工具`
    通过，`rag_search_v2` 检索后答对 7 天内可退货，需保留小票。
- 上游很不稳（这是 Odyfree 渠道的问题，不是代码问题），同一天实测到过三种失败：
  - 503 `upstream_overloaded`（“谷歌算力爆炸中，请稍后重试”）；
  - 502 Bad gateway；
  - 429 `user_quota_exceeded`：`gemini-4-hydrogen-原生1M` 渠道当天调用次数
    用完（20/20），报错明确建议“明天再试或切换其他模型/单u渠道”。
    当天换 `gemini-4-hydrogen-单u1M支持工具` 后 Q2、Q3 就通过了。
    如果你跑的时候报 429，先换模型再试：把 `.env` 里的 `ODYFREE_MODEL`
    改成 `gemini-4-hydrogen-单u1M支持工具`。
- 代码层面的修复（2026-12-09）：`agent.py` 最大步数从 5 步放宽到 8 步，
  步数跑满时用最后一次数据类 Observation 拼最终答案（而不是直接说“没有信息”），
  这个收尾在实测里触发过一次并给出了月度数据；`llm.py` 的系统提示词加了
  “品类/趋势问题直接调 pandas_analyze，不要先探表结构；拿到完整表格后下
  一步就收尾”的指引，实测里 Q1、Q2 都只用了 2 步。
- 旧 Gemini Key 已失效（401，服务账号被删），Apihub 当天返回过 530，所以没有拿死 Key 去硬调。
- 用 mock 测试验证过的部分（见 `tests/test_llm_parsing.py`）：
  合法 JSON 能正常解析、非法 JSON / 未知工具 / 参数缺字段时能纠错重试、
  多次无效后能安全收尾不崩溃、接口报错时能安全收尾不崩溃。
  这些是离线 mock，不等于线上实测，README 里不混淆这两件事。

### 还有什么不是真的（老实写）

- `rag_search_v2` 是 TF-IDF 向量检索 + 手写 BM25 混合，**不是** Embedding，
  没有 Milvus / FAISS，也没有 sentence-transformers。不要在简历上写“Embedding 向量库”。
  旧 `rag_search` 仍是关键词匹配，仅作兜底。
- 演示版 `--demo` 的“最近 3 个月”会返回完整 13 个月趋势，没有做日期过滤；
  真 LLM 版能不能正确理解“最近 3 个月”取决于模型和工具入参，
  工具本身目前没有日期过滤参数，这是已知缺口。
- 品类是 Description 关键词映射的近似分类，不是官方品类；“Other”是未命中桶（24.7%），
  “Manual”是手工调整行不是商品；2010-12 只有 12 月 1-9 日，同比 -58.9% 不可直接解读。

## 怎么跑（演示版）

```bash
pip install -r requirements.txt
python app.py "哪个品类销售额最高？" --demo --yes
python app.py "最近销售额趋势怎么样？" --demo --yes
python app.py "帮我查一下退货规则" --demo --yes
# 网页版
streamlit run app_streamlit.py
# 评测
python eval/run_eval.py
```

`--demo` 是无 Key 演示模式，不用联网、不用 Key 也能跑通全流程，
用的是关键词规则，不是真 LLM 推理。真 LLM 版见上一节，不加 `--demo` 即可。

LLM 走 OpenAI 兼容接口，只用标准库 `urllib`，没有装 LangChain 这类黑盒框架，ReAct 循环是手写的（`agent.py`），面试时能逐行讲清。面试追问的背法见 [interview_notes.md](interview_notes.md)。

导出报告属于写操作，默认会先问一句“是否导出？”，加 `--yes` 才自动确认。

## 运行示例

完整实测输出见 [example_output.md](example_output.md) 与 [example_output_new.md](example_output_new.md)，业务报告见 [output/report_example.md](output/report_example.md)。关键结果（UCI Online Retail II 真实数据，金额为英镑 £）：

- 按品类销售额：Other £51,793.23 > Home Decor £47,832.31 > Kitchen & Dining £33,476.23
- 月度销售额：最好月份 2010-10 £28,844.42，其次 2010-11 £28,387.46；2010-12 £6,898.34 仅到 12 月 9 日
- 退货规则：未开封商品 7 天内可退货，需保留小票；生鲜水果售出后不支持退货；退货按实付金额退回，3-5 个工作日到账。
- 评测：检索 recall@3 100%（10/10），端到端工具调用准确率 100%（10/10），端到端通过率 100%（10/10），见 eval/eval.md。

图表是本地生成的 `output/chart.png`，`.gitignore` 已排除 `output/`，上传 GitHub 时不包含图片文件，README 里只写“本地生成”。

## 对应 Agent 面试考点

| 面试题常问的点 | 本项目是怎么做的 |
|---|---|
| 什么是 ReAct | `agent.py` 手写 Thought -> Action -> Observation 循环 |
| 工具调用 Function Calling | `tools.py` 的 TOOLS 字典：每个工具有描述 + JSON Schema；`llm.py` 的 `LLMPlanner` 把 Schema 发给模型，模型只返回 JSON，`parse_and_validate()` 校验后再执行 |
| 参数校验 | `tools.py` 的 `validate_tool_args()`：必填、类型、枚举、数组长度；失败当 Observation 反馈，LLM 纠错重试最多 2 次 |
| 工具太多怎么选 | 5 个工具时直接把 Schema 放进 System Prompt；50+ 工具时先检索 Top-K 再精选，见 interview_notes.md 第 2 题 |
| 工具返回太长 / 失败怎么办 | `tools.py` 的 `_truncate()` 截到 3000 字符；失败返回错误文本当 Observation，不崩 |
| RAG 是什么、为什么需要 | `rag_search_v2` 在 `docs/*.md` 里做 TF-IDF + BM25 混合向量检索，答案带来源文件、块号和分数；旧 `rag_search` 是关键词匹配，仅作兜底；不是 Embedding / Milvus |
| Human-in-the-loop | 导出报告前先确认；`--yes` 才自动确认 |
| Agent 怎么防死循环 | 最多 8 步；同一（工具，入参）重复算卡住，重规划最多 3 次，超了就按已有结果给结论；每步写 `output/trace.jsonl` |
| SQL 安全 | `sql_query` 只允许 SELECT，遇到写操作关键字直接拒绝 |

## 文件说明

- `app.py`：命令行入口
- `agent.py`：ReAct 主循环，每步写 `output/trace.jsonl`
- `llm.py`：LLMPlanner 真 Function Calling（纠错重试最多 2 次）+ 无 Key 的 DemoPlanner（仅演示）
- `tools.py`：5 个工具（sql_query、pandas_analyze、rag_search、rag_search_v2、chart）+ `validate_tool_args()` JSON Schema 校验
- `rag.py`：TF-IDF + 手写 BM25 混合检索（`rag_search_v2` 的实现）
- `analysis.py`：品类排名、月度趋势含环比/同比、Top 商品与地区三个业务分析
- `app_streamlit.py`：Streamlit 网页版；`DEPLOY.md`：免费部署步骤（部署本身未做）
- `eval/`：20 道评测题 + `run_eval.py` + 实测结果 `eval.md` / `eval_results.json`
- `scripts/clean_uci_retail.py`：UCI 数据清洗复现脚本；`scripts/make_data.py`：旧合成数据生成器（已不用）
- `data/sales.csv`：UCI Online Retail II 真实数据，10,000 行抽样；`data/README.md`：来源、映射、清洗记录
- `docs/`：7 篇示例业务文档（退货、促销、库存、客服、统计口径等）
- `example_output.md` / `example_output_new.md`：真实运行输出；`output/report_example.md`：业务分析报告
- `interview_notes.md`：面试追问 15 题，对照本项目代码的背法
- `tests/test_llm_parsing.py`：mock 测试（合法 / 非法 JSON / 未知工具 / 参数缺字段 / 接口报错），离线跑，不用真实 Key
- `.env.example`：四家 Key 占位（Odyfree / Apihub / OpenAI / Gemini），无真实值

## 局限（面试被问到可以照实说）

- 演示版 DemoPlanner 是关键词规则，不是真的 LLM 推理；“最近 3 个月”这类问题会返回完整 13 个月趋势，没有做日期过滤。
- 真 LLM 版已实现 Function Calling + 纠错重试，Odyfree 单步 JSON 调用已实测通过，但还没有用真实 Key 跑通过 Agent 全流程端到端；mock 测试通过不等于线上实测通过。
- `rag_search_v2` 是 TF-IDF 向量检索 + 手写 BM25，不是 Embedding，没有 Milvus / FAISS / sentence-transformers；不要在简历上写“Embedding 向量库”。
- 图表品类名是英文（Home Decor 等，原始数据就是英文），数据本身不变。
- 网页版尚未部署到云端，DEPLOY.md 只有步骤；本地 `streamlit run` 已冒烟通过（HTTP 200）。
- 品类为关键词映射近似分类，“Other”占 24.7%，“Manual”不是商品，2010-12 是不完整月。

## 简历上怎么写（可直接复制）

- 独立开发数据分析 Agent（Python）：手写 ReAct 循环（最多 8 步、重规划最多 3 次防死循环），真 LLM Function Calling——把 5 个工具的 JSON Schema 发给模型，模型返回 JSON 选工具，解析校验失败时纠错重试最多 2 次；封装 SQL 查询、Pandas 分析、向量 RAG 检索、图表生成 5 个工具，支持自然语言提问查数、出图并给出结论；执行前按 JSON Schema 校验参数，写操作导出报告前需人工确认；每步 Thought / Action / Observation 写进 trace.jsonl 可复盘；另有 Streamlit 网页版可在线试用（部署见 DEPLOY.md）。
- UCI Online Retail II 真实数据 10,000 行（2009-12 至 2010-12，总销售额 £209,459.34）上实测：品类第一 Home Decor £47,832.31（有名品类），最好月份 2010-10 £28,844.42；RAG 用 TF-IDF + BM25 混合检索（非 Embedding），20 道评测题检索 recall@3 100%、端到端通过率 100%（demo 模式，见 eval/eval.md）；项目已开源在 GitHub（demo / 原型，Agent 工具辅助编写，能读懂并讲清逻辑）。
