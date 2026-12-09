# 面试笔记：Agent 开发追问怎么答（对照本项目）

背法：每题先说一句话结论，再说“本项目里是……”——面试官追问代码细节时，
都能指到具体文件和函数，不要只背通用理论。下面答案都是按本项目真实代码写的，
没有抄任何面试题汇总的原答案。

## 1. ReAct 和 Plan-and-Execute 有什么区别？

ReAct 是“想一步、做一步、看结果再想下一步”；Plan-and-Execute 是“先列完整计划，
再一步步执行”。本项目用的是 ReAct：`agent.py` 的 `run()` 循环就是
Thought -> Action -> Observation，`llm.py` 的 `LLMPlanner.next_step()` 每轮只返回
下一步，拿不到 Observation 就不往下走。好处是中间查错了能立刻改方向，
代价是步数多、容易绕圈，所以要配合第 10 题的防死循环。

## 2. 工具超过 50 个时，怎么选对工具？

不能把 50 个工具描述全塞进 Prompt，上下文会爆、模型也容易选错。本项目只有
5 个工具，所以 `llm.py` 是把 `tools.py` 里 `TOOLS` 的全部 JSON Schema 直接放进
System Prompt 让模型选。但如果工具变多，正确做法是两级选：先按类别检索
Top-K（比如按工具描述做关键词 / 向量检索，筛出 5–8 个候选），再把这几个的
完整 Schema 发给模型选函数。本项目 `rag_search` 的思路就是这个“先检索再精选”
的雏形，只是检索对象是业务文档不是工具。

## 3. Function Calling 的原理是什么？工具描述（description）怎么写？

原理分三步：① 开发者把每个工具的“名字 + 描述 + 参数 JSON Schema”发给模型；
② 模型不直接执行，而是返回一个 JSON 说“我要调哪个工具、参数是什么”；
③ 程序按这个 JSON 真正执行工具，再把结果当 Observation 喂回模型。
本项目就是这个流程：`tools.py` 的 `TOOLS` 字典就是发给模型的那份 Schema，
`llm.py` 的 `parse_and_validate()` 解析模型返回的 JSON，
`agent.py` 按 `TOOL_FUNCS[action](args)` 真正执行。

description 要写三样东西，缺一个模型就容易选错：这个工具是干什么的、
什么时候该用它、入参是什么含义。反面例子是只写“查询数据”；
本项目 `sql_query` 写的是“在销售数据上执行只读 SQL 查询。只能用 SELECT，
禁止增删改”，`pandas_analyze` 写清了三种 mode 各是什么意思，
模型才分得清“查数”和“汇总”该调谁。

## 4. 工具能并行调用吗？

能，但有条件：两个工具互相不依赖、也不写同一个东西时才能并行。
本项目没有做并行——`agent.py` 是严格串行的，一步只调一个工具，
因为后面的 chart 依赖前面 pandas 的结果，天然不能并行。
如果要加并行，做法是：模型一次返回多个 action，程序用线程池同时执行，
再按顺序把多个 Observation 一起喂回模型；写操作（比如导出报告）绝不能并行，
必须串行加人工确认。

## 5. 工具调用失败、返回结果太长怎么办？

失败不要让整个 Agent 崩掉，要把错误当成一次 Observation 喂回去，
让模型换个做法重试。本项目有三层：① `tools.py` 的 `sql_query` 查错了返回
“SQL 执行失败：……”而不是抛异常；② `agent.py` 里 `TOOL_FUNCS` 调用包在
try/except 里，异常变成“工具执行失败：……”；③ `llm.py` 解析失败会带上
错误原因让模型纠错重试，最多 2 次。

太长要截断，不能全塞进上下文。本项目 `tools.py` 的 `_truncate()` 把工具返回
截到 3000 字符，`agent.py` 写 trace 时单条 Observation 截到 4000 字符，
并在截断处写明“结果过长，已截断”。更好的做法是先让工具做聚合
（比如本项目的 `pandas_analyze` 只返回汇总表，不返回 200 行原始数据），
而不是先拉全量再截。

## 6. 什么是幂等工具？为什么重要？

幂等就是“同一个调用执行一次和执行多次，结果一样，不会重复产生副作用”。
查数、汇总、检索都是天然幂等的，多调一次没关系；写操作不是——导出报告
调两次会覆盖两次，下单、扣款调两次会重复下单。本项目里 `sql_query`、
`pandas_analyze`、`rag_search`、`chart` 都是只读或覆盖写同名文件，
重复执行无害；真正的写操作只有 `app.py` 的 `export_report()` 写
`output/report.md`，所以它被单独拎出来，放在 Human-in-the-loop 确认后面，
且只执行一次。面试时可以补一句：生产上写操作还要加幂等键（比如订单号去重），
本项目没做到这一步，是已知局限。

## 7. JSON Schema / pydantic 校验是干什么的？

就是在真正执行工具之前，先检查模型给的参数合不合规：必填字段在不在、
类型对不对、枚举值在不在范围内。模型经常会少个字段、把数字写成字符串、
或者编一个不存在的 mode，校验就是拦住这些的。本项目没有引 pydantic，
用的是手写等价校验：`tools.py` 的 `validate_tool_args()`，在 `agent.py`
执行前和 `llm.py` 的 `parse_and_validate()` 解析后各校验一次。
校验失败不崩，而是返回“参数校验失败：缺少必填参数 sql”这类明确错误当
Observation，让模型按 Schema 修正后重试。

## 8. RAG 和 Agentic RAG 有什么区别？

普通 RAG 是“检索一次、生成一次”：先查文档，再把查到的段落拼进 Prompt 让模型回答。
Agentic RAG 是把检索本身交给 Agent 决定：模型觉得知识不够时才调检索工具，
查完觉得不够还能换关键词再查一次，查到的内容也可能再触发别的工具。
本项目是“Agent + RAG 工具”：`rag_search_v2` 是 `tools.py` 里的一个工具，
模型在 `llm.py` 的 ReAct 循环里自主决定要不要调它、用什么 query 调。
老实说：本项目的 `rag_search_v2` 是 TF-IDF 向量检索 + 手写 BM25 混合（`rag.py`），
不是 Embedding，没有 Milvus / FAISS，也没有 sentence-transformers；
旧 `rag_search` 只是关键词匹配，仅作兜底。下一步才是换 Embedding + 向量库 + Rerank。

## 9. Human-in-the-loop 应该放在什么时候？

放在“不可逆 / 有副作用 / 模型不确定”的地方，而不是每一步都问人，
否则 Agent 就没意义了。本项目只放了一个点：`app.py` 里导出报告前问一次
“是否把本次结果导出为 output/report.md？[y/N]”，因为写文件是副作用。
查数、画图这些只读操作不问人。生产上还要加两类：一是高风险写操作
（下单、删数据、发消息）执行前二次确认；二是模型连续失败 / 置信度低时
主动问人，而不是自己硬猜。本项目 `--yes` 参数就是“跳过确认”的开关，
只在演示时用，正式跑不要默认加。

## 10. Agent 怎么防死循环？

三道防线，都在 `agent.py` 的 `run()` 里：① 硬上限，最多跑 `MAX_STEPS = 5` 步，
跑满就停，按已有结果给结论；② 去重，同一个（工具，入参）重复出现算一次
“卡住”，记一次重规划，最多 `MAX_REPLANS = 3` 次，超了就停；
③ 每次循环都把上一步的 Observation 喂回模型，模型能看到“刚才这招已经试过、
结果是什么”，而不是在真空中重复。Trace 也会记下来：每一步都写进
`output/trace.jsonl`，复盘时能一眼看到是在哪一步开始绕圈的。


## 11. 向量 RAG 是怎么做的？TF-IDF 和 Embedding 有什么区别？

本项目 `rag.py` 的做法：`docs/*.md` 先切块（约 400 字符/块，上一句重叠），
再对每个块算两路分数——TF-IDF（sklearn，字符 2-3 gram）余弦相似度占 0.6，
手写 BM25（k1=1.5、b=0.75）占 0.4，各自 min-max 归一化后加权，取 Top 5，
返回来源文件、块号和分数。TF-IDF 是把文本变成稀疏词频向量，靠“词有没有出现、
出现多少次”算像不像；Embedding 是把文本变成稠密语义向量，靠“意思像不像”算，
能处理同义词（比如“退款多久到账”和“原路退款到账时间”），TF-IDF 处理不了。
本项目没用 Embedding（sentence-transformers 要装 torch 约 800MB），
所以简历上只能写“TF-IDF + BM25 混合检索”，不能写“Embedding 向量库”。

## 12. 混合检索和 Rerank 是怎么做的？评测怎么做？

混合检索是两路分数加权：TF-IDF 对长文本稳定，BM25 对短查询友好，
单一路都有短板，加权后 Top 5 更稳。本项目 `rag.py` 的 `RagIndex.search()` 就是
0.6·TF-IDF + 0.4·BM25，Rerank 在这里就是按这个加权分重新排序取 Top 5，
没有再用一个 LLM / 交叉编码器做第二轮重排，这是已知局限。
评测在 `eval/`：20 道题，10 道检索题（期望文档 + 期望关键词）+ 10 道端到端题
（期望工具 + 期望答案），`python eval/run_eval.py` 跑一遍出 `eval/eval.md`。
实测（2026-12-09，demo 模式）：检索 recall@3 100%（10/10），端到端工具调用准确率
100%（10/10），端到端通过率 100%（10/10）；LLM 模式因无 Key 跳过。
评测题要小心“题库过拟合”：这 20 道题是按现有文档写的，换文档要换题，
recall@3 高不等于换个问法也高。

## 13. 大数据集是怎么做清洗的？品类、金额、日期口径怎么定？

数据是 UCI Online Retail II（编号 502），2026-12-09 下载，
原始 525,461 行，清洗后 511,565 行，按 seed=42 抽样 10,000 行，见 `data/README.md`
和 `scripts/clean_uci_retail.py`。清洗删了三类：取消订单（Invoice 以 C 开头，
10,206 行）、Quantity ≤ 0 或 Price ≤ 0（3,690 行）；没有按 Customer ID 过滤，
因为目标 schema 没有该列，删了会偏向注册客户。列映射：InvoiceDate→date，
Description→product，Price×Quantity→amount（英镑 £），Country→region
（前 5 国保留，其余并入 Other），Description 关键词→category（近似分类）。
口径要先讲清再报数字：品类第一“Other”是未命中桶（24.7%），“Manual”是手工调整行
不是商品，2010-12 只到 12 月 9 日，同比 -58.9% 不可直接解读。

## 14. 业务分析怎么做？RFM、环比、同比怎么算？

三个分析都在 `analysis.py`，`pandas_analyze` 的新模式 `rfm` / `yoy` /
`top_products_regions` 调它们：品类排名是按 category 分组算销售额、订单行数、
占比和平均行金额；月度趋势是按 YYYY-MM 分组，环比 = 当月/上月 - 1，
同比 = 当月/去年同月 - 1（本数据集 13 个月，只有 2010-12 有同比）；
Top 商品与地区是按 product / region 分组取前 10 / 全部，附占比。
真 RFM 做不了：RFM 要客户 ID 算 R（最近购买）、F（购买次数）、M（累计金额），
本数据集清洗时没保留 Customer ID，所以 `rfm` 模式退化为品类排名 + 客单价，
代码注释里写明了，面试被问到要照实说，不要硬说自己做了 RFM。
结论举例：最好月份 2010-10 £28,844.42（环比 +80.2%），10-11 月合计占全年 27.3%，
是圣诞备货季；真实商品第一是 Regency Cakestand 3 Tier £6,178.79。

## 15. Streamlit 网页版怎么做的？怎么部署？

`app_streamlit.py`：提问框 + 3 个示例问题按钮，默认演示模式（无 Key 可试），
点运行就调 `agent.run()`，再读 `output/trace.jsonl` 把每步 Thought / Action /
Observation 用 expander 展示，图表读 `output/chart.png`，RAG 来源单独成区，
trace 可下载。部署见 `DEPLOY.md`：先推 GitHub，再到 share.streamlit.io 新建应用，
仓库 `raki-dot/data-analysis-agent`、分支 `main`、主文件 `app_streamlit.py`，
Secrets 里配 `ODYFREE_API_KEY`（不要提交 `.env`），点 Deploy。
本地冒烟用 `streamlit run app_streamlit.py` 打开 http://localhost:8501，
实测返回 HTTP 200。注意：系统 Python 受 PEP 668 保护，直接 `pip install streamlit`
会被拒绝，要用 venv 或 `--break-system-packages`，部署本身本次未做。
