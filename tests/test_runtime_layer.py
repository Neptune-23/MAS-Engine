"""runtime / evaluator 两层改造的回归测试。

守住三条不可退让的契约：
1. TaskContext 与旧字典往返无损（改造不能改变既有行为）；
2. 事件流 append-only，seq 单调递增且可回放；
3. 四层门控在应该拦的时候真的拦得住。
"""

import json

from runtime.gates import execution_gate, input_gate, publish_gate, result_gate
from runtime.store import EventStore
from runtime.task import EventKind, TaskContext

# ---------------------------------------------------------------------------
# TaskContext：往返无损
# ---------------------------------------------------------------------------
FULL_LEGACY = {
    "description": "修复登录接口 500 错误",
    "current_role": "backend",
    "project_path": "/tmp/demo",
    "language": "python",
    "specific_file": "app/api/login.py",
    "is_create_mode": False,
    "completed_steps": ["analysis", "construction"],
    "build_retry_count": 2,
    "fix_apply_loop_count": 1,
    "test_files": ["tests/test_login.py"],
    "healing_attempts": [
        {
            "attempt": 1,
            "error_type": "TypeError",
            "error_detail": "NoneType is not subscriptable",
            "timestamp": 1700000000.0,
        }
    ],
    "unknown_future_key": {"nested": [1, 2, 3]},
}


def test_task_context_roundtrip_is_lossless():
    ctx = TaskContext.from_legacy("t-1", FULL_LEGACY, stage="self_healing")
    assert ctx.to_legacy() == FULL_LEGACY


def test_task_context_unknown_keys_go_to_extra():
    ctx = TaskContext.from_legacy("t-1", {"description": "x", "brand_new": 42})
    assert ctx.extra["brand_new"] == 42
    assert ctx.to_legacy()["brand_new"] == 42


def test_task_context_structured_views():
    ctx = TaskContext.from_legacy("t-1", FULL_LEGACY)
    assert ctx.goal == "修复登录接口 500 错误"
    assert ctx.counters["build_retry"] == 2
    assert len(ctx.attempts) == 1
    assert ctx.attempts[0].error_type == "TypeError"


def test_constraints_expire():
    ctx = TaskContext(task_id="t-1")
    ctx.add_constraints_from_text("- 禁止改动 public 目录\n- 所有改动必须跑测试", "agents_md")
    assert len(ctx.constraints) == 2
    ctx.constraints[0].expires_at = 1.0  # 已过期
    assert len(ctx.active_constraints()) == 1


def test_artifact_same_path_overwrites():
    ctx = TaskContext(task_id="t-1")
    ctx.record_artifact("a.py", "v1")
    ctx.record_artifact("a.py", "v2")
    assert len(ctx.artifacts) == 1
    assert ctx.artifacts[0].sha256 != ""


# ---------------------------------------------------------------------------
# EventStore：append-only + 可回放（文件后端，不依赖 DB）
# ---------------------------------------------------------------------------
def test_event_store_append_is_monotonic(tmp_path):
    store = EventStore(fallback_dir=tmp_path, use_db=False)
    assert store.append("t-1", EventKind.TASK_CREATED, {"goal": "demo"}) == 1
    assert store.append("t-1", EventKind.STAGE_CHANGE, {"to": "analysis"}) == 2
    assert store.append("t-1", EventKind.TOOL_CALL, {"tool": "edit_file"}) == 3
    assert store.count("t-1") == 3


def test_event_store_replay_rebuilds_state(tmp_path):
    store = EventStore(fallback_dir=tmp_path, use_db=False)
    store.append("t-2", EventKind.TASK_CREATED, {"goal": "g"})
    store.append("t-2", EventKind.PATCH_APPLIED, {"path": "a.py", "sha256": "abc"})
    store.append("t-2", EventKind.VERDICT, {"passed": True, "source": "test"})

    state = store.replay("t-2")
    assert len(state) == 3
    assert [e["kind"] for e in state] == ["task_created", "patch_applied", "verdict"]


def test_event_store_since_seq(tmp_path):
    store = EventStore(fallback_dir=tmp_path, use_db=False)
    for i in range(5):
        store.append("t-3", EventKind.TOOL_CALL, {"i": i})
    later = store.list_events("t-3", since_seq=3)
    assert [e["seq"] for e in later] == [4, 5]


def test_event_store_survives_new_instance(tmp_path):
    """重启后 seq 必须能续上，不能从 1 重来。"""
    first = EventStore(fallback_dir=tmp_path, use_db=False)
    first.append("t-4", EventKind.TASK_CREATED, {})
    second = EventStore(fallback_dir=tmp_path, use_db=False)
    assert second.append("t-4", EventKind.STAGE_CHANGE, {}) == 2


def test_event_store_writes_jsonl(tmp_path):
    store = EventStore(fallback_dir=tmp_path, use_db=False)
    store.append("t-5", EventKind.APPROVAL, {"by": "human"})
    path = tmp_path / "t-5.jsonl"
    assert path.exists()
    record = json.loads(path.read_text(encoding="utf-8").strip())
    assert record["kind"] == "approval"
    assert record["payload"] == {"by": "human"}


# ---------------------------------------------------------------------------
# 四层门控
# ---------------------------------------------------------------------------
def test_input_gate_rejects_empty_goal():
    result = input_gate(goal="   ", project_path="/tmp")
    assert not result.allowed
    assert result.gate == "input"


def test_input_gate_rejects_missing_path(tmp_path):
    result = input_gate(goal="修复 bug", project_path=str(tmp_path / "nope"))
    assert not result.allowed


def test_input_gate_allows_valid_goal(tmp_path):
    result = input_gate(goal="修复登录 500 错误", project_path=str(tmp_path))
    assert result.allowed


def test_execution_gate_blocks_rm_rf_root():
    result = execution_gate(tool_name="execute_shell_command", args={"command": "rm -rf /"})
    assert not result.allowed
    assert result.action == "human_interrupt"


def test_execution_gate_blocks_drop_database():
    result = execution_gate(
        tool_name="execute_shell_command", args={"command": "mysql -e 'drop database agent_db'"}
    )
    assert not result.allowed


def test_execution_gate_blocks_path_escape(tmp_path):
    result = execution_gate(
        tool_name="edit_file",
        args={"file_path": "/etc/passwd"},
        project_path=str(tmp_path),
    )
    assert not result.allowed


def test_execution_gate_allows_normal_build(tmp_path):
    result = execution_gate(
        tool_name="execute_shell_command",
        args={"command": "python -m pytest -q"},
        project_path=str(tmp_path),
    )
    assert result.allowed


def test_result_gate_prefers_test_report():
    assert result_gate(test_report={"status": "pass"}).allowed
    denied = result_gate(test_report={"status": "fail", "error_message": "1 failed"})
    assert not denied.allowed
    assert denied.action == "retry"


def test_result_gate_requires_evidence():
    assert not result_gate(require_test=True).allowed
    assert result_gate(require_test=False).allowed


def test_publish_gate_production_needs_human():
    result = publish_gate(
        mode="heal",
        syntax_ok=True,
        test_passed=True,
        has_write_permission=True,
        target_is_production=True,
    )
    assert not result.allowed
    assert result.action == "human_interrupt"


def test_publish_gate_create_only_needs_syntax():
    assert publish_gate(mode="create", syntax_ok=True, test_passed=False).allowed
    assert not publish_gate(mode="create", syntax_ok=False, test_passed=True).allowed


def test_publish_gate_heal_needs_tests_and_permission():
    assert publish_gate(
        mode="heal", syntax_ok=True, test_passed=True, has_write_permission=True
    ).allowed
    assert not publish_gate(mode="heal", syntax_ok=True, test_passed=False).allowed


# ---------------------------------------------------------------------------
# 独立评估器
# ---------------------------------------------------------------------------
class _StubAdapter:
    def validate_syntax(self, path, content):
        return True, ""

    def get_test_command(self, path):
        return "pytest -q"


class _Runner:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def __call__(self, command, cwd):
        self.calls.append((command, cwd))
        return json.dumps(self.payload)


def test_evaluator_parses_passing_run(tmp_path):
    from evaluator.verdict import IndependentEvaluator

    runner = _Runner({"success": True, "exit_code": 0, "stdout": "12 passed in 0.4s", "stderr": ""})
    ev = IndependentEvaluator(
        project_path=str(tmp_path), adapter=_StubAdapter(), command_runner=runner
    )
    verdict = ev.run_tests()
    assert verdict.passed
    assert verdict.evidence["counts"]["passed"] == 12


def test_evaluator_blocks_failing_run(tmp_path):
    from evaluator.verdict import IndependentEvaluator

    runner = _Runner(
        {"success": False, "exit_code": 1, "stdout": "2 failed, 8 passed", "stderr": ""}
    )
    ev = IndependentEvaluator(
        project_path=str(tmp_path), adapter=_StubAdapter(), command_runner=runner
    )
    verdict = ev.run_tests()
    assert not verdict.passed
    assert "2 failed" in verdict.reason


def test_evaluator_does_not_write_files(tmp_path):
    """评估器只读：跑完之后项目目录不应多出任何文件。"""
    from evaluator.verdict import IndependentEvaluator

    before = set(tmp_path.iterdir())
    runner = _Runner({"success": True, "exit_code": 0, "stdout": "1 passed", "stderr": ""})
    IndependentEvaluator(
        project_path=str(tmp_path), adapter=_StubAdapter(), command_runner=runner
    ).run_tests()
    assert set(tmp_path.iterdir()) == before


def test_parse_pytest_summary():
    from evaluator.verdict import parse_pytest_summary

    assert parse_pytest_summary("3 failed, 10 passed in 1.2s") == {
        "passed": 10,
        "failed": 3,
        "errors": 0,
    }


# ---------------------------------------------------------------------------
# 入口拆分后的兼容性
# ---------------------------------------------------------------------------
def test_server_keeps_public_symbols():
    from mcp_server import server

    for name in ("main", "BASE_DIR", "mcp", "state_machine", "read_shared_file"):
        assert hasattr(server, name), f"server 缺少对外符号 {name}"


def test_server_arg_parser_accepts_project():
    from mcp_server import server

    args = server.build_arg_parser().parse_args(["--project", "/tmp/demo", "--task", "修复"])
    assert args.project == "/tmp/demo"
    assert args.standalone is False  # 由 main() 内部提升


def test_server_registers_five_primitives():
    import asyncio

    from mcp_server import server

    tools = asyncio.run(server.mcp.list_tools())
    names = {getattr(t, "name", str(t)) for t in tools}
    expected = {
        "analyze_project_structure",
        "infer_build_steps",
        "execute_shell_command",
        "get_code_slice",
        "edit_file",
    }
    assert expected.issubset(names)


# ---------------------------------------------------------------------------
# 编排端到端：create 模式跑完整条状态链
# ---------------------------------------------------------------------------
class _FakeStateMachine:
    """用 json 深拷贝模拟 MySQL 的序列化语义。"""

    def __init__(self):
        self.tasks = {}

    def update_task_state(self, task_id, state, context):
        self.tasks[task_id] = {
            "current_state": state,
            "context": json.loads(json.dumps(context, default=str)),
        }

    def get_task_state(self, task_id):
        return self.tasks.get(task_id)


class _FakeLLM:
    def __init__(self):
        self.calls = []

    def generate_response(self, system_prompt, user_prompt, temperature=0.1, current_state=None):
        self.calls.append(current_state)
        if current_state == "requirement_analysis":
            return '{"files": ["main.py"], "description": "加法模块"}'
        if current_state == "code_construction":
            return "```python\ndef add(a, b):\n    return a + b\n```"
        return '{"tool": "none", "arguments": {}}'


def _create_args(target):
    from types import SimpleNamespace

    return SimpleNamespace(
        project=None,
        create=str(target),
        task="写一个加法函数",
        lang=None,
        standalone=True,
        http=False,
        ui=False,
    )


def test_session_create_flow_end_to_end(tmp_path):
    from runtime.standalone import run_standalone

    project = tmp_path / "proj"
    sm = _FakeStateMachine()
    store = EventStore(fallback_dir=tmp_path / "events", use_db=False)
    llm = _FakeLLM()

    code = run_standalone(
        _create_args(project), state_machine=sm, event_store=store, llm_provider=llm
    )

    assert code == 0
    assert (project / "main.py").exists()
    assert "def add" in (project / "main.py").read_text(encoding="utf-8")

    task_id = next(iter(sm.tasks))
    assert sm.tasks[task_id]["current_state"] == "delivery_completed"

    kinds = [e["kind"] for e in store.list_events(task_id)]
    assert kinds[0] == "task_created"
    assert "patch_applied" in kinds
    assert "verdict" in kinds
    assert kinds[-1] == "task_finished"
    assert len(llm.calls) >= 2


def test_session_input_gate_blocks_empty_task(tmp_path):
    from runtime.standalone import run_standalone

    sm = _FakeStateMachine()
    store = EventStore(fallback_dir=tmp_path / "events", use_db=False)
    args = _create_args(tmp_path / "p2")
    args.task = ""

    code = run_standalone(args, state_machine=sm, event_store=store, llm_provider=_FakeLLM())
    assert code == 1
    assert sm.tasks == {}


def test_web_testing_delegates_to_evaluator(tmp_path, monkeypatch):
    """测试判定必须来自评估器，编排层不能自己解释输出。"""
    import evaluator.verdict as verdict_mod
    import runtime.session as session_mod
    from runtime.task import TaskContext

    calls = []

    class _FakeEvaluator:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def run_tests(self, command):
            calls.append(command)
            return verdict_mod.Verdict(
                passed=True,
                reason="ok",
                source="test",
                evidence={"raw": {"success": True, "exit_code": 0}},
            )

    monkeypatch.setattr(verdict_mod, "IndependentEvaluator", _FakeEvaluator)

    class _StubAdapter:
        name = "python"
        default_entry_file = "main.py"

        def get_test_command(self, path):
            return "pytest -q"

        def validate_syntax(self, rel, content):
            return True, ""

    args = _create_args(tmp_path / "p3")
    sess = session_mod.TaskSession(args, state_machine=_FakeStateMachine(), event_store=None)
    sess.event_store = EventStore(fallback_dir=tmp_path / "events", use_db=False)
    sess.task_id = "t-eval"
    sess.adapter = _StubAdapter()
    sess.task_ctx = TaskContext(task_id="t-eval")
    sess.context = {"project_path": str(tmp_path), "current_role": "tester"}
    sess.current_state = "web_testing"
    sess.tool_map = {"execute_shell_command": lambda **kwargs: "{}"}

    assert sess._stage_web_testing() == session_mod.CONTINUE
    assert calls == ["pytest -q"]
    assert "t-eval" in sess.state_machine.tasks or sess.state_machine.tasks == {}
