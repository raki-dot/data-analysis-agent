# 新数据集实测输出（真实数据，非合成）

数据：UCI Online Retail II，抽样 10,000 行，2009-12-01 至 2010-12-09，总销售额 £209,459.34。
以下输出全部由 tools.py / analysis.py 在新 data/sales.csv 上实测得到，未手工改动数字。

## 1. pandas_analyze("by_category") —— 品类排名

```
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
```

## 2. pandas_analyze("monthly_trend") —— 月度趋势

```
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
```

## 3. pandas_analyze("top_products") —— Top 5 商品

```
                           product     销售额
                            Manual 7876.39
          Regency Cakestand 3 Tier 6178.79
White Hanging Heart T-Light Holder 4134.45
           Edwardian Parasol Black 2945.12
           Key Cabinet Ma Campagne 2766.24
```

## 4. analysis.rfm_or_category_ranking(df) —— 品类排名（含占比与平均行金额）

```
        category   销售额(£)  订单行数  平均行金额(£)    占比
           Other 51793.23  2219     23.34 24.7%
      Home Decor 47832.31  2201     21.73 22.8%
Kitchen & Dining 33476.23  1323     25.30 16.0%
            Bags 17734.17   798     22.22  8.5%
        Lighting 17272.33   719     24.02  8.2%
       Christmas  8776.58   385     22.80  4.2%
      Stationery  5952.86   488     12.20  2.8%
    Cards & Wrap  5627.08   473     11.90  2.7%
         Candles  5180.26   308     16.82  2.5%
    Toys & Games  4324.81   295     14.66  2.1%
     Accessories  3395.77   224     15.16  1.6%
          Garden  3393.80   178     19.07  1.6%
           Party  2229.56   100     22.30  1.1%
       Jewellery  1248.05   172      7.26  0.6%
     Bath & Body  1222.30   117     10.45  0.6%
```

## 5. analysis.monthly_trend_yoy(df) —— 月度趋势（含环比 / 同比）

```
  month   销售额(£)     环比     同比
2009-12 16773.13      -      -
2010-01 13141.24 -21.7%      -
2010-02 12365.34  -5.9%      -
2010-03 22306.17 +80.4%      -
2010-04 12881.70 -42.3%      -
2010-05 12323.48  -4.3%      -
2010-06 13404.69  +8.8%      -
2010-07 13579.89  +1.3%      -
2010-08 12547.51  -7.6%      -
2010-09 16005.97 +27.6%      -
2010-10 28844.42 +80.2%      -
2010-11 28387.46  -1.6%      -
2010-12  6898.34 -75.7% -58.9%
```

## 6. analysis.top_products_regions(df) —— Top 10 商品 + Top 地区

```
Top 10 商品（按销售额）:
 排名                            product  销售额(£)    占比
  1                             Manual 7876.39 3.76%
  2           Regency Cakestand 3 Tier 6178.79 2.95%
  3 White Hanging Heart T-Light Holder 4134.45 1.97%
  4            Edwardian Parasol Black 2945.12 1.41%
  5            Key Cabinet Ma Campagne 2766.24 1.32%
  6  Paper Chain Kit Vintage Christmas 2671.30 1.28%
  7        Vintage Post Office Cabinet 1874.47 0.89%
  8         Jumbo Bag Red White Spotty 1666.68  0.8%
  9 3 Hearts Hanging Decoration Rustic 1571.68 0.75%
 10            Lunch Bag  Black Skull. 1527.24 0.73%

Top 地区（按销售额）:
 排名         region    销售额(£)     占比
  1 United Kingdom 175008.28 83.55%
  2          Other  13410.33   6.4%
  3           EIRE   8561.41  4.09%
  4    Netherlands   5456.42  2.61%
  5        Germany   4414.06  2.11%
  6         France   2608.84  1.25%
```

## 7. sql_query 示例 —— 按地区汇总

```sql
SELECT region, SUM(amount) AS total FROM sales GROUP BY region ORDER BY total DESC
```

```
        region     total
United Kingdom 175008.28
         Other  13410.33
          EIRE   8561.41
   Netherlands   5456.42
       Germany   4414.06
        France   2608.84
```

## 8. sql_query 示例 —— 按月汇总

```sql
SELECT substr(date,1,7) AS month, SUM(amount) AS total FROM sales GROUP BY month ORDER BY month
```

```
  month    total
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
```

---

**注意**：

- “Manual”（£7,876.39）是原始数据中的手工调整行，不是真实商品，见 output/report_example.md。
- 2010-12 仅含 12 月 1–9 日，月度对比与同比 -58.9% 不可直接解读。
- 品类为 Description 关键词映射（scripts/clean_uci_retail.py 的 CATEGORY_RULES），“Other”为未命中桶。
