# 数据说明（data/sales.csv）

## 数据来源（真实数据，非合成）

- **数据集名**：Online Retail II（UCI Machine Learning Repository，编号 502）
- **来源 URL**：https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip
- **原始文件**：`online_retail_II.xlsx`（525,461 行，约 45.6 MB，下载于 2026-12-09）
- **许可**：UCI Machine Learning Repository 公开数据集（CC BY 4.0，UCI 数据集标准许可；仅用于学习与演示）
- **原始业务背景**：英国一家线上礼品批发商 2009-12-01 至 2010-12-09 的真实交易记录
- **下载日期**：2026-12-09
- **原始文件存放**：只放在本地 `/tmp/online_retail_II.xlsx`，不进仓库（文件约 45 MB）；清洗脚本见 `scripts/clean_uci_retail.py`，可复现

## 清洗后规模

- **行数**：10,000 行（从清洗后 511,565 行中按 seed=42 确定性随机抽样，保留全年分布）
- **日期范围**：2009-12-01 至 2010-12-09（共 13 个月）
- **总销售额**：£209,459.34（抽样后）
- **列**：`date, category, product, quantity, amount, region`

## 列映射（原始列 -> 清洗后列）

| 清洗后列 | 来源 | 说明 |
|---|---|---|
| date | InvoiceDate | 取日期部分，格式 YYYY-MM-DD |
| category | Description 关键词映射 | 见下“品类映射规则” |
| product | Description | 去首尾空格、首字母大写、截断至 60 字符 |
| quantity | Quantity | 原样（仅保留 > 0 的行） |
| amount | Price × Quantity | 英镑，保留 2 位小数 |
| region | Country | 前 5 大国家保留原名，其余并入 Other |

## 清洗步骤（共删 13,896 行，525,461 → 511,565）

1. **删取消订单 10,206 行**：Invoice 以 `C` 开头的为退货/取消订单行。
2. **删 Quantity ≤ 0 或 Price ≤ 0 的行 3,690 行**：退货残留与 0 元赠品行。
3. **删缺失 Description 的行 0 行**：原始缺失 2,928 行，但均在取消订单或 Quantity ≤ 0 的行中，已在前两步删完。
4. **未按 Customer ID 过滤**：原始缺失 107,927 行，但目标 schema 不含该列，且缺失多为匿名/线下购买，删除会系统性偏向注册客户，故保留。
5. **抽样**：`sample(n=10000, random_state=42)`，按日期排序后写出。

## 品类映射规则（Description 关键词，按顺序命中）

Christmas（圣诞）/ Bags（包袋）/ Candles（蜡烛）/ Lighting（灯具）/ Kitchen & Dining（厨具餐具）/
Cards & Wrap（卡片包装）/ Toys & Games（玩具）/ Jewellery（饰品）/ Stationery（文具）/
Party（派对）/ Garden（园艺）/ Bath & Body（洗护）/ Home Decor（家居装饰）/ Accessories（配饰）/
Other（未命中任何关键词，约 22%，多为杂项小商品与“Manual”等特殊行）

规则文件：`scripts/clean_uci_retail.py` 的 `CATEGORY_RULES`。关键词映射是近似分类，不是官方品类，报告中引用品类排名时应注明这一点。

## 地区分布（10,000 行抽样）

| region | 行数 | 占比 |
|---|---|---|
| United Kingdom | 9,251 | 92.5% |
| Other（其余 35 国合并） | 229 | 2.3% |
| EIRE（爱尔兰） | 203 | 2.0% |
| Germany | 151 | 1.5% |
| France | 113 | 1.1% |
| Netherlands | 53 | 0.5% |

注意：英国本土占 92.5%，地区对比基本是“英国 vs 海外”，海外样本小，结论要谨慎。

## 与旧数据的区别

- 旧 `data/sales.csv`（2026-01，200 行）为合成演示数据，已被本真实数据集替换。
- 新 schema 与旧 schema 完全一致：`date, category, product, quantity, amount, region`，
  `tools.py` 的 `pandas_analyze`（by_category / monthly_trend / top_products）与
  `sql_query`（内存 SQLite 表 `sales`）无需改动即可直接使用。
- 金额单位为**英镑 £**，不再是人民币；日期为 **2009-12 至 2010-12**，同比（YoY）仅 12 月可比。
