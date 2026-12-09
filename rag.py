"""向量检索 RAG（rag.py）：Embedding + 向量库 + BM25 混合检索。

诚实说明（面试时要能讲清）：
- 主路：sentence-transformers all-MiniLM-L6-v2（384 维）做 Embedding，
  向量存在 FAISS（IndexFlatIP，查之前做 L2 归一化，等价于余弦相似度），
  再和手写 BM25 按 0.6 / 0.4 加权混合，取 Top 5。
- 兜底：如果本机装不上 sentence-transformers / torch（见下），或模型下载失败，
  自动退回 sklearn TF-IDF（字符 2-3 gram）+ BM25，method 字段会写明
  用的是哪一路，绝不把 TF-IDF 说成 Embedding。
- Odyfree 的 /v1/embeddings 在 2026-12-09 实测不存在：
  同一个 Key 调 /v1/models 正常返回 24 个 Gemini 对话模型，
  但 POST /v1/embeddings 返回 404 page not found（两个候选模型名都试过），
  所以本项目没有接 Odyfree 做 Embedding，也没有把任何 Key 写进代码或文件。
- 关键词行匹配 search_keyword() 只保留作兜底（旧行为），
  正常检索走 search() 的混合分数。

为什么是 all-MiniLM-L6-v2：384 维、约 90MB，英文小模型但对中文短句
（本项目 docs 以中文规则为主）也能给出可用的语义向量；更大的多语言模型
（如 paraphrase-multilingual-MiniLM-L12-v2，470MB）效果更好但下载和内存
都更贵，本项目文档只有 20-30 块，先用轻量模型，换模型只需改
EMBEDDING_MODEL 并重建索引。

为什么是 FAISS 而不是 ChromaDB：本项目只有几十个向量、单机离线、
不需要元数据过滤和持久服务；FAISS 的 IndexFlatIP 是纯向量索引，
faiss-cpu 一个轮子就能装（约 30MB），读写就是 write_index / read_index，
没有 ChromaDB 的服务进程和 sqlite 依赖。数据量上万、要按元数据过滤时
再考虑 ChromaDB / Milvus。

向量库位置：rag_index/（index.faiss + embeddings.npy + chunks.json +
meta.json）。索引很小（几十块 × 384 维 ≈ 几十 KB），可以随仓库提交；
改了 docs/ 或换了模型后跑 `python scripts/rebuild_rag_index.py` 重建，
RagIndex 也会在 chunk 哈希对不上时自动重建。

用法：
    python rag.py "退货规则"            # 混合检索，打印 Top 5 文本块
    python rag.py "退货规则" --top-k 3
    python rag.py "退货规则" --rebuild  # 强制重建索引
    python rag.py "退货规则" --keyword  # 只用旧的关键词行匹配兜底
"""
import hashlib
import json
import math
import os
import re
import sys
from collections import Counter
from pathlib import Path

try:
    import numpy as np

    _HAS_NUMPY = True
except ImportError:
    np = None  # type: ignore
    _HAS_NUMPY = False

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity

    _HAS_SKLEARN = True
except ImportError:  # 没装 sklearn 时只用 BM25，不崩
    _HAS_SKLEARN = False

try:
    import faiss  # faiss-cpu：向量库

    _HAS_FAISS = True
except ImportError:
    faiss = None  # type: ignore
    _HAS_FAISS = False

BASE = Path(__file__).resolve().parent
DOCS_DIR = BASE / "docs"
INDEX_DIR = BASE / "rag_index"

CHUNK_SIZE = 400   # 每块目标约 400 字符
TOP_K_DEFAULT = 5
W_EMB = 0.6        # 混合权重：Embedding 余弦占 0.6
W_BM25 = 0.4       # 混合权重：BM25 占 0.4
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"  # 384 维
EMBEDDING_DIM = 384

# BM25 参数（经典默认值）
BM25_K1 = 1.5
BM25_B = 0.75

# docs/ 里不参与检索的文件：说明文档只给人看，不当业务规则。
SKIP_DOCS = {"README.md"}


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
    """把 docs/*.md 全部切块（跳过 SKIP_DOCS，如 README.md）。

    每块约 300–500 字符（目标 400），块与块之间保留上一句作重叠，
    避免一句话被拦腰切断。每块带 id（形如 sales_policy.md#3）、
    source（文件名）、text。
    """
    chunks: list[dict] = []
    for md in sorted(docs_dir.glob("*.md")):
        if md.name in SKIP_DOCS:
            continue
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


def _chunk_hash(chunks: list[dict]) -> str:
    """chunk 内容的哈希：docs/ 改了、换了模型都要重建索引，靠它发现。"""
    h = hashlib.sha256()
    for c in chunks:
        h.update((c["chunk_id"] + "\n" + c["text"]).encode("utf-8"))
    return h.hexdigest()[:16]


# ---------------------------------------------------------------- Embedding 后端
class EmbeddingBackend:
    """Embedding 编码器：优先 sentence-transformers，否则返回 None 让调用方兜底。

    模型只在第一次 encode 时懒加载（import torch + 下载约 90MB 模型要时间），
    避免 `import rag` 就卡住。模型下载失败 / 没装 torch 时返回 None，
    不抛异常——上层自动退回 TF-IDF，并在 method 里写明。
    """

    def __init__(self, model_name: str = EMBEDDING_MODEL) -> None:
        self.model_name = model_name
        self.dim = EMBEDDING_DIM
        self._model = None
        self._load_error: str | None = None
        self._tried = False

    def _load(self) -> bool:
        if self._tried:
            return self._model is not None
        self._tried = True
        try:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name)
        except Exception as e:  # noqa: BLE001 - 没装 torch / 断网都走兜底
            self._load_error = f"{type(e).__name__}: {e}"
            self._model = None
        return self._model is not None

    def encode(self, texts: list[str]):
        """返回 L2 归一化后的 float32 向量（n, dim）；失败返回 None。"""
        if not _HAS_NUMPY or not texts:
            return None
        if not self._load():
            return None
        try:
            vecs = self._model.encode(texts, normalize_embeddings=True,
                                      convert_to_numpy=True)
        except Exception as e:  # noqa: BLE001 - 编码失败也走兜底
            self._load_error = f"{type(e).__name__}: {e}"
            return None
        return np.asarray(vecs, dtype=np.float32)


# ---------------------------------------------------------------- 索引
class RagIndex:
    """Embedding + FAISS + BM25 混合索引：建一次，多次查。

    持久化在 rag_index/：index.faiss（FAISS 索引）+ embeddings.npy（向量备份，
    没装 FAISS 时用 numpy 算余弦）+ chunks.json + meta.json（含 chunk 哈希、
    模型名、向量库类型）。启动时哈希对不上就自动重建。
    """

    def __init__(self, docs_dir: Path = DOCS_DIR, index_dir: Path = INDEX_DIR,
                 rebuild: bool = False) -> None:
        self.docs_dir = Path(docs_dir)
        self.index_dir = Path(index_dir)
        self.chunks = chunk_docs(self.docs_dir)
        self.texts = [c["text"] for c in self.chunks]
        self.n_docs = len(self.texts)
        self.chunk_hash = _chunk_hash(self.chunks)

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

        # TF-IDF（兜底路）：字符 2–3 gram，和 tokenize() 保持同一套切分
        self.vectorizer = None
        self.tfidf_matrix = None
        if _HAS_SKLEARN and self.texts:
            self.vectorizer = TfidfVectorizer(analyzer="char", ngram_range=(2, 3))
            self.tfidf_matrix = self.vectorizer.fit_transform(self.texts)

        # 主路：Embedding + 向量库
        self.embedding = EmbeddingBackend()
        self.embeddings = None          # np.ndarray (n, 384) 或 None
        self.faiss_index = None
        self.vector_store = "none"      # faiss | numpy | none
        self.backend = "tfidf"          # embedding | tfidf（实际生效的路）
        self.backend_note = ""
        if self.texts:
            loaded = False if rebuild else self._load_persisted()
            if not loaded:
                self._build_vectors()

    # -- 持久化 -------------------------------------------------------------
    def _meta(self) -> dict:
        return {
            "model": EMBEDDING_MODEL,
            "dim": EMBEDDING_DIM,
            "backend": self.backend,
            "vector_store": self.vector_store,
            "weights": {"embedding": W_EMB, "bm25": W_BM25},
            "chunk_count": self.n_docs,
            "chunk_hash": self.chunk_hash,
        }

    def _save(self) -> None:
        """把向量、chunk、meta 写进 rag_index/。"""
        if self.embeddings is None:
            return
        self.index_dir.mkdir(parents=True, exist_ok=True)
        np.save(self.index_dir / "embeddings.npy", self.embeddings)
        (self.index_dir / "chunks.json").write_text(
            json.dumps(self.chunks, ensure_ascii=False, indent=2), encoding="utf-8")
        (self.index_dir / "meta.json").write_text(
            json.dumps(self._meta(), ensure_ascii=False, indent=2), encoding="utf-8")
        if self.faiss_index is not None and _HAS_FAISS:
            faiss.write_index(self.faiss_index, str(self.index_dir / "index.faiss"))

    def _load_persisted(self) -> bool:
        """读 rag_index/：meta 里的 chunk 哈希、模型名对不上就返回 False（触发重建）。"""
        meta_path = self.index_dir / "meta.json"
        emb_path = self.index_dir / "embeddings.npy"
        chunks_path = self.index_dir / "chunks.json"
        if not (meta_path.exists() and emb_path.exists() and chunks_path.exists()):
            return False
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if meta.get("chunk_hash") != self.chunk_hash:
                return False
            if meta.get("model") != EMBEDDING_MODEL:
                return False
            if meta.get("backend") != "embedding":
                return False
            saved_chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
            if [c["chunk_id"] for c in saved_chunks] != [c["chunk_id"] for c in self.chunks]:
                return False
            vecs = np.load(emb_path)
            if vecs.shape != (self.n_docs, EMBEDDING_DIM):
                return False
        except Exception:  # noqa: BLE001 - 索引文件损坏就重建，不崩
            return False
        self.embeddings = np.asarray(vecs, dtype=np.float32)
        self.backend = "embedding"
        self.vector_store = "numpy"
        faiss_path = self.index_dir / "index.faiss"
        if _HAS_FAISS and faiss_path.exists():
            try:
                self.faiss_index = faiss.read_index(str(faiss_path))
                self.vector_store = "faiss"
            except Exception:  # noqa: BLE001 - FAISS 文件坏了就用 numpy 算
                self.faiss_index = None
        return True

    def _build_vectors(self) -> None:
        """编码全部 chunk：Embedding 成功走主路，失败走 TF-IDF 兜底。"""
        vecs = self.embedding.encode(self.texts)
        if vecs is None or len(vecs) != self.n_docs:
            self.backend = "tfidf"
            self.vector_store = "none"
            self.backend_note = (
                "Embedding 不可用（" + (self.embedding._load_error or "未知原因") + "），"
                "已退回 TF-IDF + BM25；装好 sentence-transformers 后重建索引即可恢复主路。"
            )
            return
        self.embeddings = np.asarray(vecs, dtype=np.float32)
        self.backend = "embedding"
        self.vector_store = "numpy"
        if _HAS_FAISS:
            try:
                index = faiss.IndexFlatIP(EMBEDDING_DIM)  # 内积 + 归一化向量 = 余弦
                index.add(self.embeddings)
                self.faiss_index = index
                self.vector_store = "faiss"
            except Exception:  # noqa: BLE001 - FAISS 建失败就用 numpy 算余弦
                self.faiss_index = None
        self._save()

    # -- 向量余弦 -------------------------------------------------------------
    def _embedding_scores(self, query: str) -> tuple[list[float], list[int]]:
        """返回（每块的余弦分数，候选块下标）。FAISS 查 Top 3K 候选，BM25 只在候选里算。"""
        if self.embeddings is None or not _HAS_NUMPY:
            return [0.0] * self.n_docs, []
        q_vec = self.embedding.encode([query])
        if q_vec is None:
            return [0.0] * self.n_docs, []
        k = min(self.n_docs, TOP_K_DEFAULT * 3)
        if self.faiss_index is not None:
            sims, idxs = self.faiss_index.search(np.asarray(q_vec, dtype=np.float32), k)
            cand = [int(i) for i in idxs[0] if i >= 0]
            scores = {int(i): float(s) for i, s in zip(idxs[0], sims[0]) if i >= 0}
        else:  # 没装 FAISS：numpy 直接算全部余弦（向量已归一化，点积即余弦）
            sims = (self.embeddings @ np.asarray(q_vec[0], dtype=np.float32)).tolist()
            cand = sorted(range(self.n_docs), key=lambda i: sims[i], reverse=True)[:k]
            scores = {i: float(sims[i]) for i in range(self.n_docs)}
        full = [scores.get(i, 0.0) for i in range(self.n_docs)]
        return full, cand

    # -- TF-IDF 余弦相似度（兜底路）--------------------------------------------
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
        """min-max 归一化到 [0, 1]：让两路分数的量纲对齐再加权。"""
        lo, hi = min(scores), max(scores)
        if hi <= lo:
            return [0.0] * len(scores)
        return [(s - lo) / (hi - lo) for s in scores]

    def search(self, query: str, top_k: int = TOP_K_DEFAULT) -> list[dict]:
        """混合检索：0.6 * Embedding 余弦（或兜底 TF-IDF）+ 0.4 * BM25，返回 Top K 文本块。

        每条结果带 chunk_id、source、score（混合分，[0, 1]）、
        emb_score / bm25_score（两路归一化分）、method（实际用的检索路）、text。
        """
        query = (query or "").strip()
        if not query or not self.chunks:
            return []
        if self.backend == "embedding":
            vec_scores, cand = self._embedding_scores(query)
            if not cand:  # 编码失败：本轮退回 TF-IDF，不返回空
                vec_scores = self._tfidf_scores(query)
                method = "tfidf+bm25(fallback)"
                cand = list(range(self.n_docs))
            else:
                method = "embedding+bm25" + ("(faiss)" if self.vector_store == "faiss" else "(numpy)")
        else:
            vec_scores = self._tfidf_scores(query)
            method = "tfidf+bm25(fallback)"
            cand = list(range(self.n_docs))
        bm25 = self._bm25_scores(query)
        vec_norm = self._minmax(vec_scores)
        bm25_norm = self._minmax(bm25)
        combined = [W_EMB * v + W_BM25 * b for v, b in zip(vec_norm, bm25_norm)]
        ranked = sorted(cand, key=lambda i: combined[i], reverse=True)
        out = []
        for i in ranked[:top_k]:
            if combined[i] <= 0:
                break  # 分数为 0 说明和查询完全无关，不返回
            out.append({
                "chunk_id": self.chunks[i]["chunk_id"],
                "source": self.chunks[i]["source"],
                "score": round(combined[i], 4),
                "emb_score": round(vec_norm[i], 4),
                "bm25_score": round(bm25_norm[i], 4),
                "method": method,
                "text": self.chunks[i]["text"],
            })
        return out

    def describe(self) -> str:
        """一句话说清当前生效的检索配置（供 eval 报告和面试回答用）。"""
        if self.backend == "embedding":
            store = "FAISS IndexFlatIP" if self.vector_store == "faiss" else "numpy 余弦（未装 FAISS）"
            return (f"Embedding {EMBEDDING_MODEL}（{EMBEDDING_DIM} 维）+ {store} + "
                    f"BM25，{W_EMB}/{W_BM25} 加权，{self.n_docs} 块")
        note = f"（{self.backend_note}）" if self.backend_note else ""
        return (f"TF-IDF（字符 2-3 gram）+ BM25 兜底，{W_EMB}/{W_BM25} 加权，"
                f"{self.n_docs} 块{note}")


# 模块级单例：索引只建一次，重复查询不再重复切块 / 编码
_INDEX: RagIndex | None = None


def _get_index() -> RagIndex:
    global _INDEX
    if _INDEX is None:
        _INDEX = RagIndex()
    return _INDEX


def search(query: str, top_k: int = TOP_K_DEFAULT) -> list[dict]:
    """对外入口：混合向量检索，返回 [{chunk_id, source, score, emb_score,
    bm25_score, method, text}]。"""
    return _get_index().search(query, top_k=top_k)


def describe() -> str:
    """对外入口：当前检索配置的一句话描述。"""
    return _get_index().describe()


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
        if md.name in SKIP_DOCS:
            continue
        for ln, line in enumerate(md.read_text(encoding="utf-8").splitlines(), start=1):
            if query in line and line.strip():
                hits.append({
                    "chunk_id": f"{md.name}#{ln}",
                    "source": md.name,
                    "score": 1.0,
                    "emb_score": 1.0,
                    "bm25_score": 1.0,
                    "method": "keyword(fallback)",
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
        print(f"[{rank}] {r['chunk_id']}  score={r['score']}  method={r.get('method', '?')}")
        print(f"    {r['text']}")
        print()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="RAG 混合检索测试（Embedding + FAISS + BM25）")
    parser.add_argument("query", help="检索问题，如 退货规则")
    parser.add_argument("--top-k", type=int, default=TOP_K_DEFAULT)
    parser.add_argument("--rebuild", action="store_true", help="强制重建向量索引")
    parser.add_argument("--keyword", action="store_true", help="只用关键词行匹配兜底")
    args = parser.parse_args()
    if args.keyword:
        _print_results(search_keyword(args.query), args.query)
    else:
        if args.rebuild:
            _INDEX = RagIndex(rebuild=True)
        print(f"检索配置：{describe()}")
        _print_results(search(args.query, top_k=args.top_k), args.query)
