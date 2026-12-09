"""向量检索 RAG（rag.py）：替换 tools.py 里旧的关键词 rag_search。

诚实说明（面试时要能讲清）：
- 这里用的是 sklearn TF-IDF（字符 n-gram）+ 手写 BM25 的混合检索，
  不是 Embedding，也没有向量数据库（Milvus / FAISS 都没用）。
- TF-IDF 把每段文本变成稀疏词频向量，用余弦相似度衡量“像不像”；
  BM25 是经典的词频排序公式，对短查询更友好；两者归一化后加权融合。
- sentence-transformers 需要装 torch（约 800MB+），本机不装，
  所以本模块不声称使用任何 Embedding 模型。
- 关键词行匹配 search_keyword() 只保留作兜底（旧行为），
  正常检索走 search() 的混合分数。

用法：
    python rag.py "退货规则"            # 混合检索，打印 Top 5 文本块
    python rag.py "退货规则" --top-k 3
    python rag.py "退货规则" --keyword  # 只用旧的关键词行匹配兜底
"""
import math
import re
import sys
from collections import Counter
from pathlib import Path

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity

    _HAS_SKLEARN = True
except ImportError:  # 没装 sklearn 时只用 BM25，不崩
    _HAS_SKLEARN = False

BASE = Path(__file__).resolve().parent
DOCS_DIR = BASE / "docs"

CHUNK_SIZE = 400   # 每块目标约 400 字符
TOP_K_DEFAULT = 5
W_TFIDF = 0.6      # 混合权重：TF-IDF 占 0.6
W_BM25 = 0.4       # 混合权重：BM25 占 0.4

# BM25 参数（经典默认值）
BM25_K1 = 1.5
BM25_B = 0.75


# ---------------------------------------------------------------- 分词
def tokenize(text: str) -> list[str]:
    """中文分词：字符 2-gram + 3-gram。

    中文词之间没有空格，词级分词要上 jieba 等额外依赖；
    字符 n-gram 不用分词器，对“退货规则”“满100减10”这类短语同样能命中，
    是中文检索里常用的轻量做法。TfidfVectorizer 的 analyzer="char"
    用的就是同一套 n-gram，两边保持一致。
    """
    text = re.sub(r"\s+", "", text)  # 去空白，字符 n-gram 不需要空格
    grams: list[str] = []
    for n in (2, 3):
        grams.extend(text[i : i + n] for i in range(len(text) - n + 1))
    return grams


# ---------------------------------------------------------------- 切块
def _split_sentences(text: str) -> list[str]:
    """按句号 / 分号 / 换行把文本切成句子，句子是切块的最小单位。"""
    parts = re.split(r"(?<=[。；！？\n])", text)
    return [p.strip() for p in parts if p.strip()]


def chunk_docs(docs_dir: Path = DOCS_DIR) -> list[dict]:
    """把 docs/*.md 全部切块。

    每块约 300–500 字符（目标 400），块与块之间保留上一句作重叠，
    避免一句话被拦腰切断。每块带 id（形如 sales_policy.md#3）、
    source（文件名）、text。
    """
    chunks: list[dict] = []
    for md in sorted(docs_dir.glob("*.md")):
        text = md.read_text(encoding="utf-8")
        sentences = _split_sentences(text)
        parts: list[str] = []  # 当前块正在累积的句子
        cur_len = 0
        n = 0                  # 该文件的块序号
        for sent in sentences:
            if parts and cur_len + len(sent) > CHUNK_SIZE:
                n += 1
                chunks.append({"chunk_id": f"{md.name}#{n}", "source": md.name,
                               "text": "\n".join(parts)})
                # 重叠：新块以旧块最后一句开头
                parts, cur_len = [parts[-1]], len(parts[-1])
            parts.append(sent)
            cur_len += len(sent)
        if parts:
            n += 1
            chunks.append({"chunk_id": f"{md.name}#{n}", "source": md.name,
                           "text": "\n".join(parts)})
    return chunks


# ---------------------------------------------------------------- 索引
class RagIndex:
    """TF-IDF + BM25 混合索引：建一次，多次查。"""

    def __init__(self, docs_dir: Path = DOCS_DIR) -> None:
        self.chunks = chunk_docs(docs_dir)
        self.texts = [c["text"] for c in self.chunks]
        self.n_docs = len(self.texts)

        # TF-IDF：字符 2–3 gram，和 tokenize() 保持同一套切分
        self.vectorizer = None
        self.tfidf_matrix = None
        if _HAS_SKLEARN and self.texts:
            self.vectorizer = TfidfVectorizer(analyzer="char", ngram_range=(2, 3))
            self.tfidf_matrix = self.vectorizer.fit_transform(self.texts)

        # BM25：手写，不额外装依赖；先算好每块的词频和平均长度
        self.doc_tokens = [tokenize(t) for t in self.texts]
        self.doc_len = [len(t) for t in self.doc_tokens]
        self.avg_len = sum(self.doc_len) / max(self.n_docs, 1)
        df = Counter()
        for toks in self.doc_tokens:
            df.update(set(toks))
        self.idf = {
            term: math.log(1 + (self.n_docs - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    # -- TF-IDF 余弦相似度 ------------------------------------------------
    def _tfidf_scores(self, query: str) -> list[float]:
        if not _HAS_SKLEARN or self.vectorizer is None or self.tfidf_matrix is None:
            return [0.0] * self.n_docs
        q_vec = self.vectorizer.transform([query])
        sims = cosine_similarity(q_vec, self.tfidf_matrix)[0]
        return [float(s) for s in sims]

    # -- BM25 -------------------------------------------------------------
    def _bm25_scores(self, query: str) -> list[float]:
        q_terms = tokenize(query)
        if not q_terms or not self.doc_tokens:
            return [0.0] * self.n_docs
        q_tf = Counter(q_terms)
        scores = []
        for toks, length in zip(self.doc_tokens, self.doc_len):
            tf = Counter(toks)
            s = 0.0
            for term, qf in q_tf.items():
                if term not in tf:
                    continue
                f = tf[term]
                denom = f + BM25_K1 * (1 - BM25_B + BM25_B * length / max(self.avg_len, 1))
                s += self.idf.get(term, 0.0) * f * (BM25_K1 + 1) / denom
            scores.append(s)
        return scores

    # -- 归一化 + 混合 ------------------------------------------------------
    @staticmethod
    def _minmax(scores: list[float]) -> list[float]:
        """min-max 归一化到 [0, 1]：让 TF-IDF 和 BM25 的量纲对齐再加权。"""
        lo, hi = min(scores), max(scores)
        if hi <= lo:
            return [0.0] * len(scores)
        return [(s - lo) / (hi - lo) for s in scores]

    def search(self, query: str, top_k: int = TOP_K_DEFAULT) -> list[dict]:
        """混合检索：0.6 * TF-IDF 余弦 + 0.4 * BM25，返回 Top K 文本块。"""
        query = (query or "").strip()
        if not query or not self.chunks:
            return []
        tfidf = self._minmax(self._tfidf_scores(query))
        bm25 = self._minmax(self._bm25_scores(query))
        combined = [W_TFIDF * t + W_BM25 * b for t, b in zip(tfidf, bm25)]
        ranked = sorted(range(self.n_docs), key=lambda i: combined[i], reverse=True)
        out = []
        for i in ranked[:top_k]:
            if combined[i] <= 0:
                break  # 分数为 0 说明和查询完全无关，不返回
            out.append({
                "chunk_id": self.chunks[i]["chunk_id"],
                "source": self.chunks[i]["source"],
                "score": round(combined[i], 4),
                "text": self.chunks[i]["text"],
            })
        return out


# 模块级单例：索引只建一次，重复查询不再重复切块 / 拟合
_INDEX: RagIndex | None = None


def _get_index() -> RagIndex:
    global _INDEX
    if _INDEX is None:
        _INDEX = RagIndex()
    return _INDEX


def search(query: str, top_k: int = TOP_K_DEFAULT) -> list[dict]:
    """对外入口：混合向量检索，返回 [{chunk_id, source, score, text}]。"""
    return _get_index().search(query, top_k=top_k)


# ---------------------------------------------------------------- 关键词兜底
def search_keyword(query: str) -> list[dict]:
    """旧的关键词行匹配（兜底）：query 原样出现在某行就命中。

    只在混合检索返回空时用。返回结构与 search() 一致，
    score 固定为 1.0（行匹配不排序），chunk_id 用“文件名#行号”。
    """
    query = (query or "").strip()
    if not query:
        return []
    hits: list[dict] = []
    for md in sorted(DOCS_DIR.glob("*.md")):
        for ln, line in enumerate(md.read_text(encoding="utf-8").splitlines(), start=1):
            if query in line and line.strip():
                hits.append({
                    "chunk_id": f"{md.name}#{ln}",
                    "source": md.name,
                    "score": 1.0,
                    "text": line.strip(),
                })
            if len(hits) >= 10:
                return hits
    return hits


def search_with_fallback(query: str, top_k: int = TOP_K_DEFAULT) -> list[dict]:
    """先混合检索，空结果时自动降级到关键词行匹配。"""
    hits = search(query, top_k=top_k)
    return hits if hits else search_keyword(query)


# ---------------------------------------------------------------- CLI
def _print_results(results: list[dict], query: str) -> None:
    if not results:
        print(f"没有找到与「{query}」相关的内容。")
        return
    for rank, r in enumerate(results, start=1):
        print(f"[{rank}] {r['chunk_id']}  score={r['score']}")
        print(f"    {r['text']}")
        print()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="RAG 混合检索测试（TF-IDF + BM25）")
    parser.add_argument("query", help="检索问题，如 退货规则")
    parser.add_argument("--top-k", type=int, default=TOP_K_DEFAULT)
    parser.add_argument("--keyword", action="store_true", help="只用关键词行匹配兜底")
    args = parser.parse_args()
    if args.keyword:
        _print_results(search_keyword(args.query), args.query)
    else:
        _print_results(search(args.query, top_k=args.top_k), args.query)
