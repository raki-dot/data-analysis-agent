"""工具层：Agent 能调用的 5 个工具。

每个工具都有明确的描述和 JSON Schema（见 TOOLS 字典），
供 LLM / DemoPlanner 选择。工具本身只做一件事，不做决策。

新增：validate_tool_args() —— 在执行前按 JSON Schema 校验 action_input
（必填字段、类型、枚举、数组长度），校验失败时返回明确的中文错误，
由 agent.py 当作 Observation 反馈给 LLM 纠错，而不是直接崩溃。
这就是面试常问的“JSON Schema / pydantic 校验”在本项目里的落地点
（这里用手写校验代替 pydantic，保持零额外依赖，逻辑等价）。
"""
import re
import sqlite3
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # 无显示器也能出图
import matplotlib.pyplot as plt
import pandas as pd

BASE = Path(__file__).resolve().parent
DATA_CSV = BASE / "data" / "sales.csv"
DOCS_DIR = BASE / "docs"
OUTPUT_DIR = BASE / "output"

# 工具描述 + JSON Schema，照着面试常问的 Function Calling 写法来写
TOOLS = {
    "sql_query": {
        "description": "在销售数据上执行只读 SQL 查询。只能用 SELECT，禁止增删改。",
        "parameters": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "SELECT 语句，如 SELECT category, SUM(amount) FROM sales GROUP BY category"},
            },
            "required": ["sql"],
        },
    },
    "pandas_analyze": {
        "description": "用 pandas 做分组汇总：按品类汇总、按月趋势、销量 Top 商品、品类排名、月度趋势含环比同比、Top 商品与地区。",
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["by_category", "monthly_trend", "top_products", "rfm", "yoy", "top_products_regions"],
                         "description": "by_category=按品类汇总，monthly_trend=按月趋势，top_products=销量 Top5 商品，rfm=品类排名+客单价（无客户 ID，做不了真 RFM），yoy=月度趋势含环比/同比，top_products_regions=Top10 商品与地区"},
            },
            "required": ["mode"],
        },
    },
    "rag_search": {
        "description": "在 docs/ 业务文档里按关键词检索业务规则，如退货、促销、品类说明。旧的关键词行匹配，仅作兜底。",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索关键词，如 退货规则"},
            },
            "required": ["query"],
        },
    },
    "rag_search_v2": {
        "description": "在 docs/ 业务文档里做向量检索（Embedding all-MiniLM-L6-v2 384 维 + FAISS 向量库，与手写 BM25 混合，0.6/0.4 加权，取 Top 5），返回最相关的文本块，含来源文件、块号、分数与实际检索路；比关键词 rag_search 更能处理同义问法，如退货期限、促销门槛、库存规则、统计口径。Embedding 不可用时自动退回 TF-IDF + BM25，并在结果里写明。",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "自然语言检索问题，如 未开封商品几天内可以退货"},
            },
            "required": ["query"],
        },
    },
    "chart": {
        "description": "把一组（标签，数值）画成柱状图或折线图，保存到 output/chart.png。",
        "parameters": {
            "type": "object",
            "properties": {
                "labels": {"type": "array", "items": {"type": "string"}},
                "values": {"type": "array", "items": {"type": "number"}},
                "kind": {"type": "string", "enum": ["bar", "line"], "description": "bar=柱状图，line=折线图"},
                "title": {"type": "string"},
            },
            "required": ["labels", "values"],
        },
    },
}


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def validate_tool_args(tool_name: str, args) -> str | None:
    """按 TOOLS[tool_name] 的 JSON Schema 校验 args。

    返回 None 表示通过；返回中文错误字符串表示失败。
    校验项：工具存在、args 是对象、必填字段、字段类型、枚举值、
    数组元素类型、labels 与 values 长度一致且非空。
    """
    if tool_name not in TOOLS:
        return f"未知工具 {tool_name}，可用工具：{', '.join(TOOLS)}"
    if not isinstance(args, dict):
        return "action_input 必须是对象（JSON Object）"
    schema = TOOLS[tool_name]["parameters"]
    props = schema.get("properties", {})
    for field in schema.get("required", []):
        if field not in args or args[field] is None:
            return f"缺少必填参数 {field}"
    # 通用类型 / 枚举校验
    for field, spec in props.items():
        if field not in args:
            continue
        v = args[field]
        t = spec.get("type")
        if t == "string" and not isinstance(v, str):
            return f"参数 {field} 必须是字符串，实际是 {type(v).__name__}"
        if t == "string" and isinstance(v, str) and not v.strip() and field in schema.get("required", []):
            return f"参数 {field} 不能为空字符串"
        if t == "number" and not _is_number(v):
            return f"参数 {field} 必须是数字，实际是 {type(v).__name__}"
        if "enum" in spec and v not in spec["enum"]:
            return f"参数 {field} 必须是 {spec['enum']} 之一，实际是 {v!r}"
        if t == "array":
            if not isinstance(v, list):
                return f"参数 {field} 必须是数组，实际是 {type(v).__name__}"
            item_type = spec.get("items", {}).get("type")
            for i, item in enumerate(v):
                if item_type == "string" and not isinstance(item, str):
                    return f"参数 {field}[{i}] 必须是字符串"
                if item_type == "number" and not _is_number(item):
                    return f"参数 {field}[{i}] 必须是数字"
    # chart 的跨字段校验：labels 与 values 长度一致且非空
    if tool_name == "chart":
        labels, values = args.get("labels", []), args.get("values", [])
        if isinstance(labels, list) and isinstance(values, list):
            if not labels or not values:
                return "参数 labels / values 不能为空数组"
            if len(labels) != len(values):
                return f"参数 labels（{len(labels)} 个）与 values（{len(values)} 个）长度不一致"
    return None


def _truncate(text: str, limit: int = 3000) -> str:
    """工具返回太长时截断，避免把几万行结果全塞进 LLM 上下文。"""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n……（结果过长，已截断，只保留前 {limit} 字符）"


# SQL 安全检查：只允许 SELECT 开头，禁止写操作关键字
_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|truncate|replace)\b", re.I)


def _load_df() -> pd.DataFrame:
    """读 CSV，跳过第一行注释。"""
    return pd.read_csv(DATA_CSV, comment="#")


def sql_query(sql: str) -> str:
    """只读 SQL：把 CSV 载入内存 SQLite 再查。"""
    sql = sql.strip()
    if not sql.lower().startswith("select"):
        return "错误：sql_query 只允许 SELECT 查询。"
    if _FORBIDDEN.search(sql):
        return "错误：检测到写操作关键字，已拒绝执行。"
    df = _load_df()
    conn = sqlite3.connect(":memory:")
    try:
        df.to_sql("sales", conn, index=False)
        result = pd.read_sql_query(sql, conn)
    except Exception as e:  # noqa: BLE001 - 把数据库报错原样返回给 Agent 当 Observation
        return f"SQL 执行失败：{e}"
    finally:
        conn.close()
    if result.empty:
        return "查询结果为空。"
    return _truncate(result.to_string(index=False))


def pandas_analyze(mode: str) -> str:
    """pandas 分组汇总，返回文本表格。金额单位：英镑 £（UCI Online Retail II 真实数据）。"""
    df = _load_df()
    if mode == "by_category":
        out = df.groupby("category")["amount"].agg(["sum", "count"]).reset_index()
        out = out.rename(columns={"sum": "销售额", "count": "订单数"}).sort_values("销售额", ascending=False)
        return _truncate(out.to_string(index=False))
    if mode == "monthly_trend":
        df["month"] = df["date"].str.slice(0, 7)
        out = df.groupby("month")["amount"].sum().reset_index().rename(columns={"amount": "销售额"})
        return _truncate(out.to_string(index=False))
    if mode == "top_products":
        out = df.groupby("product")["amount"].sum().reset_index().rename(columns={"amount": "销售额"})
        out = out.sort_values("销售额", ascending=False).head(5)
        return _truncate(out.to_string(index=False))
    # 加深版 v2：三个新分析，委托给 analysis.py（延迟导入，避免硬依赖）
    if mode in ("rfm", "yoy", "top_products_regions"):
        from analysis import load_sales, monthly_trend_yoy, rfm_or_category_ranking, top_products_regions
        df2 = load_sales()
        if mode == "rfm":
            return _truncate(rfm_or_category_ranking(df2))
        if mode == "yoy":
            return _truncate(monthly_trend_yoy(df2))
        return _truncate(top_products_regions(df2))
    return f"错误：未知的 mode={mode}，可选 by_category / monthly_trend / top_products / rfm / yoy / top_products_regions。"


def rag_search(query: str) -> str:
    """关键词检索：按行匹配 docs/*.md（跳过 docs/README.md 说明文档），返回命中的段落。

    诚实说明：这是关键词匹配，不是向量检索，没有 Embedding / 向量库。
    向量检索请用 rag_search_v2。
    """
    hits = []
    for md in sorted(DOCS_DIR.glob("*.md")):
        if md.name == "README.md":
            continue
        for line in md.read_text(encoding="utf-8").splitlines():
            if query.strip() and query.strip() in line:
                hits.append(f"[{md.name}] {line.strip()}")
    if not hits:
        return f"在业务文档中没有找到与「{query}」相关的内容。"
    return _truncate("\n".join(hits[:10]))


def rag_search_v2(query: str) -> str:
    """向量检索 v2：Embedding（all-MiniLM-L6-v2，384 维）+ FAISS 向量库，
    与手写 BM25 混合，0.6/0.4 加权，取 Top 5。

    Embedding 不可用（没装 sentence-transformers / torch，或模型下载失败）
    时自动退回 TF-IDF + BM25，并在结果里写明实际用的检索路；
    关键词行匹配只在混合检索返回空时作兜底。
    返回格式：[来源文件#块号] 文本 (score=分数 method=检索路)，每块一段。
    """
    try:
        import rag as _rag
    except ImportError as e:
        return f"rag 模块加载失败：{e}"
    hits = _rag.search_with_fallback(query, top_k=5)
    if not hits:
        return f"在业务文档中没有找到与「{query}」相关的内容。"
    lines = []
    for h in hits:
        lines.append(f"[{h['source']}#{h['chunk_id'].split('#')[-1]}] {h['text']} "
                     f"(score={h['score']} method={h.get('method', '?')})")
    return _truncate("\n\n".join(lines))


def chart(labels, values, kind="bar", title="图表") -> str:
    """画图并保存到 output/chart.png，返回文件路径。

    注意：本机 matplotlib 默认字体没有中文字形，中文标签会显示为空白框，
    所以这里把常见品类名翻译成英文再画图，数据本身不变。
    """
    label_en = {"日用品": "Daily Goods", "零食": "Snacks", "水果": "Fruit", "饮料": "Drinks", "文具": "Stationery"}
    labels = [label_en.get(str(l), str(l)) for l in labels]
    OUTPUT_DIR.mkdir(exist_ok=True)
    plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]
    plt.figure(figsize=(8, 4))
    if kind == "line":
        plt.plot(labels, values, marker="o")
    else:
        plt.bar(labels, values)
    plt.title(title)
    plt.xticks(rotation=30)
    plt.tight_layout()
    path = OUTPUT_DIR / "chart.png"
    plt.savefig(path)
    plt.close()
    return f"图表已保存到 {path}"


def call_tool(tool_name: str, args) -> str:
    """统一入口：先校验参数，再执行；校验失败返回错误文本当 Observation。"""
    err = validate_tool_args(tool_name, args)
    if err:
        return f"参数校验失败：{err}"
    if tool_name == "sql_query":
        return sql_query(args["sql"])
    if tool_name == "pandas_analyze":
        return pandas_analyze(args["mode"])
    if tool_name == "rag_search":
        return rag_search(args["query"])
    if tool_name == "rag_search_v2":
        return rag_search_v2(args["query"])
    if tool_name == "chart":
        return chart(args["labels"], args["values"], args.get("kind", "bar"), args.get("title", "图表"))
    return f"错误：未知工具 {tool_name}。"


# 工具名 -> 函数，供 agent.py 按名调用（走 call_tool 统一校验入口）
TOOL_FUNCS = {
    "sql_query": lambda args: call_tool("sql_query", args),
    "pandas_analyze": lambda args: call_tool("pandas_analyze", args),
    "rag_search": lambda args: call_tool("rag_search", args),
    "rag_search_v2": lambda args: call_tool("rag_search_v2", args),
    "chart": lambda args: call_tool("chart", args),
}
