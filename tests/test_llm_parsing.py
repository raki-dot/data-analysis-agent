"""Mock 测试：验证真 LLM 版的解析 / 校验 / 纠错重试 / 安全收尾。

离线跑，不用真实 Key，不联网。_post() 会被替换成返回录制好的
LLM 原始文本的假函数，验证 LLMPlanner.next_step() 的行为。

运行：
  python tests/test_llm_parsing.py
  或 python -m unittest tests.test_llm_parsing -v
全部通过时 exit 0，任一失败时 exit 非 0。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from llm import LLMPlanner, parse_and_validate  # noqa: E402
from tools import validate_tool_args  # noqa: E402


def _planner_with_mock(responses):
    """建一个 LLMPlanner，把 _post 换成按顺序返回录制文本的假函数。"""
    planner = LLMPlanner(api_key="test-fake-key", base_url="https://example.invalid/v1",
                         model="test-model", provider="test")
    it = iter(responses)
    calls = {"n": 0}

    def fake_post(messages):
        calls["n"] += 1
        try:
            return next(it)
        except StopIteration:
            return responses[-1]

    planner._post = fake_post
    planner._calls = calls
    return planner


class TestParseAndValidate(unittest.TestCase):
    def test_valid_action(self):
        step, err = parse_and_validate(
            '{"thought": "先汇总", "action": "pandas_analyze", "action_input": {"mode": "by_category"}}'
        )
        self.assertIsNone(err)
        self.assertEqual(step["action"], "pandas_analyze")
        self.assertEqual(step["action_input"]["mode"], "by_category")

    def test_valid_final_answer(self):
        step, err = parse_and_validate(
            '{"thought": "已有足够信息", "final_answer": "日用品最高"}'
        )
        self.assertIsNone(err)
        self.assertEqual(step["final_answer"], "日用品最高")

    def test_markdown_fence_is_stripped(self):
        step, err = parse_and_validate(
            '```json\n{"thought": "查规则", "action": "rag_search", "action_input": {"query": "退货"}}\n```'
        )
        self.assertIsNone(err)
        self.assertEqual(step["action"], "rag_search")

    def test_invalid_json(self):
        step, err = parse_and_validate('{"thought": "x", "action": ')
        self.assertIsNone(step)
        self.assertIn("JSON", err)

    def test_unknown_tool(self):
        step, err = parse_and_validate(
            '{"thought": "x", "action": "delete_everything", "action_input": {}}'
        )
        self.assertIsNone(step)
        self.assertIn("未知工具", err)

    def test_missing_required_field(self):
        step, err = parse_and_validate(
            '{"thought": "x", "action": "pandas_analyze", "action_input": {}}'
        )
        self.assertIsNone(step)
        self.assertIn("缺少必填参数", err)

    def test_wrong_enum(self):
        step, err = parse_and_validate(
            '{"thought": "x", "action": "pandas_analyze", "action_input": {"mode": "nope"}}'
        )
        self.assertIsNone(step)
        self.assertIn("必须是", err)


class TestValidateToolArgs(unittest.TestCase):
    def test_ok(self):
        self.assertIsNone(validate_tool_args("sql_query", {"sql": "SELECT 1"}))
        self.assertIsNone(validate_tool_args("chart", {"labels": ["a"], "values": [1]}))

    def test_wrong_type(self):
        self.assertIsNotNone(validate_tool_args("pandas_analyze", {"mode": 123}))
        self.assertIsNotNone(validate_tool_args("sql_query", {"sql": 123}))

    def test_chart_length_mismatch(self):
        err = validate_tool_args("chart", {"labels": ["a", "b"], "values": [1]})
        self.assertIn("长度不一致", err)

    def test_chart_empty(self):
        self.assertIsNotNone(validate_tool_args("chart", {"labels": [], "values": []}))


class TestRetryAndFallback(unittest.TestCase):
    def test_invalid_then_valid_retries_once(self):
        planner = _planner_with_mock([
            '{"thought": "x", "action": ',  # 第 1 次：非法 JSON
            '{"thought": "先汇总", "action": "pandas_analyze", "action_input": {"mode": "by_category"}}',
        ])
        step = planner.next_step("哪个品类卖得最好？")
        self.assertEqual(step["action"], "pandas_analyze")
        self.assertEqual(planner._calls["n"], 2)

    def test_unknown_tool_then_valid(self):
        planner = _planner_with_mock([
            '{"thought": "x", "action": "nope_tool", "action_input": {}}',
            '{"thought": "查规则", "action": "rag_search", "action_input": {"query": "退货"}}',
        ])
        step = planner.next_step("帮我查一下退货规则")
        self.assertEqual(step["action"], "rag_search")
        self.assertEqual(planner._calls["n"], 2)

    def test_all_invalid_falls_back_safely(self):
        # 1 次 + 2 次纠错重试 = 3 次都无效，不崩溃，给安全收尾
        planner = _planner_with_mock(['{"thought": "x", "action": '] * 3)
        step = planner.next_step("哪个品类卖得最好？")
        self.assertIn("final_answer", step)
        self.assertIn("没有拿到足够的信息", step["final_answer"])
        self.assertEqual(planner._calls["n"], 3)

    def test_http_error_falls_back_safely(self):
        planner = LLMPlanner(api_key="test-fake-key", base_url="https://example.invalid/v1",
                             model="test-model", provider="test")

        def boom(messages):
            raise RuntimeError("LLM 接口 HTTP 530：test")

        planner._post = boom
        step = planner.next_step("哪个品类卖得最好？")
        self.assertIn("final_answer", step)
        self.assertIn("没有拿到足够的信息", step["final_answer"])

    def test_safe_final_uses_history_when_available(self):
        planner = _planner_with_mock(['{"bad": 1}'] * 3)
        planner.observe("category 销售额\n日用品 7840.0")
        step = planner.next_step("哪个品类卖得最好？")
        self.assertIn("日用品 7840.0", step["final_answer"])


if __name__ == "__main__":
    result = unittest.main(verbosity=2, exit=False)
    print(f"\n{'全部通过' if result.result.wasSuccessful() else '有失败'}："
          f"运行 {result.result.testsRun} 个，失败 {len(result.result.failures)} 个，"
          f"出错 {len(result.result.errors)} 个。")
    sys.exit(0 if result.result.wasSuccessful() else 1)
