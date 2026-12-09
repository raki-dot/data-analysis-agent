# 评估报告（实测数字）

生成时间：2026-12-09T07:29:25.842638+00:00（UTC）

## 汇总

- 检索 recall@3：100%（10/10）
- 检索关键词命中率：100%（10/10）
- 端到端工具调用准确率：100%（10/10）
- 端到端通过率：100%（10/10）
- LLM 模式：已跳过（环境变量里没有 LLM Key，不走真 LLM 模式）

## 检索题明细

| 题号 | 问题 | 期望文档 | Top 3 来源 | 文档命中 | 关键词命中 |
|---|---|---|---|---|---|
| R1 | 未开封商品几天内可以退货 | returns.md | returns.md、returns.md、business.md | ✅ | ✅ |
| R2 | 生鲜水果能不能退货 | returns.md | returns.md、business.md、inventory.md | ✅ | ✅ |
| R3 | 会员日满多少减多少 | promotions.md | promotions.md、business.md、promotions.md | ✅ | ✅ |
| R4 | 饮料周三有什么优惠 | promotions.md | promotions.md、sales_policy.md、sales_policy.md | ✅ | ✅ |
| R5 | 饮料的安全库存是多少件 | inventory.md | inventory.md、inventory.md、business.md | ✅ | ✅ |
| R6 | 临期商品怎么处理 | inventory.md | inventory.md、customer_service.md、inventory.md | ✅ | ✅ |
| R7 | 客服电话几声内要接听 | customer_service.md | customer_service.md、customer_service.md、returns.md | ✅ | ✅ |
| R8 | 销售额按什么金额统计 | statistics.md | business.md、promotions.md、statistics.md | ✅ | ✅ |
| R9 | 客单价怎么计算 | statistics.md | statistics.md、promotions.md、business.md | ✅ | ✅ |
| R10 | 店员可以直接打几折 | sales_policy.md | sales_policy.md、customer_service.md | ✅ | ✅ |

## 端到端题明细（--demo 模式）

| 题号 | 问题 | 期望工具 | 实际调用的工具 | 工具命中 | 答案命中 |
|---|---|---|---|---|---|
| E1 | 未开封商品退货规则是什么 | rag_search | rag_search | ✅ | ✅ |
| E2 | 水果退货规则是怎样的 | rag_search | rag_search | ✅ | ✅ |
| E3 | 退货要保留什么凭证 | rag_search | rag_search | ✅ | ✅ |
| E4 | 哪个品类销售额最高 | pandas_analyze | pandas_analyze、chart | ✅ | ✅ |
| E5 | 各品类销售额是多少 | pandas_analyze | pandas_analyze、chart | ✅ | ✅ |
| E6 | 卖得最好的是哪个品类 | pandas_analyze | pandas_analyze、chart | ✅ | ✅ |
| E7 | 最近几个月销售额趋势如何 | pandas_analyze | pandas_analyze、chart | ✅ | ✅ |
| E8 | 月度销售额变化趋势 | chart | pandas_analyze、chart | ✅ | ✅ |
| E9 | 各月销售额是多少 | pandas_analyze | pandas_analyze、chart | ✅ | ✅ |
| E10 | 按品类汇总销售额并画图 | chart | pandas_analyze、chart | ✅ | ✅ |

## 说明

- 检索用 rag.py 的 TF-IDF（字符 2–3 gram）+ 手写 BM25 混合分数，0.6 / 0.4 加权。
- 端到端跑的是 agent.run(demo=True)，DemoPlanner 是关键词规划器、不是真 LLM 推理；
  rag 分支固定查“退货”，所以 E1–E3 只问退货类问题，促销类问题在 demo 下测不准。
- sales.csv 当前为 UCI Online Retail II 10000 行数据（另一位协作者正在换大数据集），
  字段仍为 date,category,product,quantity,amount,region；端到端期望答案只用与数据取值
  无关的稳定字符串，避免因数据集切换而误判。
