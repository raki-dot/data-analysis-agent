"""重建 RAG 向量索引。

改了 docs/ 里的文档、或换了 Embedding 模型后跑一遍：
    python scripts/rebuild_rag_index.py

做三件事：重新切块 docs/*.md（跳过 README.md）、用
sentence-transformers all-MiniLM-L6-v2 重新编码、重建 rag_index/ 下的
FAISS 索引并落盘；最后打印块数、生效的检索路、索引大小。
Embedding 不可用（没装 torch / 断网）时不崩：打印兜底说明，
索引保持 TF-IDF + BM25，method 字段会写明。
"""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import rag  # noqa: E402


def main() -> int:
    print(f"文档目录：{rag.DOCS_DIR}")
    print(f"索引目录：{rag.INDEX_DIR}")
    index = rag.RagIndex(rebuild=True)
    print(f"块数：{index.n_docs}")
    print(f"检索配置：{index.describe()}")
    if index.backend != "embedding" and index.backend_note:
        print(f"注意：{index.backend_note}")
    if rag.INDEX_DIR.exists():
        total = sum(p.stat().st_size for p in rag.INDEX_DIR.iterdir() if p.is_file())
        files = sorted(p.name for p in rag.INDEX_DIR.iterdir() if p.is_file())
        print(f"索引文件：{', '.join(files)}")
        print(f"索引总大小：{total / 1024:.1f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
