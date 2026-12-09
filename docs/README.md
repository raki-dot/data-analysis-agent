# docs/ 说明：这些文档是什么、怎么换成你自己的

## 哪些是示例规则

`business.md`、`customer_service.md`、`inventory.md`、`promotions.md`、
`returns.md`、`sales_policy.md`、`statistics.md` 这 7 篇是**演示用的示例规则**，
不是任何真实公司的政策。里面的期限（7 天退货）、金额（满 100 减 10）、
库存数（饮料 20 件）等都是为旧的 200 行合成示例数据编的虚构内容，
不要当成真实业务规则引用。

## 哪些是真实数据派生的

- `data_dictionary.md`：`data/sales.csv` 的字段字典，数字全部由脚本
  从 CSV 实算得出（10,000 行、2009-12-01 至 2010-12-09、总销售额 £209,459.34）。
- `sales_patterns.md`：同一份 CSV 的销售规律摘要，品类占比、月度趋势、
  Top 商品、地区分布也全部实算得出。
- `returns_policy_note.md`：说明哪些退货规则是示例、哪些能从数据推导——
  结论是：清洗时已删掉取消订单，CSV 里没有退货记录，所以**没有任何退货规则
  能从数据推导**，`returns.md` 的全部条款都只能当示例。

## 怎么换成你自己的文档

1. 把 7 篇示例规则删掉或替换成你公司的真实制度文档（.md 格式，一篇一个主题）。
2. 把 `data_dictionary.md`、`sales_patterns.md` 按你的真实数据重算一遍
   （数字不要手写，跑脚本算：见 `scripts/rebuild_rag_index.py` 的说明）。
3. 跑 `python scripts/rebuild_rag_index.py` 重建向量索引，
   它会重新切块、重新编码、打印块数。
4. 跑 `python eval/run_eval.py`，并按新文档更新 `eval/questions.json`
   里的期望文档与期望关键词（旧题是按示例文档写的，换文档必须换题，
   否则 recall 数字没有意义）。

## 注意

- 本文件（README.md）不参与检索：`rag.py` 的 `chunk_docs()` 会跳过它，
  只检索业务内容文档。
- 检索只认 `docs/*.md`，子目录、其他格式（.txt/.pdf）不会被读到。
