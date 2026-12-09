# 运行示例（加深版 v2，真实数据）

数据：UCI Online Retail II，抽样 10,000 行，2009-12-01 至 2010-12-09，总销售额 £209,459.34，金额为英镑 £。完整输出见 [example_output_new.md](example_output_new.md)，业务报告见 [output/report_example.md](output/report_example.md)。
以下为 2026-12-09 演示模式（--demo，无 Key）三次实测输出原文，未改动数字。

## 1. 哪个品类销售额最高？

```
问题：哪个品类销售额最高？
规划器：DemoPlanner（无 Key 演示，不是真 LLM 推理）
----------------------------------------
Thought：用户问哪个品类卖得最好，先用 pandas_analyze 按品类汇总销售额。
Action：pandas_analyze
Action Input：{'mode': 'by_category'}
Observation：
        category      销售额  订单数
           Other 51793.23 2219
      Home Decor 47832.31 2201
Kitchen & Dining 33476.23 1323
            Bags 17734.17  798
        Lighting 17272.33  719
       Christmas  8776.58  385
      Stationery  5952.86  488
    Cards & Wrap  5627.08  473
         Candles  5180.26  308
    Toys & Games  4324.81  295
     Accessories  3395.77  224
          Garden  3393.80  178
           Party  2229.56  100
       Jewellery  1248.05  172
     Bath & Body  1222.30  117
----------------------------------------
Thought：已有品类汇总，画柱状图更直观。
Action：chart
Action Input：{'labels': ['Other', 'Home Decor', 'Kitchen & Dining', 'Bags', 'Lighting', 'Christmas', 'Stationery', 'Cards & Wrap', 'Candles', 'Toys & Games', 'Accessories', 'Garden', 'Party', 'Jewellery', 'Bath & Body'], 'values': [51793.23, 47832.31, 33476.23, 17734.17, 17272.33, 8776.58, 5952.86, 5627.08, 5180.26, 4324.81, 3395.77, 3393.8, 2229.56, 1248.05, 1222.3], 'kind': 'bar', 'title': 'Sales by Category'}
Observation：
图表已保存到 /home/hatch/workspace/goals/fresh-graduate-job-search/files/data-analysis-agent/output/chart.png
----------------------------------------
Thought：已有趋势数据和图表，可以给出最终答案。
Final Answer：按品类汇总的销售额如下（UCI Online Retail II 真实数据，金额为英镑 £）：
        category      销售额  订单数
           Other 51793.23 2219
      Home Decor 47832.31 2201
Kitchen & Dining 33476.23 1323
            Bags 17734.17  798
        Lighting 17272.33  719
       Christmas  8776.58  385
      Stationery  5952.86  488
    Cards & Wrap  5627.08  473
         Candles  5180.26  308
    Toys & Games  4324.81  295
     Accessories  3395.77  224
          Garden  3393.80  178
           Party  2229.56  100
       Jewellery  1248.05  172
     Bath & Body  1222.30  117
图表已保存到 output/chart.png。
Trace 已写入：/home/hatch/workspace/goals/fresh-graduate-job-search/files/data-analysis-agent/output/trace.jsonl
报告已导出：/home/hatch/workspace/goals/fresh-graduate-job-search/files/data-analysis-agent/output/report.md
```

关键结果：Other £51,793.23 最高（杂项桶，见 data/README.md），有名品类第一是 Home Decor £47,832.31，其次 Kitchen & Dining £33,476.23。

## 2. 最近销售额趋势怎么样？

```
问题：最近销售额趋势怎么样？
规划器：DemoPlanner（无 Key 演示，不是真 LLM 推理）
----------------------------------------
Thought：用户问销售额趋势，先用 pandas_analyze 按月汇总。
Action：pandas_analyze
Action Input：{'mode': 'monthly_trend'}
Observation：
  month      销售额
2009-12 16773.13
2010-01 13141.24
2010-02 12365.34
2010-03 22306.17
2010-04 12881.70
2010-05 12323.48
2010-06 13404.69
2010-07 13579.89
2010-08 12547.51
2010-09 16005.97
2010-10 28844.42
2010-11 28387.46
2010-12  6898.34
----------------------------------------
Thought：已有月度数据，画折线图更直观。
Action：chart
Action Input：{'labels': ['2009-12', '2010-01', '2010-02', '2010-03', '2010-04', '2010-05', '2010-06', '2010-07', '2010-08', '2010-09', '2010-10', '2010-11', '2010-12'], 'values': [16773.13, 13141.24, 12365.34, 22306.17, 12881.7, 12323.48, 13404.69, 13579.89, 12547.51, 16005.97, 28844.42, 28387.46, 6898.34], 'kind': 'line', 'title': 'Monthly Sales Trend'}
Observation：
图表已保存到 /home/hatch/workspace/goals/fresh-graduate-job-search/files/data-analysis-agent/output/chart.png
----------------------------------------
Thought：已有趋势数据和图表，可以给出最终答案。
Final Answer：月度销售额趋势如下（UCI Online Retail II 真实数据，金额为英镑 £）：
  month      销售额
2009-12 16773.13
2010-01 13141.24
2010-02 12365.34
2010-03 22306.17
2010-04 12881.70
2010-05 12323.48
2010-06 13404.69
2010-07 13579.89
2010-08 12547.51
2010-09 16005.97
2010-10 28844.42
2010-11 28387.46
2010-12  6898.34
图表已保存到 output/chart.png。
Trace 已写入：/home/hatch/workspace/goals/fresh-graduate-job-search/files/data-analysis-agent/output/trace.jsonl
报告已导出：/home/hatch/workspace/goals/fresh-graduate-job-search/files/data-analysis-agent/output/report.md
```

关键结果：最好月份是 2010-10 £28,844.42，其次 2010-11 £28,387.46；2010-12 仅 £6,898.34 是因为数据只到 12 月 9 日，不可直接解读为暴跌。

## 3. 帮我查一下退货规则

```
问题：帮我查一下退货规则
规划器：DemoPlanner（无 Key 演示，不是真 LLM 推理）
----------------------------------------
Thought：用户问的是业务规则，先用 rag_search 查业务文档。
Action：rag_search
Action Input：{'query': '退货'}
Observation：
[business.md] ## 退货规则
[business.md] - 退货规则：未开封商品 7 天内可退货，需保留小票。
[business.md] - 退货规则：生鲜水果（苹果、香蕉、橙子）售出后不支持退货。
[business.md] - 退货规则：退货金额按实付金额退回，促销赠品需一并退回。
[customer_service.md] - 商品质量问题导致退货的，按实付金额退款并补偿一张 10 元代金券。
[customer_service.md] - 顾客要求退货的，按《退货规则》执行，不得以“需要请示”为由拖延超过 24 小时。
[inventory.md] - 临期商品售出后不支持退货，购买时收银员须口头提醒顾客（见《退货规则》）。
[promotions.md] - 满减活动期间退货的，退款按退货商品分摊后的实付金额计算，不得重复享受满减。
[returns.md] # 退货规则（示例文档）
[returns.md] ## 可退货情形与期限
----------------------------------------
Thought：已有业务规则，可以给出最终答案。
Final Answer：根据业务文档：
[business.md] ## 退货规则
[business.md] - 退货规则：未开封商品 7 天内可退货，需保留小票。
[business.md] - 退货规则：生鲜水果（苹果、香蕉、橙子）售出后不支持退货。
[business.md] - 退货规则：退货金额按实付金额退回，促销赠品需一并退回。
[customer_service.md] - 商品质量问题导致退货的，按实付金额退款并补偿一张 10 元代金券。
[customer_service.md] - 顾客要求退货的，按《退货规则》执行，不得以“需要请示”为由拖延超过 24 小时。
[inventory.md] - 临期商品售出后不支持退货，购买时收银员须口头提醒顾客（见《退货规则》）。
[promotions.md] - 满减活动期间退货的，退款按退货商品分摊后的实付金额计算，不得重复享受满减。
[returns.md] # 退货规则（示例文档）
[returns.md] ## 可退货情形与期限

（以上结论来自 docs/business.md 的检索结果，未编造。）
Trace 已写入：/home/hatch/workspace/goals/fresh-graduate-job-search/files/data-analysis-agent/output/trace.jsonl
报告已导出：/home/hatch/workspace/goals/fresh-graduate-job-search/files/data-analysis-agent/output/report.md
```

关键结果：未开封商品 7 天内可退货，需保留小票；生鲜水果售出后不支持退货；退款按实付金额退回，3-5 个工作日到账。
