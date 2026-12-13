"""LocalLLMProvider 增强测试：唯一调用点的硬约束。

对应优化方向 B 的审查结论，行为要求：
1. payload 必须发送 max_tokens（现状完全不发，是截断污染文件的根源）。
2. finish_reason == "length" 视为失败：抛 TruncatedError 并丢弃产物，绝不返回残缺文本。
   TruncatedError 必须是 RuntimeError 子类——server.py 主循环用 except RuntimeError 兜底，
   接入新异常不需要改编排代码。
3. 预算闸在 HTTP 请求发出**之前**拦截（fail-closed），与 utils.token_budget 共用单一预算口径。
4. probe() 探 /v1/models，缺 adapter 必须显式报告（服务端对未知 model 静默 fallback 到
   mas-architect，mas_service.py:197）。
5. temperature/top_p 参数化透传——plan_v1 P2 要用 0.7~0.9 + top_p 0.95 批量采样测 pass@8，
   硬编码温度会废掉多样性实验。
6. STATE_MODEL_MAP 保持为唯一路由表（不引入第二张 INTENT_MAP），加回归防护。
7. 成功调用记录 last_metrics（usage/耗时/角色/finish_reason），供 BENCHMARK.md 采集。
"""

import json
import urllib.request

import pytest

from mcp_server.llm_provider import KNOWN_ROLES, LocalLLMProvider, TruncatedError
from utils.token_budget import BudgetExceededError, ContextBudget


def _chat_payload(content="def f(): pass", finish="stop", pt=100, ct=50):
    return {
        "choices": [{"message": {"content": content}, "finish_reason": finish}],
        "usage": {"prompt_tokens": pt, "completion_tokens": ct},
    }


class _FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class UrlopenRecorder:
    """替换 urllib.request.urlopen，记录每次请求的 URL 与 JSON body。"""

    def __init__(self, response_payload):
        self.calls = []
        self._response_payload = response_payload

    def __call__(self, req, timeout=None):
        body = json.loads(req.data.decode("utf-8")) if req.data else None
        self.calls.append((req.full_url, body))
        payload = self._response_payload
        if callable(payload):
            payload = payload(self.calls[-1])
        return _FakeResponse(json.dumps(payload).encode("utf-8"))


def _models_payload(ids):
    return {"data": [{"id": i, "object": "model"} for i in ids]}


# ============================================================ payload 契约

def test_generate_sends_max_tokens_and_routes_by_state(monkeypatch):
    provider = LocalLLMProvider(base_url="http://127.0.0.1:8000/v1")
    rec = UrlopenRecorder(_chat_payload())
    monkeypatch.setattr(urllib.request, "urlopen", rec)

    out = provider.generate_response(
        system_prompt="s", user_prompt="u", current_state="code_construction"
    )

    assert out == "def f(): pass"
    url, payload = rec.calls[0]
    assert url == "http://127.0.0.1:8000/v1/chat/completions"
    assert payload["max_tokens"] == ContextBudget().reserve_output_tokens  # 默认 = 预算的输出预留
    assert payload["model"] == "mas-developer"


def test_generate_passes_temperature_and_top_p(monkeypatch):
    """P2 批量采样的前提：温度与 top_p 必须能透传，不许硬编码。"""
    provider = LocalLLMProvider()
    rec = UrlopenRecorder(_chat_payload())
    monkeypatch.setattr(urllib.request, "urlopen", rec)

    provider.generate_response(
        system_prompt="s", user_prompt="u", temperature=0.8, top_p=0.95,
        current_state="self_healing",
    )

    _, payload = rec.calls[0]
    assert payload["temperature"] == 0.8
    assert payload["top_p"] == 0.95
    assert payload["model"] == "mas-fixer"


def test_top_p_omitted_when_not_given(monkeypatch):
    provider = LocalLLMProvider()
    rec = UrlopenRecorder(_chat_payload())
    monkeypatch.setattr(urllib.request, "urlopen", rec)

    provider.generate_response(system_prompt="s", user_prompt="u")

    _, payload = rec.calls[0]
    assert "top_p" not in payload


@pytest.mark.parametrize(
    "state,expected_model",
    [
        ("requirement_analysis", "mas-architect"),
        ("code_construction", "mas-developer"),
        ("web_testing", "mas-tester"),
        ("self_healing", "mas-fixer"),
        ("delivery_completed", "mas-auditor"),
        ("unknown_state_xyz", "mas-developer"),  # 未映射状态回落 default_model
    ],
)
def test_state_model_map_is_the_single_routing_table(monkeypatch, state, expected_model):
    """STATE_MODEL_MAP 是唯一路由表，与 mas_service.py ADAPTER_MAP 五个角色名对齐。"""
    provider = LocalLLMProvider()
    rec = UrlopenRecorder(_chat_payload())
    monkeypatch.setattr(urllib.request, "urlopen", rec)

    provider.generate_response(system_prompt="s", user_prompt="u", current_state=state)

    assert rec.calls[0][1]["model"] == expected_model


def test_known_roles_match_state_model_map_values():
    """回归防护：KNOWN_ROLES 与路由表值集必须一致，防止两边各改各的。"""
    assert set(LocalLLMProvider.STATE_MODEL_MAP.values()) == KNOWN_ROLES


# ============================================================ 截断即丢弃

def test_truncated_output_raises_and_is_discarded(monkeypatch):
    provider = LocalLLMProvider()
    rec = UrlopenRecorder(_chat_payload(content="def f():  # 残缺代码", finish="length"))
    monkeypatch.setattr(urllib.request, "urlopen", rec)

    with pytest.raises(TruncatedError):
        provider.generate_response(system_prompt="s", user_prompt="u")


def test_truncated_error_is_runtime_error_subclass():
    """server.py:636 用 except RuntimeError 兜底，新异常必须兼容既有失败语义。"""
    assert issubclass(TruncatedError, RuntimeError)


def test_budget_exceeded_error_is_runtime_error_subclass():
    """预算拒发同样必须被 server.py 的 except RuntimeError 捕获，不许炸穿主循环。"""
    assert issubclass(BudgetExceededError, RuntimeError)


def test_truncated_error_carries_metrics(monkeypatch):
    provider = LocalLLMProvider()
    rec = UrlopenRecorder(_chat_payload(finish="length", ct=512))
    monkeypatch.setattr(urllib.request, "urlopen", rec)

    with pytest.raises(TruncatedError) as exc_info:
        provider.generate_response(system_prompt="s", user_prompt="u")

    assert exc_info.value.metrics["completion_tokens"] == 512
    assert exc_info.value.metrics["truncated"] is True


def test_normal_stop_not_treated_as_truncated(monkeypatch):
    provider = LocalLLMProvider()
    rec = UrlopenRecorder(_chat_payload(finish="stop"))
    monkeypatch.setattr(urllib.request, "urlopen", rec)

    out = provider.generate_response(system_prompt="s", user_prompt="u")
    assert out == "def f(): pass"


# ============================================================ 预算闸（发送前拦截）

def test_oversized_prompt_blocked_before_http(monkeypatch):
    provider = LocalLLMProvider(
        budget=ContextBudget(max_context_tokens=200, reserve_output_tokens=150)
    )
    rec = UrlopenRecorder(_chat_payload())
    monkeypatch.setattr(urllib.request, "urlopen", rec)

    with pytest.raises(BudgetExceededError):
        provider.generate_response(system_prompt="s", user_prompt="x" * 2000)

    assert rec.calls == []  # 一个 HTTP 请求都不许发出去


def test_max_tokens_follows_budget_output_reserve(monkeypatch):
    """max_tokens 必须取自预算的 reserve_output_tokens——单一数字，不许两处各写各的。"""
    provider = LocalLLMProvider(
        budget=ContextBudget(max_context_tokens=800, reserve_output_tokens=300)
    )
    rec = UrlopenRecorder(_chat_payload())
    monkeypatch.setattr(urllib.request, "urlopen", rec)

    provider.generate_response(system_prompt="s", user_prompt="u")

    assert rec.calls[0][1]["max_tokens"] == 300


# ============================================================ probe 健康探测

def test_probe_reports_all_adapters_present(monkeypatch):
    provider = LocalLLMProvider()
    rec = UrlopenRecorder(_models_payload(sorted(KNOWN_ROLES)))
    monkeypatch.setattr(urllib.request, "urlopen", rec)

    result = provider.probe()

    assert rec.calls[0][0] == "http://127.0.0.1:8000/v1/models"
    assert sorted(result["models"]) == sorted(KNOWN_ROLES)
    assert result["missing_adapters"] == []


def test_probe_flags_missing_adapters(monkeypatch):
    """服务端缺 adapter 时必须显式报告，否则会静默 fallback 到 mas-architect。"""
    provider = LocalLLMProvider()
    rec = UrlopenRecorder(_models_payload(["mas-architect"]))
    monkeypatch.setattr(urllib.request, "urlopen", rec)

    result = provider.probe()

    assert result["models"] == ["mas-architect"]
    assert set(result["missing_adapters"]) == KNOWN_ROLES - {"mas-architect"}


def test_probe_raises_runtime_error_when_service_down(monkeypatch):
    """服务未启动要快速失败（RuntimeError），不许 hang 到读超时。"""

    def _refuse(req, timeout=None):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", _refuse)
    provider = LocalLLMProvider()

    with pytest.raises(RuntimeError):
        provider.probe()


# ============================================================ 埋点

def test_last_metrics_recorded_on_success(monkeypatch):
    provider = LocalLLMProvider()
    rec = UrlopenRecorder(_chat_payload(pt=120, ct=34))
    monkeypatch.setattr(urllib.request, "urlopen", rec)

    provider.generate_response(system_prompt="s", user_prompt="u", current_state="web_testing")

    m = provider.last_metrics
    assert m["role"] == "mas-tester"
    assert m["prompt_tokens"] == 120
    assert m["completion_tokens"] == 34
    assert m["finish_reason"] == "stop"
    assert m["truncated"] is False
    assert m["elapsed_s"] >= 0.0
    assert 0 <= m["speed_tok_s"] < 1e12  # 假 urlopen 瞬时返回，只验字段存在与量纲


def test_metrics_recorded_even_when_truncated(monkeypatch):
    """截断样本必须留痕：这是 P0 基线里 hit_or_miss 统计的原料。"""
    provider = LocalLLMProvider()
    rec = UrlopenRecorder(_chat_payload(finish="length"))
    monkeypatch.setattr(urllib.request, "urlopen", rec)

    with pytest.raises(TruncatedError):
        provider.generate_response(system_prompt="s", user_prompt="u")

    assert provider.last_metrics["truncated"] is True


def test_usage_absent_degrades_to_zero_counts(monkeypatch):
    """兼容不回 usage 的 OpenAI 兼容服务：不崩，计数记 0。"""
    provider = LocalLLMProvider()
    payload = {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}
    rec = UrlopenRecorder(payload)
    monkeypatch.setattr(urllib.request, "urlopen", rec)

    out = provider.generate_response(system_prompt="s", user_prompt="u")

    assert out == "ok"
    assert provider.last_metrics["completion_tokens"] == 0
