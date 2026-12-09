"""结构化 JSON 日志（生产加固用，轻量）。

每行一个 JSON，字段固定，方便 grep / jq / 直接看：
  timestamp（UTC ISO）、question（截断到 100 字符）、tools（用过的工具名）、
  steps、latency_ms、provider、model、tokens（prompt/completion/total，
  上游没返回就是 null）、success、error。

写到 logs/app.log（logs/ 已加入 .gitignore，不提交、不含任何 Key）。
写日志失败（比如云端目录不可写）时静默吞掉，绝不能让日志拖垮主流程。

注意：本模块叫 logging_utils.py 而不是 logging.py，避免遮住标准库 logging。
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from config import LOG_DIRNAME, LOG_FILENAME, QUESTION_LOG_TRUNCATE

BASE = Path(__file__).resolve().parent
LOG_PATH = BASE / LOG_DIRNAME / LOG_FILENAME

LOG_FIELDS = (
    "timestamp", "question", "tools", "steps", "latency_ms",
    "provider", "model", "tokens", "success", "error",
)


def build_record(question: str, tools, steps: int, latency_ms: float,
                 provider: str, model: str, tokens, success: bool,
                 error: str | None = None) -> dict:
    """拼一条日志记录（纯函数，可单测）。question 只保留前 100 字符。"""
    if tokens is None:
        tokens = {}
    elif not isinstance(tokens, dict):
        tokens = {}
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "question": (question or "")[:QUESTION_LOG_TRUNCATE],
        "tools": list(tools or []),
        "steps": int(steps),
        "latency_ms": round(float(latency_ms), 1),
        "provider": provider or "",
        "model": model or "",
        "tokens": {
            "prompt": tokens.get("prompt_tokens"),
            "completion": tokens.get("completion_tokens"),
            "total": tokens.get("total_tokens"),
        },
        "success": bool(success),
        "error": error or "",
    }


def log_run(record: dict, log_path: Path | None = None) -> bool:
    """把一条记录追加写进 logs/app.log（一行一个 JSON）。成功返回 True。

    写失败返回 False，不抛异常。
    """
    path = Path(log_path) if log_path is not None else LOG_PATH
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return True
    except OSError:
        return False


def read_records(log_path: Path | None = None, limit: int = 200) -> list[dict]:
    """读最近 limit 条日志记录（解析失败的行跳过）。"""
    path = Path(log_path) if log_path is not None else LOG_PATH
    if not path.exists():
        return []
    records = []
    try:
        with path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        return []
    return records[-limit:]


def session_summary(records: list[dict]) -> dict:
    """给 Streamlit 侧边栏用的会话小结（纯函数，可单测）。"""
    total = len(records)
    ok = sum(1 for r in records if r.get("success"))
    token_total = sum(
        (r.get("tokens") or {}).get("total") or 0 for r in records
        if isinstance((r.get("tokens") or {}).get("total"), int)
    )
    latencies = [r["latency_ms"] for r in records
                 if isinstance(r.get("latency_ms"), (int, float))]
    return {
        "runs": total,
        "success": ok,
        "failed": total - ok,
        "total_tokens": token_total,
        "avg_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else 0,
    }


def log_path_str() -> str:
    return str(LOG_PATH)
