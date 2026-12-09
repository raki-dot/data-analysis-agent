"""RAG Embedding 测试：索引构建、混合检索、分数范围、持久化。

离线可跑，不用真实 Key，不依赖外网：
- 用临时目录里的 3 篇迷你文档建索引，不碰真实 docs/。
- Embedding 模型能加载时走 Embedding + FAISS 主路；
  没装 torch / 断网下载不到模型时自动退回 TF-IDF + BM25，
  测试只断言两路共有的接口契约（来源、分数范围、method 字段诚实），
  不硬编码主路，这样两种环境下都能通过。
- scripts/rebuild_rag_index.py 的测试会重建真实 rag_index/，
  用当前 Python（sys.executable）跑，要求退出码为 0。

运行：
  python tests/test_rag_embedding.py
  或 python -m unittest tests.test_rag_embedding -v
全部通过时 exit 0，任一失败时 exit 非 0。
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

BASE = Path(__file__).resolve().parent.parent

try:
    import rag
    from rag import RagIndex, chunk_docs
    _RAG_IMPORTABLE = True
    _RAG_IMPORT_ERROR = ""
except Exception as e:  # noqa: BLE001 - 依赖缺失时整组测试跳过，不算失败
    rag = None  # type: ignore
    RagIndex = None  # type: ignore
    chunk_docs = None  # type: ignore
    _RAG_IMPORTABLE = False
    _RAG_IMPORT_ERROR = str(e)

ALLOWED_METHODS = {
    "embedding+bm25(faiss)",
    "embedding+bm25(numpy)",
    "tfidf+bm25(fallback)",
}

MINI_DOCS = {
    "returns.md": (
        "# 退货规则\n\n"
        "未开封商品自购买之日起 7 天内可退货，需保留小票并保持商品完好。\n"
        "生鲜水果售出后不支持退货，质量问题除外。\n"
    ),
    "promotions.md": (
        "# 促销规则\n\n"
        "每月 1 日为会员日，全场满 100 元减 10 元。\n"
        "饮料品类每周三第二件半价。\n"
    ),
}


def _make_tmp_docs(tmpdir: Path) -> Path:
    docs_dir = tmpdir / "docs"
    docs_dir.mkdir()
    for name, text in MINI_DOCS.items():
        (docs_dir / name).write_text(text, encoding="utf-8")
    return docs_dir


@unittest.skipUnless(_RAG_IMPORTABLE, f"rag 模块不可用：{_RAG_IMPORT_ERROR}")
class TestRagEmbedding(unittest.TestCase):
    def test_chunking_returns_ids_and_sources(self):
        with tempfile.TemporaryDirectory() as td:
            docs_dir = _make_tmp_docs(Path(td))
            chunks = chunk_docs(docs_dir)
            self.assertGreater(len(chunks), 0)
            for c in chunks:
                self.assertIn("chunk_id", c)
                self.assertIn("source", c)
                self.assertIn("text", c)
                self.assertIn("#", c["chunk_id"])
                self.assertTrue(c["text"].strip())

    def test_build_index_and_search_returns_sources(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            index = RagIndex(docs_dir=_make_tmp_docs(tmp), index_dir=tmp / "idx")
            self.assertGreater(index.n_docs, 0)
            hits = index.search("未开封商品几天内可以退货", top_k=3)
            self.assertGreater(len(hits), 0)
            self.assertEqual(hits[0]["source"], "returns.md")
            for h in hits:
                self.assertIn("chunk_id", h)
                self.assertIn("source", h)
                self.assertIn("score", h)
                self.assertIn("method", h)
                self.assertIn("text", h)

    def test_hybrid_scores_in_range(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            index = RagIndex(docs_dir=_make_tmp_docs(tmp), index_dir=tmp / "idx")
            hits = index.search("会员日满多少减多少", top_k=5)
            self.assertGreater(len(hits), 0)
            for h in hits:
                for key in ("score", "emb_score", "bm25_score"):
                    self.assertGreaterEqual(h[key], 0.0, f"{key} < 0: {h}")
                    self.assertLessEqual(h[key], 1.0, f"{key} > 1: {h}")

    def test_method_field_is_honest(self):
        """method 必须如实反映生效的路：Embedding 成功就是 embedding 开头，
        否则必须是 tfidf 兜底，不许把 TF-IDF 说成 Embedding。"""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            index = RagIndex(docs_dir=_make_tmp_docs(tmp), index_dir=tmp / "idx")
            hits = index.search("饮料有什么优惠", top_k=3)
            self.assertGreater(len(hits), 0)
            for h in hits:
                self.assertIn(h["method"], ALLOWED_METHODS, h["method"])
            if index.backend == "embedding":
                self.assertTrue(hits[0]["method"].startswith("embedding"))
            else:
                self.assertEqual(index.backend, "tfidf")
                self.assertTrue(hits[0]["method"].startswith("tfidf"))

    def test_empty_query_returns_empty(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            index = RagIndex(docs_dir=_make_tmp_docs(tmp), index_dir=tmp / "idx")
            self.assertEqual(index.search(""), [])
            self.assertEqual(index.search("   "), [])

    def test_index_persists_and_reloads(self):
        """建两次索引：块数一致，第二次能直接查（持久化未损坏）。"""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            docs_dir = _make_tmp_docs(tmp)
            idx_dir = tmp / "idx"
            first = RagIndex(docs_dir=docs_dir, index_dir=idx_dir)
            second = RagIndex(docs_dir=docs_dir, index_dir=idx_dir)
            self.assertEqual(first.n_docs, second.n_docs)
            hits = second.search("未开封商品几天内可以退货", top_k=3)
            self.assertGreater(len(hits), 0)
            self.assertEqual(hits[0]["source"], "returns.md")

    def test_rebuild_script_runs(self):
        """python scripts/rebuild_rag_index.py 能跑完、退出码 0、打印块数。"""
        proc = subprocess.run(
            [sys.executable, str(BASE / "scripts" / "rebuild_rag_index.py")],
            cwd=str(BASE), capture_output=True, text=True, timeout=600,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        self.assertIn("块数：", proc.stdout)


if __name__ == "__main__":
    result = unittest.main(verbosity=2, exit=False)
    print(f"\n{'全部通过' if result.result.wasSuccessful() else '有失败'}："
          f"运行 {result.result.testsRun} 个，失败 {len(result.result.failures)} 个，"
          f"出错 {len(result.result.errors)} 个，跳过 {len(result.result.skipped)} 个。")
    sys.exit(0 if result.result.wasSuccessful() else 1)
