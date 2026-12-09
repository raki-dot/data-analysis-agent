# 统计口径说明（示例文档）

> 本文档为本项目演示用的示例规则，不是任何真实公司的政策；
> 口径里的字段对应 data/sales.csv 的真实数据（UCI Online Retail II 抽样），
> 退货、促销等期限与金额仍是示例规则，见 docs/returns_policy_note.md。

## 数据来源与字段

- 数据文件为 data/sales.csv，UCI Online Retail II 真实数据按 seed=42 抽样 10,000 行，
  日期 2009-12-01 至 2010-12-09，总销售额 £209,459.34，字段为 date、category、product、quantity、amount、region。
- date 为订单日期，格式 YYYY-MM-DD；category 为品类（Description 关键词映射的近似分类）；
  product 为商品名；quantity 为购买数量；amount 为实付金额（英镑 £，Price × Quantity）；
  region 为销售区域（国家，前 5 国保留原名，其余并入 Other，United Kingdom 占金额 83.6%）。

## 核心口径

- 销售额按实付金额（amount 字段）统计，不按原价统计，促销折扣后的金额即为销售额。
- 订单数按 CSV 行数统计，一行算一笔订单，不按顾客去重。
- 客单价等于销售额除以订单数，即 SUM(amount) / COUNT(行数)。
- 退货与换货均不计入当日销售额统计，已退货的订单须从统计中剔除。

## 时间口径

- 月度趋势按 date 字段的前 7 位（YYYY-MM）分组汇总。
- 季度趋势按 date 字段的月份归属划分：1–3 月为一季度，4–6 月为二季度，以此类推。
- 同比与环比只在数据覆盖完整周期时计算，数据不足一个完整月的，不计算环比。

## 品类与区域口径

- 品类为关键词映射的近似分类，主要有 Other（未命中桶，24.7%）、Home Decor、Kitchen & Dining、Lighting 等；商品归属以 category 字段为准。
- 区域为国家：United Kingdom 占金额 83.6%，其余为 Germany、France、Spain、Australia 等及 Other。
- 销量 Top 商品按 product 分组汇总 amount 排序，默认取前 5 名；“Manual”是手工调整行不是商品，分析时应剔除。
- 品类占比等于该品类销售额除以全部品类销售额之和，占比保留一位小数。
