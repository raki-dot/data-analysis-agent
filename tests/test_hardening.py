"""Mock 测试：生产加固（Item 4）——鉴权门禁、速率限制、会话配额、
结构化日志格式、用量展示、上游 503 回退。

离线跑，不用真实 Key，不联网。LLM 的 503 用假 _post / 假 opener 模拟。

运行：
  python tests/test_hardening.py
  或 python -m unittest tests.test_hardening -v
全部通过时 exit 0，任一失败时 exit 非 0。
"""
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agent  # noqa: E402
import config  # noqa: E402
import logging_utils  # noqa: E402
from hardening import (  # noqa: E402
    RateLimiter,
    SessionQuota,
    check_password,
    estimate_cost_text,
    format_usage,
    is_upstream_busy,
    resolve_app_password,
)
from llm import LLMPlanner, UpstreamBusyError  # noqa: E402


class TestAuthGate(unittest.TestCase):
    def test_no_password_anywhere_returns_none(self):
        self.assertIsNone(resolve_app_password({}, None))
        self.assertIsNone(resolve_app_password({}, {}))

    def test_env_password_used_when_no_secrets(self):
        self.assertEqual(
            resolve_app_password({"APP_PASSWORD": "s3cret"}, None), "s3cret")

    def test_secrets_win_over_env(self):
        self.assertEqual(
            resolve_app_password({"APP_PASSWORD": "from-env"},
                                 {"APP_PASSWORD": "from-secrets"}),
            "from-secrets")

    def test_blank_password_is_no_password(self):
        self.assertIsNone(resolve_app_password({"APP_PASSWORD": "   "}, None))

    def test_check_password_correct_and_wrong(self):
        self.assertTrue(check_password("s3cret", "s3cret"))
        self.assertFalse(check_password("wrong", "s3cret"))
        self.assertFalse(check_password("", "s3cret"))
        self.assertFalse(check_password("s3cret", ""))


class TestRateLimiter(unittest.TestCase):
    def test_first_call_allowed(self):
        limiter = RateLimiter(interval_seconds=5.0)
        self.assertTrue(limiter.allow(now=1000.0))

    def test_second_call_within_interval_denied(self):
        limiter = RateLimiter(interval_seconds=5.0)
        self.assertTrue(limiter.allow(now=1000.0))
        self.assertFalse(limiter.allow(now=1003.0))
        self.assertAlmostEqual(limiter.wait_seconds(now=1003.0), 2.0)

    def test_call_after_interval_allowed(self):
        limiter = RateLimiter(interval_seconds=5.0)
        self.assertTrue(limiter.allow(now=1000.0))
        self.assertTrue(limiter.allow(now=1005.0))
        self.assertFalse(limiter.allow(now=1009.9))


class TestSessionQuota(unittest.TestCase):
    def test_allows_up_to_limit_then_denies(self):
        quota = SessionQuota(limit=3)
        self.assertTrue(quota.allow())
        self.assertTrue(quota.allow())
        self.assertTrue(quota.allow())
        self.assertFalse(quota.allow())
        self.assertEqual(quota.remaining, 0)

    def test_default_limit_is_20(self):
        self.assertEqual(config.get_max_questions_per_session(), 20)
        quota = SessionQuota()
        self.assertEqual(quota.limit, 20)

    def test_env_override_limit(self):
        old = os.environ.get("MAX_QUESTIONS_PER_SESSION")
        os.environ["MAX_QUESTIONS_PER_SESSION"] = "5"
        try:
            self.assertEqual(config.get_max_questions_per_session(), 5)
        finally:
            if old is None:
                del os.environ["MAX_QUESTIONS_PER_SESSION"]
            else:
                os.environ["MAX_QUESTIONS_PER_SESSION"] = old


class TestLoggingFormat(unittest.TestCase):
    def test_record_has_all_fields(self):
        rec = logging_utils.build_record(
            "哪个品类卖得最好？", ["pandas_analyze", "chart"], 2, 123.4,
            "odyfree", "gemini-4-hydrogen-原生1M支持工具",
            {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
            True)
        for field in logging_utils.LOG_FIELDS:
            self.assertIn(field, rec)
        self.assertEqual(rec["tools"], ["pandas_analyze", "chart"])
        self.assertEqual(rec["steps"], 2)
        self.assertEqual(rec["tokens"]["total"], 150)
        self.assertTrue(rec["success"])
        self.assertEqual(rec["error"], "")

    def test_question_truncated_to_100_chars(self):
        rec = logging_utils.build_record("x" * 250, [], 1, 1.0, "demo",
                                         "rule-planner", {}, True)
        self.assertEqual(len(rec["question"]), 100)

    def test_missing_usage_becomes_null_tokens(self):
        rec = logging_utils.build_record("q", [], 1, 1.0, "demo",
                                         "rule-planner", None, True)
        self.assertEqual(rec["tokens"],
                         {"prompt": None, "completion": None, "total": None})

    def test_log_run_writes_valid_json_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "app.log"
            rec = logging_utils.build_record("q", ["rag_search"], 1, 10.0,
                                             "demo", "rule-planner", {}, True)
            self.assertTrue(logging_utils.log_run(rec, log_path=path))
            lines = path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 1)
            parsed = json.loads(lines[0])
            self.assertEqual(parsed["tools"], ["rag_search"])

    def test_session_summary(self):
        records = [
            logging_utils.build_record("q1", [], 1, 100.0, "demo", "r", {}, True),
            logging_utils.build_record(
                "q2", [], 2, 200.0, "odyfree", "m",
                {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                False, "上游服务繁忙（HTTP 503）"),
        ]
        summary = logging_utils.session_summary(records)
        self.assertEqual(summary["runs"], 2)
        self.assertEqual(summary["success"], 1)
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(summary["total_tokens"], 15)
        self.assertEqual(summary["avg_latency_ms"], 150.0)


class TestUsageDisplay(unittest.TestCase):
    def test_format_usage_with_tokens(self):
        text = format_usage({"prompt_tokens": 100, "completion_tokens": 50,
                             "total_tokens": 150})
        self.assertIn("100", text)
        self.assertIn("150", text)

    def test_format_usage_when_not_returned(self):
        self.assertIn("usage not returned", format_usage({}))
        self.assertIn("usage not returned", format_usage(None))

    def test_cost_without_price_is_honest(self):
        text = estimate_cost_text({"total_tokens": 150}, None)
        self.assertIn("未配置单价", text)

    def test_cost_with_price(self):
        text = estimate_cost_text({"total_tokens": 2000}, 0.0005)
        self.assertIn("$0.0010", text)


class TestUpstreamBusyFallback(unittest.TestCase):
    def _http_503(self):
        return urllib.error.HTTPError(
            "https://example.invalid/v1/chat/completions",
            503, "Service Unavailable", {}, None)

    def test_post_turns_http_503_into_upstream_busy_error(self):
        planner = LLMPlanner(api_key="test-fake-key",
                             base_url="https://example.invalid/v1",
                             model="test-model", provider="test")

        class _BoomOpener:
            def __init__(self, exc):
                self._exc = exc

            def open(self, req, timeout=None):
                raise self._exc

        import llm as llm_module
        orig = llm_module.urllib.request.build_opener
        llm_module.urllib.request.build_opener = lambda *a, **k: _BoomOpener(self._http_503())
        try:
            with self.assertRaises(UpstreamBusyError) as ctx:
                planner._post([{"role": "user", "content": "hi"}])
            self.assertEqual(ctx.exception.status_code, 503)
        finally:
            llm_module.urllib.request.build_opener = orig

    def test_post_turns_http_429_into_upstream_busy_error(self):
        planner = LLMPlanner(api_key="test-fake-key",
                             base_url="https://example.invalid/v1",
                             model="test-model", provider="test")

        class _BoomOpener:
            def __init__(self, exc):
                self._exc = exc

            def open(self, req, timeout=None):
                raise self._exc

        err = urllib.error.HTTPError("https://example.invalid/v1/chat/completions",
                                     429, "Too Many Requests", {}, None)
        import llm as llm_module
        orig = llm_module.urllib.request.build_opener
        llm_module.urllib.request.build_opener = lambda *a, **k: _BoomOpener(err)
        try:
            with self.assertRaises(UpstreamBusyError) as ctx:
                planner._post([{"role": "user", "content": "hi"}])
            self.assertEqual(ctx.exception.status_code, 429)
        finally:
            llm_module.urllib.request.build_opener = orig
        self.assertTrue(is_upstream_busy(UpstreamBusyError(429, "x")))

    def test_next_step_reraises_busy_instead_of_swallowing(self):
        planner = LLMPlanner(api_key="test-fake-key",
                             base_url="https://example.invalid/v1",
                             model="test-model", provider="test")

        def boom(messages):
            raise UpstreamBusyError(503, "Service Unavailable")

        planner._post = boom
        with self.assertRaises(UpstreamBusyError):
            planner.next_step("哪个品类卖得最好？")

    def test_agent_propagates_busy_and_logs_failure(self):
        """agent.run_with_meta 遇到上游 503 时：抛 UpstreamBusyError，
        同时写一条 success=False 的日志（mock 掉写文件，只记参数）。"""
        logged = []

        class _BusyPlanner:
            provider = "odyfree"
            model = "test-model"
            last_usage = {}

            def next_step(self, question):
                raise UpstreamBusyError(503, "Service Unavailable")

        orig_build = agent.build_planner
        orig_log = agent.log_run
        agent.build_planner = lambda q, demo: _BusyPlanner()
        agent.log_run = lambda record: logged.append(record) or True
        try:
            with self.assertRaises(UpstreamBusyError) as ctx:
                agent.run_with_meta("哪个品类卖得最好？", demo=False,
                                    write_trace=False)
            self.assertEqual(ctx.exception.status_code, 503)
        finally:
            agent.build_planner = orig_build
            agent.log_run = orig_log
        self.assertEqual(len(logged), 1)
        self.assertFalse(logged[0]["success"])
        self.assertIn("503", logged[0]["error"])

    def test_agent_run_wrapper_also_propagates(self):
        class _BusyPlanner:
            provider = "odyfree"
            model = "test-model"
            last_usage = {}

            def next_step(self, question):
                raise UpstreamBusyError(502, "Bad Gateway")

        orig_build = agent.build_planner
        orig_log = agent.log_run
        agent.build_planner = lambda q, demo: _BusyPlanner()
        agent.log_run = lambda record: True
        try:
            with self.assertRaises(UpstreamBusyError) as ctx:
                agent.run("哪个品类卖得最好？", demo=False, write_trace=False)
            self.assertEqual(ctx.exception.status_code, 502)
        finally:
            agent.build_planner = orig_build
            agent.log_run = orig_log

    def test_is_upstream_busy_detection(self):
        self.assertTrue(is_upstream_busy(UpstreamBusyError(503, "x")))
        self.assertTrue(is_upstream_busy(RuntimeError("LLM 接口 HTTP 429：x")))
        self.assertFalse(is_upstream_busy(RuntimeError("LLM 接口 HTTP 401：x")))
        self.assertFalse(is_upstream_busy(ValueError("nope")))

    def test_non_busy_http_error_still_falls_back_safely(self):
        """530 等非繁忙错误：保持老行为——安全收尾，不抛异常。"""
        planner = LLMPlanner(api_key="test-fake-key",
                             base_url="https://example.invalid/v1",
                             model="test-model", provider="test")

        def boom(messages):
            raise RuntimeError("LLM 接口 HTTP 530：test")

        planner._post = boom
        step = planner.next_step("哪个品类卖得最好？")
        self.assertIn("final_answer", step)


class TestConfigLimits(unittest.TestCase):
    def test_limits_are_sane(self):
        self.assertEqual(config.MAX_STEPS, 8)
        self.assertEqual(config.MAX_TOKENS, 1024)
        self.assertEqual(config.RATE_LIMIT_SECONDS, 5.0)
        self.assertIn(503, config.UPSTREAM_BUSY_CODES)
        self.assertIn(429, config.UPSTREAM_BUSY_CODES)
        self.assertIn(502, config.UPSTREAM_BUSY_CODES)


class TestDemoRunMeta(unittest.TestCase):
    def test_demo_run_returns_meta_without_shared_trace_file(self):
        """演示模式跑一次：meta 字段齐全；write_trace=False 时不碰共享文件。"""
        trace_path = agent.TRACE_PATH
        before = trace_path.stat().st_mtime if trace_path.exists() else None
        logged = []
        orig_log = agent.log_run
        agent.log_run = lambda record: logged.append(record) or True
        try:
            answer, meta = agent.run_with_meta("哪个品类卖得最好？",
                                               demo=True, write_trace=False)
        finally:
            agent.log_run = orig_log
        self.assertIn("按品类汇总", answer)
        self.assertIn("Other", answer)  # 当前数据里销售额最高的品类
        self.assertEqual(meta["provider"], "demo")
        self.assertEqual(meta["tools_used"][0], "pandas_analyze")
        self.assertTrue(meta["success"])
        self.assertTrue(meta["trace"])
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0]["question"], "哪个品类卖得最好？")
        after = trace_path.stat().st_mtime if trace_path.exists() else None
        self.assertEqual(before, after)


if __name__ == "__main__":
    result = unittest.main(verbosity=2, exit=False)
    print(f"\n{'全部通过' if result.result.wasSuccessful() else '有失败'}："
          f"运行 {result.result.testsRun} 个，失败 {len(result.result.failures)} 个，"
          f"出错 {len(result.result.errors)} 个。")
    sys.exit(0 if result.result.wasSuccessful() else 1)
