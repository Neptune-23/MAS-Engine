"""任务会话：状态机的执行宿主。

原 ``server.py:main()`` 的 standalone 分支是一个 1007 行的单体函数，
状态迁移、工具选择、错误处理、报告生成全部挤在同一个作用域里。
本模块把它拆成「一个阶段一个方法」，共享状态收敛到实例属性，
循环体只负责调度。

逐行等价原则：阶段方法内部逻辑与改造前一致，
只把闭包变量换成 ``self.``，不顺手改行为。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

from adapters import detect_adapter, get_adapter
from config.settings import DB_CONFIG
from kernel.chunk import ActionChunk, ActionPrimitive, ActionType, ChunkStatus
from kernel.evolution import EvolvedSkillRegistry, SkillSynthesizer, TrajectoryMiner
from kernel.fill import FunctionFiller, FunctionSpec
from kernel.plan import (
    BOUNDARY_SYSTEM,
    PLAN_SYSTEM,
    build_boundary_prompt,
    build_plan_prompt,
    parse_plan,
)
from kernel.runner import ActionChunkRunner
from runtime import gates
from runtime.store import EventStore
from runtime.task import EventKind, TaskContext
from runtime.toolset import TOOL_PARAMS, build_tool_map, write_shared_file
from utils.telemetry import TelemetryCollector

_GATE_MODE = os.getenv("MAS_GATE_MODE", "observe").strip().lower()

# 阶段方法返回值：本阶段已处理完，进入下一轮；停止整个循环；落到通用工具决策
CONTINUE = "continue"
STOP = "stop"
FALLTHROUGH = None


def _w(msg: str) -> None:
    sys.stderr.write(msg)


def gate_is_enforcing() -> bool:
    return _GATE_MODE == "enforce"


# 规划上限：6.7B 的 architect 会过度拆分，文件越多越容易在生成阶段崩掉。
# 超出的按「源码 → 测试 → 文档」优先级截断，保证核心先落盘。
MAX_PLANNED_FILES = 5

# fixer 连续「零改动」几次判定为无解。6.7B 在签名级缺陷上会把输入原样吐回来，
# 每次重试都消耗一轮迭代预算，必须有个明确的止损点。
FIXER_NOOP_LIMIT = 2

# 报错喂料总预算。原先是 [:400]，长 traceback 时判据行会被截到窗口之外。
ERROR_FEED_LIMIT = 600

# pytest 断言自省行（"E    +  where 200.13 = tax(200, 0.13)"）对 6.7B 是噪声：
# 实测带上它们会把 price*(1+rate) 改成 price*rate。
_ERROR_INTROSPECTION_RE = re.compile(r"E\s+\+")


def condense_error_message(text: str, limit: int = ERROR_FEED_LIMIT) -> str:
    """报错喂料：只留判据行 + 失败用例源码，不搬整段 traceback。

    实测（scripts/probes/probe_feed_variants.py，同用例多次采样，6.7B 4-bit）：

    1. `error_message[:400]` 靠运气：判据行恰好落进窗口才修得对；
    2. 「开头 + 结尾」更差：pytest 输出的结尾是 pytest-asyncio 的
       DeprecationWarning，不是结论——把 warnings 喂给模型会直接改错方向；
    3. 只留 `E ` 判据行会丢契约：知道「DID NOT RAISE KeyError」但看不到
       `with pytest.raises(...)`，模型只能瞎猜该抛什么。

    所以按行挑两类：判据行（E / > / FAILED）和失败用例源码行
    （def test_ / assert / with pytest.raises）。断言自省产生的
    `E    +  where ...` 属于噪声，剔除。挑不到判据行时回退到开头截断。
    """
    raw = (text or "").strip()
    verdicts = []
    for line in raw.splitlines():
        s = line.strip()
        if _ERROR_INTROSPECTION_RE.match(s):
            continue
        if (
            s.startswith("E ")
            or s.startswith("> ")
            or s.startswith("FAILED ")
            or s.startswith("def test_")
            or s.startswith("assert ")
            or "with pytest.raises" in s
        ):
            verdicts.append(line.rstrip())
    if not verdicts:
        return raw[:limit]

    out, used = [], 0
    for line in verdicts:
        if used + len(line) + 1 > limit:
            break
        out.append(line)
        used += len(line) + 1
    return "\n".join(out)


def build_fixer_system_prompt(language: str) -> str:
    """fixer 的系统提示词，必须与训练目标一致。

    fixer adapter 的训练样本输出是 {"target_file": ..., "fixed_content": ...} 信封
    （scripts/generate_training_data.py:153）。早期版本要求「纯代码、不要 JSON」，
    模型仍有 6/8 概率自发吐信封——A/B 实测（scripts/probes/probe_fixer_prompt_ab.py）：
    对齐后合法 JSON 从 6/8 提到 8/8，PASS 仍是 7/8，没有能力损失。
    """
    return (
        f"你是一个代码修复专家 Fixer。请修复 {language} 代码缺陷。\n"
        "硬性输出要求：\n"
        "1. 只输出一个 JSON 对象，不要解释、不要 markdown 围栏、不要多文件；\n"
        '2. JSON 必须含 "target_file" 与 "fixed_content" 两个字段，'
        "fixed_content 是修复后的完整文件内容；\n"
        "3. 不要省略未改动的部分，不要用省略号代替代码。"
    )



def classify_fixer_output(fixed_code: str, source_content: str) -> tuple[bool, str]:
    """判断 fixer 输出是否等于「什么都没做」。返回 (is_noop, reason)。

    实测依据（scripts/probes/probe_fixer_hard.py）：把可变默认值 `tags=[]`
    这种签名级缺陷喂给 mas-fixer，它会原样返回输入——语法合法、JSON 合法、
    不报异常，但一个字符都没改。直接写盘会得到「看着修了一版、测试还是红」
    的假动作，把重试次数耗光。空输出同理，写下去等于清空目标文件。
    """
    fixed = (fixed_code or "").strip()
    source = (source_content or "").strip()
    if not fixed:
        return True, "空输出"
    if fixed == source:
        return True, "与源码完全一致"
    return False, ""


def record_precheck_rejection(
    event_store: EventStore,
    task_id: str,
    *,
    project_path: str,
    goal: str,
    mode: str,
    reason: str,
) -> None:
    """启动前就被挡下的任务同样要留痕。

    否则事件流里会出现「任务不存在」的空洞，
    事后无法解释这次请求为什么没有执行。
    """
    try:
        event_store.append(
            task_id,
            EventKind.TASK_CREATED,
            {
                "goal": goal or "",
                "mode": mode,
                "project_path": project_path,
                "precheck": "rejected",
            },
        )
        event_store.append(
            task_id,
            EventKind.HUMAN_INTERRUPT,
            {"reason": reason, "gate": "input", "action": "human_interrupt"},
        )
    except Exception as exc:  # noqa: BLE001
        _w(f"[EventStore] 预检事件写入失败（不影响主流程）: {exc}\n")


class TaskSession:
    """一次 standalone 任务的完整生命周期。"""

    def __init__(
        self,
        args: Any,
        *,
        state_machine: Any = None,
        event_store: EventStore | None = None,
        llm_provider: Any = None,
    ) -> None:
        self.args = args
        self.state_machine = state_machine
        self.event_store = event_store
        self._llm = llm_provider

        self.task_id = f"standalone_{int(time.time())}"
        self.task_description = ""
        self.target_dir = ""
        self.specific_file: str | None = None
        self.is_create_mode = False
        self.mode = "heal"

        self.adapter: Any = None
        self.chunk_runner: Any = None
        self.skill_registry: Any = None
        self.skill_miner: Any = None
        self.skill_synthesizer: Any = None
        self.llm_provider: Any = None

        self.task_ctx: TaskContext | None = None
        self.context: dict[str, Any] = {}
        self.completed_steps: list[str] = []
        self.current_state: str = ""
        self.current_role: str = "developer"
        self.custom_rules: str = ""

        self.iteration = 0
        self.max_iterations = 5
        self.last_tool: str | None = None
        self.repeat_count = 0

        self.tool_map: dict[str, Any] = {}
        self.tool_params: dict[str, list[str]] = {}
        self.telemetry_collector = TelemetryCollector()
        self.telemetry_steps: list[dict[str, Any]] = []

    # ==================================================================
    # 基础设施
    # ==================================================================
    def emit(self, kind: EventKind | str, payload: dict[str, Any] | None = None) -> None:
        self.event_store.append(self.task_id, kind, payload or {})

    def transition(self, state: str, ctx: dict[str, Any], reason: str = "") -> None:
        """状态迁移 + 事件留痕，是全流程唯一的状态写入口。"""
        self.state_machine.update_task_state(self.task_id, state, ctx)
        self.task_ctx.stage = state
        self.task_ctx.bump_version()
        self.emit(
            EventKind.STAGE_CHANGE,
            {"to": state, "reason": reason, "version": self.task_ctx.version},
        )

    def load_agents_instructions(self, project_path: str) -> str:
        """挂载项目目录下的 AGENTS.md（人写）与 HARNESS.md（事件沉淀）两类规范。"""
        rules = ""
        if project_path:
            agents_file = os.path.join(project_path, "AGENTS.md")
            if os.path.exists(agents_file):
                try:
                    with open(agents_file, encoding="utf-8") as f:
                        content = f.read().strip()
                        if content:
                            _w("📄 [Pi-Core] 已成功挂载项目专属 AGENTS.md 声明式规则\n")
                            added = self.task_ctx.add_constraints_from_text(
                                content, source="agents_md"
                            )
                            self.emit(
                                "constraints_loaded", {"count": added, "source": "AGENTS.md"}
                            )
                            rules = f"\n【项目定制规范 (AGENTS.md)】:\n{content}\n"
                except Exception:  # noqa: BLE001
                    pass

            try:
                from runtime.lineage import HarnessLedger

                ledger_rules = HarnessLedger(project_path).load_rules(mode=self.mode)
                if ledger_rules:
                    _w("📐 [Harness] 已加载 HARNESS.md 团队规范（历轮沉淀）\n")
                    self.emit(
                        "constraints_loaded",
                        {"count": ledger_rules.count("\n- "), "source": "HARNESS.md"},
                    )
                    rules += ledger_rules
                else:
                    # 读了但没有一条匹配当前任务类型。留痕，否则看起来和「没写」一模一样
                    self.emit(
                        "constraints_skipped",
                        {"source": "HARNESS.md", "mode": self.mode, "reason": "no_relevant_rule"},
                    )
            except Exception:  # noqa: BLE001
                pass

            # 短期记忆：上一轮做到哪、为什么停。规范回答「怎么做」，这里回答「上轮结果」
            try:
                from runtime.recall import recall_recent

                if self.event_store is not None:
                    recalled = recall_recent(
                        self.event_store, project_path, exclude_task_id=self.task_id
                    )
                    if recalled:
                        _w("🧠 [Recall] 已加载前轮次状态（同项目最近任务）\n")
                        self.emit("recall_loaded", {"chars": len(recalled)})
                        rules += recalled
            except Exception:  # noqa: BLE001
                pass
        return rules

    # ==================================================================
    # 启动：解析参数、过输入门控、建任务
    # ==================================================================
    def prepare(self) -> bool:
        if self.state_machine is None:
            from state_machine import TaskStateMachine

            self.state_machine = TaskStateMachine(DB_CONFIG)
        if self.event_store is None:
            self.event_store = EventStore(DB_CONFIG)

        _w("===== MAS-Engine 独立运行模式 =====\n")

        args = self.args
        if args.project:
            args.project = os.path.abspath(args.project)
            args.standalone = True
            if not args.task:
                args.task = f"分析 {args.project} 项目结构，推理构建步骤，然后执行构建"
            _w(f"🔧 确认任务描述 -> {args.task}\n")

        if not args.task:
            _w("❌ 错误: --standalone 模式需要指定 --task 参数\n")
            _w("示例: python server.py --standalone --task '创建一个用户登录页面'\n")
            return False

        self.task_description = args.task
        self.is_create_mode = bool(args.create)
        raw_path = (
            str(args.create if self.is_create_mode else (args.project or "."))
            .strip()
            .strip('"')
            .strip("'")
        )
        abs_path = os.path.abspath(raw_path)

        if os.path.isfile(abs_path):
            self.specific_file = os.path.basename(abs_path)
            self.target_dir = os.path.dirname(abs_path)
        else:
            self.target_dir = abs_path

        if self.is_create_mode:
            os.makedirs(self.target_dir, exist_ok=True)
        elif not os.path.exists(abs_path):
            reason = f"目标路径不存在: {abs_path}"
            record_precheck_rejection(
                self.event_store,
                self.task_id,
                project_path=abs_path,
                goal=args.task,
                mode="heal",
                reason=reason,
            )
            _w(f"⛔ [Gate:input] {reason}\n")
            return False

        from state_machine import AgentState

        if self.is_create_mode:
            self.task_description = args.task or "根据需求创建全新的项目"
            initial_state = AgentState.REQUIREMENT_ANALYSIS
            initial_role = "architect"
            _w(f"🏗️ [创建模式] 正在启动从 0 到 1 项目构建: {self.target_dir}\n")
        else:
            self.task_description = args.task or f"分析并修复 {self.target_dir} 项目"
            initial_state = AgentState.WEB_TESTING
            initial_role = "tester"
            _w(f"🔧 [诊断模式] 正在对现有项目进行测试与自愈: {self.target_dir}\n")

        self.adapter = (
            get_adapter(args.lang)
            if getattr(args, "lang", None)
            else detect_adapter(self.target_dir)
        )
        _w(f"🔌 [Adapter] 已成功装配专职语言适配器: [{self.adapter.name.upper()}]\n")
        self.chunk_runner = ActionChunkRunner(default_adapter=self.adapter)
        self.skill_registry = EvolvedSkillRegistry()
        self.skill_miner = TrajectoryMiner()
        self.skill_synthesizer = SkillSynthesizer()
        _w(f"📋 任务描述: {self.task_description}\n")
        _w(f"🆔 任务 ID: {self.task_id}\n")

        # ===== 输入门控 =====
        self.mode = "create" if self.is_create_mode else "heal"
        input_verdict = gates.input_gate(
            goal=self.task_description, project_path=self.target_dir, mode=self.mode
        )
        self.emit(
            EventKind.TASK_CREATED,
            {
                "goal": self.task_description,
                "mode": self.mode,
                "project_path": self.target_dir,
                "language": self.adapter.name,
                "input_gate": {
                    "allowed": input_verdict.allowed,
                    "reason": input_verdict.reason,
                    "mode": _GATE_MODE,
                },
            },
        )
        if not input_verdict.allowed:
            _w(f"⛔ [Gate:input] {input_verdict.reason}\n")
            if gate_is_enforcing():
                return False

        # ===== 初始化状态机 =====
        initial_context: dict[str, Any] = {
            "description": self.task_description,
            "current_role": initial_role,
            "completed_steps": [],
            "project_path": self.target_dir,
            "specific_file": self.specific_file,
            "is_create_mode": self.is_create_mode,
            "language": self.adapter.name,
        }
        self.state_machine.update_task_state(self.task_id, initial_state, initial_context)
        _w(f"📌 任务已创建: 初始状态={initial_state}, 角色={initial_role}\n")
        self._broadcast("STATE_CHANGE", {"state": initial_state, "role": initial_role})

        self.task_ctx = TaskContext.from_legacy(self.task_id, initial_context, stage=initial_state)
        self.context = initial_context
        self.current_state = initial_state
        self.current_role = initial_role

        self.tool_map = build_tool_map()
        self.tool_params = TOOL_PARAMS

        # ===== LLM =====
        if self._llm is not None:
            self.llm_provider = self._llm
        else:
            from llm_provider import get_llm_provider

            try:
                self.llm_provider = get_llm_provider()
            except ValueError as e:
                _w(f"❌ LLM 配置错误: {e}\n")
                return False
        return True

    @staticmethod
    def _broadcast(event: str, payload: dict[str, Any]) -> None:
        try:
            from web_server import sync_broadcast

            sync_broadcast(event, payload)
        except Exception:  # noqa: BLE001
            pass

    # ==================================================================
    # 主循环
    # ==================================================================
    def run(self) -> int:
        if not self.prepare():
            return 1

        while self.iteration < self.max_iterations:
            self.iteration += 1
            _w(f"\n🔄 第 {self.iteration} 轮决策\n")

            if not self._load_turn_state():
                break

            if self._check_fix_build_loop():
                break

            project_path = self.context.get("project_path")
            # 规范只在首轮加载一次：每轮重读会重复 emit、刷日志，且内容不会变
            if not self.custom_rules:
                self.custom_rules = self.load_agents_instructions(project_path)
            self.adapter = get_adapter(self.context.get("language", "python"))

            outcome = self._dispatch_stage()
            if outcome == STOP:
                break
            if outcome == CONTINUE:
                continue

            self._generic_tool_decision()

        self._finish()
        return 0

    def _load_turn_state(self) -> bool:
        task_data = self.state_machine.get_task_state(self.task_id)
        if task_data is None:
            _w("⚠️ 任务状态丢失，退出循环\n")
            return False

        self.current_state = task_data.get("current_state")
        self.context = task_data.get("context", {})
        self.current_role = self.context.get("current_role", "developer")
        self.completed_steps = self.context.get("completed_steps", [])
        self._broadcast("STATE_CHANGE", {"state": self.current_state, "role": self.current_role})
        return True

    def _check_fix_build_loop(self) -> bool:
        """修复-构建循环超过 3 次判定为无解，转人工。"""
        from state_machine import AgentState

        context = self.context
        last_fix_state = context.get("last_fix_state")
        if (
            last_fix_state == AgentState.FIX_APPLY
            and self.current_state == AgentState.CODE_CONSTRUCTION
        ):
            loop_count = context.get("fix_apply_loop_count", 0) + 1
            context["fix_apply_loop_count"] = loop_count
            _w(f"⚠️ 检测到修复-构建循环: {loop_count}/3\n")
            if loop_count >= 3:
                _w("❌ 修复-构建循环超过3次，判定为死循环，强制终止\n")
                reason = "修复-构建循环超过3次，可能是无解问题"
                self.emit(
                    EventKind.CIRCUIT_BREAK,
                    {"kind": "fix_build_loop", "count": loop_count, "stage": self.current_state},
                )
                self.transition(
                    AgentState.HUMAN_INTERRUPT,
                    {**context, "failure_reason": reason},
                    reason="fix_build_loop",
                )
                self.context = {**context, "failure_reason": reason}
                return True
        else:
            if self.current_state in [AgentState.FIX_APPLY, AgentState.CODE_CONSTRUCTION]:
                context["last_fix_state"] = self.current_state
            else:
                context["last_fix_state"] = None
                context["fix_apply_loop_count"] = 0
        return False

    def _dispatch_stage(self) -> str | None:
        from state_machine import AgentState

        state = self.current_state
        if state == AgentState.REQUIREMENT_ANALYSIS:
            return self._stage_requirement_analysis()
        if state == AgentState.CODE_CONSTRUCTION and self.context.get("is_create_mode"):
            return self._stage_code_construction()
        if state == AgentState.WEB_TESTING:
            return self._stage_web_testing()
        if state == AgentState.SELF_HEALING:
            return self._stage_self_healing()
        if state == AgentState.DELIVERY_COMPLETED:
            return self._stage_delivery_completed()
        return FALLTHROUGH

    # ==================================================================
    # 阶段 0：需求分析（Architect 规划文件树）
    # ==================================================================
    def _stage_requirement_analysis(self) -> str:
        from state_machine import AgentState

        self.current_role = "architect"
        self.context["current_role"] = self.current_role
        _w("🧠 [Architect] 正在规划项目架构与文件树...\n")

        arch_system = (
            "你是一个架构师 Architect。请根据需求分析并规划项目文件列表，只输出严格的 JSON 对象。"
        )
        arch_prompt = f"""需求: {self.context.get("description", "")}
目标目录: {self.context.get("project_path")}
语言环境: {self.adapter.name.upper()}
{self.custom_rules}
请规划需要创建的文件相对路径。严格格式如下：
{{"files": ["{self.adapter.default_entry_file}", "README.md"], "description": "项目概要"}}
规划约束：文件总数不超过 {MAX_PLANNED_FILES} 个；只规划需求直接需要的模块，
不要创建 file_tree / config / utils 这类与需求无关的占位模块；测试文件放 tests/ 下。"""

        try:
            arch_resp = self.llm_provider.generate_response(
                system_prompt=arch_system,
                user_prompt=arch_prompt,
                temperature=0.1,
                current_state=AgentState.REQUIREMENT_ANALYSIS,
            )
        except Exception as e:  # noqa: BLE001
            _w(f"❌ [Architect] 规划失败: {e}\n")
            reason = f"架构规划失败: {e}"
            self.context["last_error"] = reason
            self.emit(
                "llm_error",
                {"stage": "requirement_analysis", "error": str(e)[:300]},
            )
            self.transition(
                AgentState.HUMAN_INTERRUPT,
                {**self.context, "failure_reason": reason},
                reason="llm_failed",
            )
            self.context = {**self.context, "failure_reason": reason}
            return STOP

        planned_files: list[str] = []
        json_match = re.search(r"\{.*\}", arch_resp, re.DOTALL)
        if json_match:
            try:
                arch_data = json.loads(json_match.group(0), strict=False)
                planned_files = arch_data.get("files", [])
            except Exception:  # noqa: BLE001
                pass

        if not planned_files:
            planned_files = [self.adapter.default_entry_file]

        self.context["planned_files"] = planned_files
        _w(f"📋 Architect 规划完成，待生成文件清单: {planned_files}\n")
        _w("🔄 状态机推进: REQUIREMENT_ANALYSIS ──> CODE_CONSTRUCTION (激活 mas-developer)\n")
        self.transition(AgentState.CODE_CONSTRUCTION, self.context, reason="architect_done")
        return CONTINUE

    # ==================================================================
    # 阶段 1：代码构建（动作块批处理）
    # ==================================================================
    def _stage_code_construction(self) -> str:
        from state_machine import AgentState

        self.current_role = "developer"
        self.context["current_role"] = self.current_role
        planned_files = self._prioritize_planned_files(
            self.context.get("planned_files", [self.adapter.default_entry_file])
        )
        self.context["planned_files"] = planned_files
        _w(f"💻 [Developer] 逐文件构建 {len(planned_files)} 个文件（单个失败不影响其余）...\n")

        written: dict[str, str] = {}
        failed: list[tuple[str, str]] = []
        for rel_file in planned_files:
            is_test_file = self._is_test_file(rel_file)

            # 先试函数级规划：规划不出来或一个函数都没填过，安静回退整文件生成。
            # 只对源码文件做，README.md 走 plan 会被当成模块规划出一堆假函数。
            if not is_test_file and self._is_source_file(rel_file):
                filled = self._try_function_fill(rel_file)
                if filled and self._persist_file(rel_file, filled, written, failed):
                    continue

            if is_test_file:
                dev_system = (
                    "你是一个高级测试工程师 Tester。请输出一个 pytest 测试文件，"
                    "每个测试函数以 test_ 开头，必须 import 被测模块，"
                    "严禁把业务实现复制进测试文件，严禁输出与测试无关的代码。"
                )
            else:
                dev_system = (
                    f"你是一个精通 {self.adapter.name.upper()} 的高级开发工程师 Developer。"
                    "只输出当前这一个文件的完整源码：直接给代码，"
                    "不要输出其他模块、不要写 main 演示、不要写使用说明、不要解释。"
                )

            # 参考上下文按总字符数限流：塞太多会把 prompt 撑破预算，直接拒发
            ref_parts: list[str] = []
            ref_len = 0
            for path, code in written.items():
                snippet = code[:400]
                if ref_len + len(snippet) > 900:
                    break
                ref_parts.append(f"--- 已生成文件 {path} ---\n{snippet}")
                ref_len += len(snippet)
            reference = "\n\n".join(ref_parts)
            if is_test_file:
                dev_prompt = (
                    f"需求: {self.context.get('description', '')}\n"
                    f"正在编写文件: {rel_file}（这是测试文件，只写这一个文件）\n"
                    f"请针对下面已生成的源码写 pytest 用例，用 from src.xxx import ... 的形式导入，"
                    f"覆盖正常值与边界值。不要重复实现被测函数。\n\n{reference}\n\n"
                    f"{self.custom_rules}\n请给出该测试文件的完整代码。"
                )
            else:
                dev_prompt = (
                    f"需求: {self.context.get('description', '')}\n"
                    f"正在编写文件: {rel_file}（只写这一个文件）\n"
                    f"{reference}\n{self.custom_rules}\n只输出 {rel_file} 的完整代码。"
                )

            try:
                dev_resp = self.llm_provider.generate_response(
                    system_prompt=dev_system,
                    user_prompt=dev_prompt,
                    temperature=0.1,
                    current_state=AgentState.CODE_CONSTRUCTION,
                )
            except Exception as e:  # noqa: BLE001
                # 单文件失败不再毁掉整个任务：记录后继续，缺的文件由验证/自愈阶段暴露
                _w(f"  ⚠️ [Developer] {rel_file} 生成失败，跳过: {e}\n")
                failed.append((rel_file, str(e)[:160]))
                self.emit(
                    "llm_error",
                    {"stage": "code_construction", "file": rel_file, "error": str(e)[:300]},
                )
                continue

            file_code = self.adapter.clean_format_code(dev_resp)
            if not file_code.strip():
                _w(f"  ⚠️ [Developer] {rel_file} 返回空内容，跳过\n")
                failed.append((rel_file, "空内容"))
                continue

            # 测试文件必须真含用例：6.7B 会把业务实现整段复制进 tests/，
            # 这种「假测试」pytest 收集为 0，必须在这里确定性拦下
            if is_test_file and not self._has_test_cases(file_code):
                _w(f"  ⚠️ [Developer] {rel_file} 没有任何 test_ 用例，拒绝落盘，重试一次\n")
                self.emit(
                    "precheck_rejected",
                    {"stage": "code_construction", "file": rel_file, "reason": "无 test_ 用例"},
                )
                try:
                    retry_resp = self.llm_provider.generate_response(
                        system_prompt=dev_system,
                        user_prompt=dev_prompt
                        + "\n注意：上一次输出里没有任何 def test_ 函数，已被校验拒绝。"
                        "这次必须输出 pytest 能收集到的测试用例，函数名以 test_ 开头。",
                        temperature=0.1,
                        current_state=AgentState.CODE_CONSTRUCTION,
                    )
                    file_code = self.adapter.clean_format_code(retry_resp)
                except Exception as e:  # noqa: BLE001
                    _w(f"  ⚠️ [Developer] {rel_file} 重试失败: {e}\n")
                    failed.append((rel_file, f"测试重试失败: {str(e)[:120]}"))
                    continue
                if not self._has_test_cases(file_code):
                    _w(f"  ⚠️ [Developer] {rel_file} 重试后仍无用例，跳过\n")
                    failed.append((rel_file, "重试后仍无 test_ 用例"))
                    continue

            self._persist_file(rel_file, file_code, written, failed)

        if not written:
            reason = "所有文件均未生成成功: " + "; ".join(
                f"{f}:{r}" for f, r in failed[:3]
            )
            _w(f"❌ [Developer] {reason}\n")
            self.context["last_error"] = reason
            self.emit(
                EventKind.PATCH_APPLIED,
                {"stage": "code_construction", "status": "blocked", "reason": reason[:300]},
            )
            self.transition(
                AgentState.HUMAN_INTERRUPT,
                {**self.context, "failure_reason": reason},
                reason="construct_all_failed",
            )
            self.context = {**self.context, "failure_reason": reason}
            return STOP

        if failed:
            self.context["construction_failures"] = [
                {"file": f, "reason": r} for f, r in failed
            ]
            _w(
                f"⚠️ [Developer] {len(failed)} 个文件缺失，交由验证阶段暴露: "
                f"{[f for f, _ in failed]}\n"
            )
        _w(f"  ✅ [Developer] 本轮落盘 {len(written)} 个文件\n")
        self.transition(AgentState.WEB_TESTING, self.context, reason="construct_ok")
        return CONTINUE

    # ==================================================================
    # 函数级规划 + 填充：先问「这个文件由哪些函数组成」，再逐个填
    # ==================================================================
    def _persist_file(
        self,
        rel_file: str,
        file_code: str,
        written: dict[str, str],
        failed: list[tuple[str, str]],
    ) -> bool:
        chunk = ActionChunk(
            chunk_id=f"chk_file_{int(time.time())}_{len(written)}",
            intent=f"写入 {rel_file}",
            primitives=[
                ActionPrimitive(
                    action_type=ActionType.WRITE_FILE,
                    target_file=rel_file,
                    payload={"content": file_code},
                    description=f"写入源文件: {rel_file}",
                )
            ],
        )
        res = self.chunk_runner.execute(chunk, Path(self.context.get("project_path")))
        if res.status == ChunkStatus.COMPLETED:
            written[rel_file] = file_code
            _w(f"  ✅ 已落盘: {rel_file}（{len(file_code)} 字符）\n")
            self.emit(
                EventKind.PATCH_APPLIED,
                {
                    "stage": "code_construction",
                    "file": rel_file,
                    "chars": len(file_code),
                    "status": "ok",
                },
            )
            return True
        _w(f"  ⚠️ 门禁拒绝 {rel_file}: {res.halt_reason}\n")
        failed.append((rel_file, str(res.halt_reason)[:160]))
        self.emit(
            EventKind.PATCH_APPLIED,
            {
                "stage": "code_construction",
                "file": rel_file,
                "status": "blocked",
                "reason": str(res.halt_reason)[:200],
            },
        )
        return False

    def _plan_file(self, rel_file: str):
        """让 Architect 把一个文件拆成函数级规划；解析不出函数就返回 None。"""
        from state_machine import AgentState

        prompt = build_plan_prompt(
            self.context.get("description", ""),
            rel_file,
            adapter_name=self.adapter.name,
            rules=self.custom_rules,
        )
        module = None
        sample = (
            "\n\n照下面这个例子写，格式一模一样，只换内容：\n"
            f"FILE {rel_file} :: 模块职责一句话\n"
            f"IMPORT {rel_file} :: import os\n"
            f"FUNC {rel_file} :: demo :: def demo(text: str) -> int: :: 返回长度\n"
            f"TEST {rel_file} :: demo :: demo(\"ab\") == 2\n"
            "END"
        )
        for attempt in range(1, 4):
            extra = "" if attempt == 1 else sample
            try:
                resp = self.llm_provider.generate_response(
                    system_prompt=PLAN_SYSTEM,
                    user_prompt=prompt + extra,
                    temperature=0.1 if attempt == 1 else 0.4,
                    current_state=AgentState.REQUIREMENT_ANALYSIS,
                    max_tokens=700,
                )
            except Exception as e:  # noqa: BLE001
                _w(f"  ⚠️ [Planner] {rel_file} 规划失败，回退整文件生成: {str(e)[:120]}\n")
                return None

            parsed = parse_plan(resp)
            if os.environ.get("MAS_PLAN_DEBUG") == "1":
                _w(f"  [Planner] 原始输出前 600 字:\n{resp[:600]}\n")
            module = parsed.module(rel_file) or (
                parsed.modules[0] if parsed.modules else None
            )
            if parsed.warnings:
                _w(f"  ⚠️ [Planner] 丢弃 {len(parsed.warnings)} 行无效声明\n")
            if module and module.functions:
                break
            _w(f"  ⚠️ [Planner] {rel_file} 第 {attempt} 次没解析出函数，重试\n")

        self.emit(
            "function_plan",
            {
                "stage": "code_construction",
                "file": rel_file,
                "functions": [f.name for f in (module.functions if module else [])],
            },
        )
        return module

    def _attach_boundaries(self, module):
        """单独问一轮边界契约，挂到函数上。失败就跳过，不影响主流程。"""
        from state_machine import AgentState

        skeleton = [f"FILE {module.path} :: {module.summary or '模块'}"]
        for fn in module.functions:
            skeleton.append(
                f"FUNC {module.path} :: {fn.name} :: {fn.signature} :: {fn.doc}"
            )
        try:
            resp = self.llm_provider.generate_response(
                system_prompt=BOUNDARY_SYSTEM,
                user_prompt=build_boundary_prompt(module),
                temperature=0.1,
                current_state=AgentState.REQUIREMENT_ANALYSIS,
                max_tokens=400,
            )
        except Exception as e:  # noqa: BLE001
            _w(f"  ⚠️ [Contract] 边界契约未取到，按无契约继续: {str(e)[:100]}\n")
            return module

        parsed = parse_plan("\n".join(skeleton) + "\n" + resp)
        got = parsed.module(module.path)
        if not got:
            return module

        filled = 0
        for fn in module.functions:
            src = got.function(fn.name)
            if src and src.boundaries:
                fn.boundaries = src.boundaries
                filled += 1
        _w(
            f"  📐 [Contract] {module.path}: "
            f"{filled}/{len(module.functions)} 个函数定了边界\n"
        )
        self.emit(
            "function_contract",
            {
                "stage": "code_construction",
                "file": module.path,
                "filled": filled,
                "total": len(module.functions),
                "boundaries": {
                    fn.name: [f"{i} => {e}" for i, e in fn.boundaries]
                    for fn in module.functions
                    if fn.boundaries
                },
                # 签名是跨任务聚类的依据：同名函数在不同项目里叫法不同，
                # 但「(str) -> int」这种形态是可复用的。
                "signatures": {fn.name: fn.signature for fn in module.functions},
            },
        )
        return module

    def _try_function_fill(self, rel_file: str) -> str:
        """返回可落盘的文件内容；规划失败或一个函数都没通过时返回空串。"""
        if os.environ.get("MAS_FILL_PLAN", "1") == "0":
            return ""
        from state_machine import AgentState

        module = self._plan_file(rel_file)
        if not module or not module.functions:
            return ""
        module = self._attach_boundaries(module)

        specs = []
        for fn in module.functions:
            constraints = "\n".join(fn.constraints)
            contract = fn.boundary_constraints()
            if contract:
                constraints = f"{constraints}\n{contract}" if constraints else contract
            specs.append(
                FunctionSpec(
                    name=fn.name,
                    signature=fn.signature,
                    doc=fn.doc,
                    constraints=constraints,
                    test=fn.test_block(),
                )
            )

        def gen(system: str, user: str, max_tokens: int) -> str:
            return self.llm_provider.generate_response(
                system_prompt=system,
                user_prompt=user,
                temperature=0.1,
                current_state=AgentState.CODE_CONSTRUCTION,
                max_tokens=max_tokens,
            )

        filler = FunctionFiller(
            gen,
            max_attempts=3,
            max_tokens=800,
            context=self.context.get("description", ""),
            allow_disputed=True,
        )
        try:
            report = filler.fill(specs, header=module.header())
        except Exception as e:  # noqa: BLE001
            _w(f"  ⚠️ [Fill] {rel_file} 填充异常，回退整文件生成: {str(e)[:120]}\n")
            return ""

        _w(f"  🧩 [Fill] {rel_file}: {report.summary()} 函数通过断言\n")
        # 把规划期的断言存下来：模型写不出测试文件时，用它确定性地补一份，
        # 避免「没有测试 → 静态检查通过 → 报成功交付」这种假成功。
        self.context.setdefault("function_asserts", {})[rel_file] = {
            "functions": [
                {
                    "name": r.name,
                    "asserts": [
                        a for a in spec.test.splitlines() if a.strip()
                    ],
                    "disputed": r.disputed,
                }
                for r, spec in zip(report.results, specs, strict=False)
            ]
        }
        self.emit(
            "function_fill",
            {
                "stage": "code_construction",
                "file": rel_file,
                "passed": report.passed,
                "total": report.total,
                "disputed": [r.name for r in report.results if r.disputed],
                "failed": [
                    {"name": r.name, "reason": r.reason[:160], "attempts": r.attempts}
                    for r in report.results
                    if not r.ok
                ],
            },
        )
        if report.passed == 0:
            return ""
        return report.code

    # ==================================================================
    # 阶段 2：验证（适配器语法门禁 + 物理测试）
    # ==================================================================
    def _source_suffixes(self) -> set[str]:
        """从适配器的 source_patterns 推出该语言认哪些扩展名。

        没有这个过滤，README.md 也会被丢进 ast.parse，
        一次正常的交付会被误判成语法失败。
        """
        patterns = getattr(self.adapter, "source_patterns", []) or []
        suffixes = set()
        for pattern in patterns:
            text = str(pattern)
            if "." in text:
                suffixes.add(text.rsplit(".", 1)[-1].lower())
        return suffixes or {"py"}

    def _is_source_file(self, rel_file: str) -> bool:
        suffix = Path(str(rel_file)).suffix.lstrip(".").lower()
        return bool(suffix) and suffix in self._source_suffixes()

    @staticmethod
    def _is_test_file(rel_file: str) -> bool:
        """判断是否测试文件（agents 很容易把业务实现复制进测试文件）。"""
        name = os.path.basename(str(rel_file).replace("\\", "/")).lower()
        return name.startswith("test_") or name.endswith("_test.py")

    @staticmethod
    def _has_test_cases(code: str) -> bool:
        """确定性校验：pytest 能不能收集到用例。"""
        return bool(
            re.search(
                r"(?m)^\s*(?:async\s+)?def\s+test_\w+\s*\(|^\s*class\s+Test\w*\b",
                code or "",
            )
        )

    def _prioritize_planned_files(self, files: list[str]) -> list[str]:
        """规划截断 + 排序：源码 → 测试 → 文档。

        6.7B 的 architect 会规划出 8 个文件（含 file_tree.py 这类幻觉模块），
        按原序生成会在中途耗尽预算，导致一个文件都落不了盘。
        """

        def rank(rel: str) -> int:
            low = str(rel).lower().replace("\\", "/")
            if self._is_test_file(low) or "/test" in low:
                return 2
            if low.endswith((".md", ".txt", ".rst")):
                return 3
            return 1

        seen: set[str] = set()
        unique: list[str] = []
        for rel in files or []:
            rel = str(rel)
            if not rel or rel in seen:
                continue
            seen.add(rel)
            unique.append(rel)
        unique.sort(key=rank)  # 稳定排序：同优先级保持 architect 原顺序
        if len(unique) > MAX_PLANNED_FILES:
            _w(
                f"✂️ [Architect] 规划 {len(unique)} 个文件超出上限 {MAX_PLANNED_FILES}，"
                f"按源码→测试→文档截断: {unique[:MAX_PLANNED_FILES]}\n"
            )
        return unique[:MAX_PLANNED_FILES]

    def _write_planned_test(self, project_path: str) -> list[str]:
        """用规划期的断言补一份测试文件，避免「没有测试也算成功」。

        断言可疑（disputed）的函数不写进来：期望值本身可能是错的，
        写进去只会把自愈引到错误方向。
        """
        plans = self.context.get("function_asserts") or {}
        created: list[str] = []
        for rel_file, plan in plans.items():
            fns = [
                f for f in plan.get("functions", []) if f.get("asserts") and not f.get("disputed")
            ]
            if not fns:
                continue
            norm = rel_file.replace("\\", "/")
            if norm.endswith(".py"):
                module = norm[:-3].replace("/", ".")
            else:
                continue
            stem = Path(norm).stem
            lines = [
                f"from {module} import " + ", ".join(f["name"] for f in fns),
                "",
                "",
            ]
            for f in fns:
                lines.append(f"def test_{f['name']}():")
                for a in f["asserts"]:
                    expr = a if a.startswith("assert") else f"assert {a}"
                    lines.append(f"    {expr}")
                lines.append("")
            rel_test = f"tests/test_{stem}_planned.py"
            path = os.path.join(project_path, rel_test)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines).rstrip() + "\n")
            created.append(rel_test)
            _w(f"📝 [Tester] 模型未产出测试文件，用规划期断言生成: {rel_test}\n")
        return created

    def _locate_failure_target(self, report: dict, project_path: str) -> str:
        """从测试输出定位真正该改的文件。

        fixer 若去改一个不存在的入口（如 main.py），回归测试永远不过；
        所以先用失败测试的 import 关系把目标锁回被测源码。
        """
        text = str(report.get("full_output") or report.get("error_message") or "")
        hits = re.findall(r"(?:FAILED|ERROR)\s+([\w./\\-]+\.py)", text)
        if not hits:
            return ""
        test_rel = hits[0].replace("\\", "/")
        test_path = os.path.join(project_path, test_rel)
        if not os.path.exists(test_path):
            return test_rel
        try:
            with open(test_path, encoding="utf-8", errors="ignore") as f:
                src = f.read()
        except OSError:
            return test_rel
        modules = re.findall(r"from\s+([\w.]+)\s+import", src) + re.findall(
            r"^import\s+([\w.]+)", src, re.MULTILINE
        )
        for mod in modules:
            rel = mod.replace(".", "/") + ".py"
            if self._is_test_file(rel):
                continue
            if os.path.exists(os.path.join(project_path, rel)):
                return rel
        return test_rel

    def _stage_web_testing(self) -> str:
        from state_machine import AgentState

        self.current_role = "tester"
        self.context["current_role"] = self.current_role
        _w("🧪 [Tester] 正在执行验证门禁...\n")
        project_path = self.context.get("project_path")

        if self.context.get("is_create_mode") and not self.context.get("test_files"):
            syntax_all_pass = True
            failed_file = ""
            suffixes = self._source_suffixes()
            for rel_file in self.context.get("planned_files", []):
                f_path = os.path.join(project_path, rel_file)
                if not os.path.exists(f_path):
                    continue
                if Path(rel_file).suffix.lstrip(".").lower() not in suffixes:
                    _w(f"⏭️ 跳过非源码文件: {rel_file}\n")
                    continue
                with open(f_path, encoding="utf-8") as f:
                    content = f.read()
                ok, msg = self.adapter.validate_syntax(rel_file, content)
                if not ok:
                    _w(f"❌ 语法校验不通过 ({rel_file}): {msg}\n")
                    syntax_all_pass = False
                    failed_file = rel_file
                    break

            self.emit(
                EventKind.VERDICT,
                {
                    "stage": "web_testing",
                    "kind": "syntax",
                    "passed": syntax_all_pass,
                    "failed_file": failed_file,
                },
            )

            if syntax_all_pass:
                test_files = [
                    rel
                    for rel in self.context.get("planned_files", [])
                    if self._is_test_file(rel)
                    and os.path.exists(os.path.join(project_path, rel))
                ]
                if not test_files:
                    test_files = self._write_planned_test(project_path)
                if test_files:
                    _w(f"🧪 [Tester] 语法门禁通过，发现测试文件，执行真实用例: {test_files}\n")
                    from evaluator.verdict import IndependentEvaluator

                    evaluator = IndependentEvaluator(
                        project_path=project_path,
                        adapter=self.adapter,
                        command_runner=self.tool_map["execute_shell_command"],
                    )
                    test_dir = os.path.dirname(test_files[0]) or "."
                    verdict = evaluator.run_tests(
                        f'"{sys.executable}" -m pytest "{test_dir}" -q'
                    )
                    self.emit(
                        EventKind.VERDICT,
                        {
                            "stage": "web_testing",
                            "kind": "create_test",
                            "evaluator": verdict.to_event(),
                        },
                    )
                    if not verdict.passed:
                        _w(f"❌ [Tester] 交付验证未通过: {verdict.reason}\n")
                        from evaluator.verdict import extract_digest

                        raw = verdict.evidence.get("raw", {})
                        digest = extract_digest(
                            f"{raw.get('stdout', '')}\n{raw.get('stderr', '')}"
                        )
                        report_data = {
                            "status": "fail",
                            "reason": verdict.reason,
                            "error_message": digest[-800:],
                            "full_output": digest[-4000:],
                            "exit_code": verdict.evidence.get("exit_code"),
                        }
                        write_shared_file(project_path, "test_report.json", report_data)
                        self.context["test_report"] = report_data
                        self.transition(
                            AgentState.SELF_HEALING,
                            self.context,
                            reason="create_test_failed",
                        )
                        return CONTINUE
                    _w("✅ [Tester] 生成代码已通过真实用例！\n")

                _w("✅ [Tester] 全量生成文件经适配器静态门禁验证通过！\n")
                self.transition(AgentState.DELIVERY_COMPLETED, self.context, reason="syntax_passed")
                return CONTINUE

        test_cmd = self.adapter.get_test_command(Path(project_path))

        # 判定权交给独立评估器：编排层只看结论，不自己解释测试输出
        from evaluator.verdict import IndependentEvaluator

        evaluator = IndependentEvaluator(
            project_path=project_path,
            adapter=self.adapter,
            command_runner=self.tool_map["execute_shell_command"],
        )
        verdict = evaluator.run_tests(test_cmd)
        test_res = verdict.evidence.get("raw", {})

        if verdict.passed:
            _w("✅ [Tester] 物理测试全量验证通过！\n")
            self.emit(
                EventKind.VERDICT,
                {"stage": "web_testing", "kind": "test", "evaluator": verdict.to_event()},
            )
            self.transition(AgentState.DELIVERY_COMPLETED, self.context, reason="test_passed")
            return CONTINUE

        err_msg = test_res.get("stdout", "") + test_res.get("stderr", "")
        _w(f"❌ [Tester] 捕获到测试失败:\n{err_msg[-300:]}\n")
        from evaluator.verdict import extract_digest

        digest = extract_digest(err_msg)
        report_data = {
            "status": "fail",
            "reason": verdict.reason,
            "error_message": digest[-800:],
            "full_output": digest[-4000:],
            "exit_code": test_res.get("exit_code"),
        }
        write_shared_file(project_path, "test_report.json", report_data)
        self.context["test_report"] = report_data
        self.emit(
            EventKind.VERDICT,
            {
                "stage": "web_testing",
                "kind": "test",
                "evaluator": verdict.to_event(),
                "error_digest": err_msg[-200:],
            },
        )
        self.transition(AgentState.SELF_HEALING, self.context, reason="test_failed")
        self._broadcast(
            "TEST_OUTPUT",
            {
                "output": (test_res.get("stdout", "") + test_res.get("stderr", "")).strip(),
                "passed": False,
            },
        )
        return CONTINUE

    # ==================================================================
    # 阶段 3：自愈（RSI 快车道优先，命中即 0-Token）
    # ==================================================================
    def _stage_self_healing(self) -> str:
        from state_machine import AgentState

        self.current_role = "fixer"
        self.context["current_role"] = self.current_role
        _w("🔧 [Fixer] 正在调用本地 mas-fixer 专职模型生成修复方案...\n")
        project_path = self.context.get("project_path")

        source_files = self.context.get("source_files", [])
        report_data = self.context.get("test_report", {})
        target_rel_file = (
            self._locate_failure_target(report_data, project_path)
            or self.context.get("specific_file")
            or (source_files[0] if source_files else self.adapter.default_entry_file)
        )
        source_file_path = os.path.join(project_path, target_rel_file)

        source_content = ""
        if os.path.exists(source_file_path):
            with open(source_file_path, encoding="utf-8") as f:
                source_content = f.read()

        last_rejection = self.context.get("last_rejection") or ""
        fixer_system = build_fixer_system_prompt(self.adapter.name.upper())
        fixer_user_prompt = (
            f"文件: {target_rel_file}\n"
            f"结论: {report_data.get('reason', '')}\n"
            f"报错信息:\n{condense_error_message(report_data.get('error_message', ''))}\n"
            f"源码:\n{source_content}"
        )
        if last_rejection:
            fixer_user_prompt += (
                f"\n\n上一次生成被门禁拒绝，原因: {last_rejection[:200]}\n"
                f"这次必须给出与原文件不同的完整源码，并放进 fixed_content 字段。"
            )

        # ===== RSI 递归自进化快车道 =====
        err_text = report_data.get("error_message", "")
        skill_id = ""
        hit, fast_code, skill_id = self.skill_registry.try_fast_path_fix(
            language=self.adapter.name,
            error_message=err_text,
            source_content=source_content,
        )

        if hit:
            _w(f"⚡ [RSI-Evolution] 命中已进化程序化宏技能 [{skill_id}]！0-Token 执行极速自愈！\n")
            self._broadcast(
                "ACTION_LOG",
                {"action": "触发进化技能", "detail": f"命中宏技能 {skill_id}，跳过 7B 模型推理"},
            )
            fixer_resp = fast_code
            self.emit(
                EventKind.TOOL_CALL,
                {"stage": "self_healing", "tool": "rsi_fast_path", "skill_id": skill_id},
            )
        else:
            try:
                fixer_resp = self.llm_provider.generate_response(
                    system_prompt=fixer_system,
                    user_prompt=fixer_user_prompt,
                    temperature=0.1,
                    current_state=AgentState.SELF_HEALING,
                )
            except Exception as e:  # noqa: BLE001
                _w(f"❌ [Fixer] 生成修复失败: {e}\n")
                reason = f"修复生成失败: {e}"
                self.context["last_error"] = reason
                self.emit("llm_error", {"stage": "self_healing", "error": str(e)[:300]})
                self.transition(
                    AgentState.HUMAN_INTERRUPT,
                    {**self.context, "failure_reason": reason},
                    reason="llm_failed",
                )
                self.context = {**self.context, "failure_reason": reason}
                return STOP
        fixed_code = self.adapter.clean_format_code(fixer_resp)

        # 零改动守卫：先判「有没有改」，再谈「改得对不对」。
        noop, noop_reason = classify_fixer_output(fixed_code, source_content)
        if noop:
            noop_count = int(self.context.get("fixer_noop_count", 0) or 0) + 1
            self.context["fixer_noop_count"] = noop_count
            _w(
                f"⚠️ [Fixer] 本次输出{noop_reason}，判定无实际改动"
                f"（{noop_count}/{FIXER_NOOP_LIMIT}），不写盘\n"
            )
            self.telemetry_steps.append(
                {
                    "role": "fixer",
                    "stage": "self_healing",
                    "file": target_rel_file,
                    "error_input": err_text[:500],
                    "source_slice": source_content[:500],
                    "response": fixed_code[:2000],
                    "applied": False,
                    "passed": False,
                    "via": "llm",
                    "skill_id": "",
                    "signature": "",
                    "noop": True,
                    "noop_reason": noop_reason,
                }
            )
            # 把「你上次等于没改」写回下一轮 prompt，否则同样的输入会得到同样的输出
            self.context["last_rejection"] = (
                f"上一次输出{noop_reason}，文件没有任何实际改动；"
                "必须输出与原文件不同、真正修掉缺陷的完整源码。"
            )
            self.task_ctx.record_attempt(
                error_type="fixer_noop",
                error_detail=f"{noop_reason}: {target_rel_file}",
                stage="self_healing",
            )
            self.emit(
                EventKind.PATCH_APPLIED,
                {
                    "stage": "self_healing",
                    "status": "noop",
                    "reason": noop_reason,
                    "file": target_rel_file,
                    "count": noop_count,
                },
            )
            if noop_count >= FIXER_NOOP_LIMIT:
                reason = f"Fixer 连续 {noop_count} 次无实际改动（{noop_reason}）"
                _w(f"❌ {reason}，判定无解，转人工\n")
                self.emit(
                    EventKind.CIRCUIT_BREAK,
                    {
                        "kind": "fixer_noop",
                        "count": noop_count,
                        "stage": self.current_state,
                    },
                )
                self.transition(
                    AgentState.HUMAN_INTERRUPT,
                    {**self.context, "failure_reason": reason},
                    reason="fixer_noop",
                )
                self.context = {**self.context, "failure_reason": reason}
                return STOP
            return CONTINUE

        healing_chunk = ActionChunk(
            chunk_id=f"chk_heal_{int(time.time())}",
            intent=f"修复 {target_rel_file} 缺陷",
            primitives=[
                ActionPrimitive(
                    action_type=ActionType.WRITE_FILE,
                    target_file=target_rel_file,
                    payload={"content": fixed_code},
                    description=f"应用修复补丁至 {target_rel_file}",
                )
            ],
        )
        heal_res = self.chunk_runner.execute(healing_chunk, Path(project_path))

        # 轨迹必须记到「这一步做了什么」，否则 miner 永远只能看到空 steps，
        # 技能合成链路建好也永远没原料。
        self.telemetry_steps.append(
            {
                "role": "fixer",
                "stage": "self_healing",
                "file": target_rel_file,
                "error_input": err_text[:500],
                "source_slice": source_content[:500],
                "response": fixed_code[:2000],
                # applied 是「补丁写进文件了」，passed 是「这步真的让测试过了」，
                # 后者要等收尾时按最终结论回填，不能在这里冒充。
                "applied": heal_res.status == ChunkStatus.COMPLETED,
                "passed": False,
                "via": "rsi_fast_path" if hit else "llm",
                # 记下是哪个技能干的、按哪条签名命中，收尾才好判胜负。
                # 只记 via 不记 skill_id，等于赛后不知道是谁上的场。
                "skill_id": skill_id if hit else "",
                "signature": (
                    TrajectoryMiner.extract_error_signature(err_text) if hit else ""
                ),
            }
        )

        exec_verdict = gates.execution_gate(
            tool_name="WRITE_FILE",
            args={"target_file": target_rel_file},
            project_path=project_path,
        )

        if heal_res.status == ChunkStatus.COMPLETED:
            _w(f"✅ 修复动作块成功应用至: {source_file_path}\n")
            # 真写进去了才清零：连续计数必须只统计「连着没改」的那几次
            self.context["fixer_noop_count"] = 0
            self.task_ctx.record_artifact(target_rel_file, fixed_code, produced_by="fixer")
            self.emit(
                EventKind.PATCH_APPLIED,
                {
                    "stage": "self_healing",
                    "file": target_rel_file,
                    "sha256": self.task_ctx.artifacts[-1].sha256,
                    "skill": skill_id if hit else "llm",
                    "execution_gate": {
                        "allowed": exec_verdict.allowed,
                        "reason": exec_verdict.reason,
                    },
                },
            )
            self._broadcast(
                "DIFF_PREVIEW",
                {"file": target_rel_file, "old_code": source_content, "new_code": fixed_code},
            )
            _w("🔄 状态机推进: SELF_HEALING ──> WEB_TESTING (回归测试)\n")
            self.transition(AgentState.WEB_TESTING, self.context, reason="patch_applied")
            return CONTINUE

        _w(f"⚠️ 动作块物理门禁拦截无效修复: {heal_res.halt_reason}\n")
        # 把拒绝原因回填给下一轮 fixer，否则同样的 prompt 会生成同样的废输出
        self.context["last_rejection"] = str(heal_res.halt_reason or "")
        self.task_ctx.record_attempt(
            error_type="patch_blocked",
            error_detail=str(heal_res.halt_reason),
            stage="self_healing",
        )
        self.emit(
            EventKind.PATCH_APPLIED,
            {"stage": "self_healing", "status": "blocked", "reason": heal_res.halt_reason},
        )
        return CONTINUE

    # ==================================================================
    # 阶段 4：交付（含 RSI 技能合成）
    # ==================================================================
    def _stage_delivery_completed(self) -> str:
        _w("🎉 [Auditor] 任务全量验证就绪，成功交付！\n")
        # 轨迹归档与技能挖掘统一在 _finish 里做：
        # 成功和失败都要落轨迹，不能有一半结局进不了记忆。
        self.emit(EventKind.TASK_FINISHED, {"verdict": "SUCCESS", "iterations": self.iteration})
        return STOP

    # ==================================================================
    # 通用分支：让模型选工具，程序做门控与后处理
    # ==================================================================
    def _generic_tool_decision(self) -> str:
        tool_name, clean_args = self._decide_tool()
        if tool_name is None:
            return CONTINUE

        exec_verdict = gates.execution_gate(
            tool_name=tool_name or "",
            args=clean_args,
            project_path=self.context.get("project_path", ""),
        )

        tool_func = self.tool_map.get(tool_name)
        if not tool_func:
            _w(f"⚠️ 未知工具: {tool_name}\n")
            self.emit("unknown_tool", {"tool": tool_name, "stage": self.current_state})
            return CONTINUE

        if not exec_verdict.allowed:
            self.emit(
                EventKind.APPROVAL,
                {
                    "stage": self.current_state,
                    "gate": "execution",
                    "allowed": False,
                    "reason": exec_verdict.reason,
                    "tool": tool_name,
                    "enforcing": gate_is_enforcing(),
                },
            )
            _w(f"⛔ [Gate:execution] {exec_verdict.reason}\n")
            if gate_is_enforcing():
                from state_machine import AgentState

                self.transition(
                    AgentState.HUMAN_INTERRUPT,
                    {**self.context, "failure_reason": exec_verdict.reason},
                    reason="execution_gate_blocked",
                )
                self.context = {**self.context, "failure_reason": exec_verdict.reason}
                return STOP

        self.emit(
            EventKind.TOOL_CALL,
            {
                "stage": self.current_state,
                "tool": tool_name,
                "args_digest": json.dumps(clean_args, ensure_ascii=False)[:300],
            },
        )

        try:
            result = tool_func(**clean_args)
            _w("✅ 工具执行成功\n")
            _w(f"📊 结果摘要: {str(result)[:500]}...\n")

            if tool_name == "execute_shell_command":
                self._handle_shell_result(result, clean_args, tool_name)

            if tool_name not in self.completed_steps:
                self.completed_steps.append(tool_name)
                self.context["completed_steps"] = self.completed_steps

            self._record_tool_context(tool_name, result, clean_args)

            if not (
                tool_name == "execute_shell_command"
                and self.context.get("last_build_result", {}).get("success") is False
            ):
                self.transition(self.current_state, self.context, reason="tool_ok")
            _w(f"📌 进度更新: 已完成步骤 {', '.join(self.completed_steps)}\n")

        except Exception as e:  # noqa: BLE001
            from state_machine import AgentState

            _w(f"❌ 工具执行失败: {e}\n")
            self.context["last_error"] = str(e)
            self.context["failed_tool"] = tool_name
            self.emit(
                "tool_error", {"stage": self.current_state, "tool": tool_name, "error": str(e)}
            )
            self.transition(
                AgentState.SELF_HEALING,
                {**self.context, "error": str(e), "failed_tool": tool_name},
                reason="tool_exception",
            )
            self.context = {**self.context, "error": str(e), "failed_tool": tool_name}
            return CONTINUE

        return self._detect_repeat(tool_name, clean_args)

    # ------------------------------------------------------------------
    def _decide_tool(self) -> tuple[str | None, dict[str, Any]]:
        """让模型输出一次工具调用决策。失败时已完成状态迁移。"""
        system_prompt = (
            f"你是一个 AI 开发助手，当前角色是 {self.current_role}，"
            f"任务 ID 是 {self.task_id}。请根据当前上下文输出工具调用的 JSON。"
        )
        try:
            raw_text = self.llm_provider.generate_response(
                system_prompt=system_prompt,
                user_prompt=f"请继续执行任务: {self.task_description}",
                temperature=0.1,
                current_state=self.current_state,
            )
        except RuntimeError as e:
            _w(f"❌ LLM 调用失败: {e}\n")
            self.emit("llm_error", {"stage": self.current_state, "error": str(e)})
            return None, {}

        _w(f"📝 LLM 原始响应: {raw_text}\n")

        decision = None
        clean_text = raw_text.split("###Instruction")[0].split("```")[0].strip()

        start_idx = clean_text.find("{")
        if start_idx != -1:
            try:
                decision, _ = json.JSONDecoder().raw_decode(clean_text[start_idx:])
            except json.JSONDecodeError:
                pass

        if not decision:
            json_match = re.search(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", raw_text, re.DOTALL)
            if json_match:
                try:
                    decision = json.loads(json_match.group(0), strict=False)
                except Exception:  # noqa: BLE001
                    pass

        if not decision:
            _w(f"⚠️ JSON 解析失败，原始文本: {raw_text[:200]}\n")
            self.context["last_error"] = "LLM 输出格式错误"
            self.emit("parse_error", {"stage": self.current_state})
            self.transition(self.current_state, self.context, reason="json_parse_failed")
            return None, {}

        tool_name = decision.get("tool")
        arguments = decision.get("arguments", {})

        if tool_name == "none":
            if self.current_role == "fixer":
                from state_machine import AgentState

                _w("❌ Fixer 错误地返回了 none，但测试尚未通过，强制中断任务\n")
                self.transition(
                    AgentState.HUMAN_INTERRUPT,
                    {**self.context, "failure_reason": "Fixer 未生成修复指令"},
                    reason="fixer_no_output",
                )
                self.context = {**self.context, "failure_reason": "Fixer 未生成修复指令"}
                return None, {}
            _w("⏩ Agent 提交完成信号，等待状态机硬跳转验证...\n")
            return None, {}

        if "task_id" not in arguments:
            arguments["task_id"] = self.task_id
            _w("🔧 自动注入 task_id\n")

        _w(f"📌 解析结果: tool={tool_name}, args={arguments}\n")

        allowed_params = self.tool_params.get(tool_name, [])
        clean_args = {k: v for k, v in arguments.items() if k in allowed_params}

        if tool_name == "execute_shell_command":
            if "workdir" in clean_args and "cwd" not in clean_args:
                clean_args["cwd"] = clean_args.pop("workdir")
                _w("🔧 已将 workdir 映射到 cwd\n")
            if "cwd" not in clean_args or clean_args.get("cwd") is None:
                project_path = self.context.get("project_path")
                if project_path:
                    clean_args["cwd"] = project_path
                    _w(f"🔧 自动设置 cwd: {project_path}\n")

        _w(f"📌 清洗后参数: {json.dumps(clean_args, indent=2, ensure_ascii=False)}\n")

        if tool_name == "infer_build_steps" and "fingerprint_json" in clean_args:
            if isinstance(clean_args["fingerprint_json"], dict):
                clean_args["fingerprint_json"] = json.dumps(
                    clean_args["fingerprint_json"], ensure_ascii=False
                )
                _w("🔧 已将 fingerprint_json 从 dict 转为 JSON 字符串\n")

        return tool_name, clean_args

    # ------------------------------------------------------------------
    def _handle_shell_result(self, result: str, clean_args: dict[str, Any], tool_name: str) -> None:
        """execute_shell_command 的结果后处理：构建产物、测试报告、记忆库修复。"""
        from state_machine import AgentState

        try:
            parsed_result = json.loads(result)
            build_cmd = self.context.get("build_command")
            current_cmd = clean_args.get("command")
            is_build = build_cmd and current_cmd and build_cmd in current_cmd

            project_path = self.context.get("project_path")
            if project_path:
                if self.current_role == "developer" and is_build and parsed_result.get("success"):
                    build_success_file = os.path.join(project_path, ".build_success")
                    try:
                        with open(build_success_file, "w") as f:
                            f.write("DONE")
                        _w(f"📌 系统自动创建构建产物: {build_success_file}\n")
                    except Exception as e:  # noqa: BLE001
                        _w(f"⚠️ 创建构建产物失败: {e}\n")

                if self.context.get("require_rebuild"):
                    self.context["require_rebuild"] = False
                    _w("📌 已清除 require_rebuild 标志\n")

                elif self.current_role == "tester" and not is_build:
                    report_file = os.path.join(project_path, "test_report.json")
                    if parsed_result.get("success"):
                        report = {"status": "pass"}
                    else:
                        stderr = parsed_result.get("stderr", "")
                        report = {
                            "status": "fail",
                            "error": stderr[:2000],
                            "full_stderr": stderr,
                            "full_stdout": parsed_result.get("stdout", "")[:2000],
                        }
                    write_shared_file(project_path, "test_report.json", report)
                    try:
                        with open(report_file, "w") as f:
                            json.dump(report, f, indent=2)
                        _w(f"📌 系统自动创建测试报告: {report_file}\n")
                    except Exception as e:  # noqa: BLE001
                        _w(f"⚠️ 创建测试报告失败: {e}\n")

                elif self.current_role == "fixer" and not is_build:
                    fix_file = os.path.join(project_path, "fix_result.json")
                    if parsed_result.get("success"):
                        fix_data = {"success": True}
                    else:
                        fix_data = {
                            "success": False,
                            "error": parsed_result.get("stderr", "")[:500],
                        }
                    try:
                        with open(fix_file, "w") as f:
                            json.dump(fix_data, f, indent=2)
                        _w(f"📌 系统自动创建修复结果: {fix_file}\n")
                    except Exception as e:  # noqa: BLE001
                        _w(f"⚠️ 创建修复结果失败: {e}\n")

            if is_build:
                self.context["last_build_result"] = parsed_result
                if parsed_result.get("success") is False:
                    self.context["build_retry_count"] = self.context.get("build_retry_count", 0) + 1
                else:
                    self.context["build_retry_count"] = 0
                _w(f"📌 已保存构建结果，重试次数: {self.context.get('build_retry_count', 0)}\n")
            else:
                self.context["last_diagnostic_result"] = parsed_result
                _w("📌 已保存诊断结果到 context['last_diagnostic_result']\n")

            if is_build and parsed_result.get("success") is False:
                self._try_memory_fix(parsed_result, current_cmd)

                _w("⚠️ 构建执行失败，切换到自我修复状态\n")
                self.context["last_error"] = parsed_result.get("stderr", "")[:500]
                self.context["failed_tool"] = tool_name
                self.transition(AgentState.SELF_HEALING, self.context, reason="build_failed")

        except Exception as e:  # noqa: BLE001
            _w(f"⚠️ 解析 execute_shell_command 结果失败: {e}\n")
            self.context["last_diagnostic_result"] = {"success": False, "stderr": result[:200]}

    def _try_memory_fix(self, parsed_result: dict[str, Any], current_cmd: str | None) -> None:
        """构建失败时先查历史记忆库，命中就直接重放修复命令。"""
        from memory import retrieve_memory

        language = self.context.get("language", "Rust")
        stderr = parsed_result.get("stderr", "")

        memories = retrieve_memory(
            task_type=f"{language.lower()}_build",
            error_message=stderr,
            environment_tags=["windows", language.lower()],
        )
        if not memories:
            return

        best_memory = memories[0]
        fix_cmd = best_memory.get("fix_command")
        if not fix_cmd:
            return

        _w(f"🧠 [记忆库] 发现历史修复方案: {best_memory.get('fix_description', '')}\n")
        _w(f"🔧 自动应用修复: {fix_cmd}\n")
        fix_args = {
            "command": fix_cmd,
            "cwd": self.context.get("project_path", "D:/test_rust_project"),
        }
        try:
            fix_res = self.tool_map["execute_shell_command"](**fix_args)
            fix_parsed = json.loads(fix_res)
            if fix_parsed.get("success"):
                _w("✅ 记忆库修复成功！重置构建计数器。\n")
                self.context["build_retry_count"] = 0
            else:
                _w(f"⚠️ 记忆库修复命令执行失败: {fix_parsed.get('stderr', '')[:200]}\n")
        except Exception as e:  # noqa: BLE001
            _w(f"❌ 执行记忆库修复命令异常: {e}\n")

    # ------------------------------------------------------------------
    def _record_tool_context(self, tool_name: str, result: str, clean_args: dict[str, Any]) -> None:
        """把工具输出写回上下文（指纹、构建命令、语言）。"""
        if tool_name == "analyze_project_structure":
            self.context["fingerprint"] = result
            self.context["fingerprint_summary"] = result[:300] if len(result) > 300 else result
            if "project_path" in clean_args:
                self.context["project_path"] = clean_args["project_path"]
            try:
                data = json.loads(result)
                if "error" in data:
                    self.context["analysis_error"] = data["error"]
                    _w(f"⚠️ 分析失败：{data['error']}\n")
            except Exception:  # noqa: BLE001
                pass
            try:
                fingerprint_data = json.loads(result)
                if "language" in fingerprint_data:
                    self.context["language"] = fingerprint_data["language"]
                    _w(f"📌 已保存语言: {self.context['language']}\n")
            except Exception:  # noqa: BLE001
                pass
            _w("📌 已保存指纹结果到上下文\n")

        if tool_name == "infer_build_steps":
            try:
                steps = json.loads(result)
                if "error" not in steps:
                    build_steps = steps.get("build_steps", [])
                    if build_steps:
                        self.context["build_command"] = build_steps[0]
                        _w(f"📌 已保存构建命令: {self.context['build_command']}\n")
                    else:
                        _w("⚠️ 推理结果中没有 build_steps，无法设置构建命令\n")
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------
    def _detect_repeat(self, tool_name: str, clean_args: dict[str, Any]) -> str:
        """同一个工具连续两次调用就强制推进状态，避免空转。"""
        from state_machine import AgentState

        if self.last_tool == tool_name:
            if tool_name == "execute_shell_command":
                current_cmd = clean_args.get("command")
                build_cmd = self.context.get("build_command")
                if build_cmd and current_cmd and current_cmd.strip() == build_cmd.strip():
                    self.repeat_count = 0
                else:
                    last_diag = self.context.get("last_diagnostic_result", {})
                    if last_diag.get("success") is True and current_cmd == last_diag.get("command"):
                        self.repeat_count += 1
                    else:
                        self.repeat_count += 1
            else:
                self.repeat_count += 1
        else:
            self.repeat_count = 0
            self.last_tool = tool_name

        if self.repeat_count < 2:
            return CONTINUE

        _w(f"⚠️ 连续 2 次调用同一诊断工具 ({tool_name})，可能存在循环，尝试中断\n")
        if tool_name not in self.completed_steps:
            self.completed_steps.append(tool_name)
            self.context["completed_steps"] = self.completed_steps

        if self.current_state == AgentState.SELF_HEALING:
            target_state = AgentState.WEB_TESTING
        elif self.current_state == AgentState.CODE_CONSTRUCTION:
            target_state = AgentState.WEB_TESTING
        elif self.current_state == AgentState.WEB_TESTING:
            target_state = AgentState.SELF_HEALING
        else:
            target_state = AgentState.WEB_TESTING

        self.emit(
            EventKind.CIRCUIT_BREAK,
            {"kind": "repeat_tool", "tool": tool_name, "count": self.repeat_count},
        )
        self.transition(
            target_state,
            {**self.context, "force_proceed": True, "repeat_tool": tool_name},
            reason="repeat_tool",
        )
        self.context = {**self.context, "force_proceed": True, "repeat_tool": tool_name}
        _w(f"📌 强制推进状态机: {self.current_state} → {target_state}\n")
        self.repeat_count = 0
        return CONTINUE

    # ==================================================================
    # 收尾
    # ==================================================================
    def _finish(self) -> None:
        from state_machine import AgentState

        if self.iteration >= self.max_iterations:
            last_test_report = self.context.get("test_report", {})
            if last_test_report.get("status") == "pass":
                _w(f"✅ 任务 [{self.task_id}] 最后一轮测试通过，视为成功交付！\n")
                self.transition(
                    AgentState.DELIVERY_COMPLETED, self.context, reason="max_iter_but_passed"
                )
                self.emit(
                    EventKind.TASK_FINISHED, {"verdict": "SUCCESS", "iterations": self.iteration}
                )
            else:
                _w(f"⚠️ 达到最大迭代次数 ({self.max_iterations})，测试未通过，转交人工介入。\n")
                failure_reason = f"达到最大迭代次数 ({self.max_iterations})，测试未通过。"
                last_build = self.context.get("last_build_result", {})
                if last_build.get("success") is False:
                    failure_reason += (
                        f"\n最后一次构建错误摘要：{last_build.get('stderr', '')[:500]}"
                    )
                self.context["failure_reason"] = failure_reason
                self.transition(
                    AgentState.HUMAN_INTERRUPT,
                    {**self.context, "reason": failure_reason},
                    reason="max_iterations",
                )
                self.emit(
                    EventKind.HUMAN_INTERRUPT,
                    {"reason": failure_reason, "iterations": self.iteration},
                )

        report = render_report(
            task_id=self.task_id,
            context=self.context,
            final_state=None,
            state_machine=self.state_machine,
        )
        _w(report)
        self._record_telemetry()
        self._settle_duels()
        self._evolve_skills()
        self._backfill_harness()

    def _record_telemetry(self) -> None:
        """归档本次轨迹，成功和失败都写。

        失败轨迹是 DPO 的负样本，不写等于把最有价值的一半数据扔掉；
        旧实现只在 ``_stage_delivery_completed`` 里写，失败任务永远不留档。
        """
        try:
            events = (
                self.event_store.replay(self.task_id) if self.event_store is not None else []
            )
            succeeded = any(
                e.get("kind") == EventKind.TASK_FINISHED
                and str((e.get("payload") or {}).get("verdict", "")).upper() == "SUCCESS"
                for e in events
            )

            # 只有最后一步是「让测试通过的那一步」，前面都是中间尝试。
            # 全标 passed 会让 miner 把失败的中间态也当成有效修复。
            if succeeded and self.telemetry_steps:
                for step in self.telemetry_steps[:-1]:
                    step["passed"] = False
                self.telemetry_steps[-1]["passed"] = True

            path = self.telemetry_collector.record_task_session(
                task_id=self.task_id,
                project_name=os.path.basename(
                    str(self.context.get("project_path") or "unnamed")
                ),
                language=self.adapter.name,
                task_description=self.task_description,
                is_create_mode=self.is_create_mode,
                steps=self.telemetry_steps,
                final_verdict="SUCCESS" if succeeded else "FAILED",
            )
            _w(
                f"📊 [Telemetry] 轨迹已归档: {path}"
                f"（{len(self.telemetry_steps)} 步 / {'成功' if succeeded else '未闭环'}）\n"
            )
        except Exception as exc:  # noqa: BLE001
            _w(f"📊 [Telemetry] 轨迹归档失败（不影响交付）: {exc}\n")

    def _settle_duels(self) -> None:
        """给本轮命中过快车道的技能记一局胜负。

        没有榜就没有选择压力：技能只会越攒越多，错的也永远不下架。

        判定口径：只有「收尾那一步、且整任务最终 SUCCESS」才算赢，
        其余一律记负。这里不复用 ``_record_telemetry`` 回填的 ``passed``——
        那条路径可能因为归档异常没跑到，胜负不能依赖别人写过的内存字段。
        """
        fast_steps = [
            (idx, step)
            for idx, step in enumerate(self.telemetry_steps)
            if step.get("via") == "rsi_fast_path" and step.get("skill_id")
        ]
        if not fast_steps:
            return

        events = (
            self.event_store.replay(self.task_id) if self.event_store is not None else []
        )
        succeeded = any(
            e.get("kind") == EventKind.TASK_FINISHED
            and str((e.get("payload") or {}).get("verdict", "")).upper() == "SUCCESS"
            for e in events
        )
        last_idx = len(self.telemetry_steps) - 1

        for idx, step in fast_steps:
            skill_id = step["skill_id"]
            signature = step.get("signature") or TrajectoryMiner.extract_error_signature(
                step.get("error_input", "")
            )
            inputs_hash = hashlib.md5(
                f"{step.get('error_input', '')}{step.get('source_slice', '')}".encode(
                    "utf-8"
                )
            ).hexdigest()[:12]
            won = succeeded and idx == last_idx
            try:
                if won:
                    self.skill_registry.record_duel(
                        signature,
                        winner_id=skill_id,
                        loser_id="",
                        winner_kind="incumbent",
                        inputs_hash=inputs_hash,
                        note="快车道命中后验证通过",
                    )
                    _w(f"⚖️ [RSI] 技能 {skill_id} 记一胜\n")
                else:
                    record = self.skill_registry.record_loss(
                        signature,
                        skill_id,
                        inputs_hash=inputs_hash,
                        note="快车道命中但最终未通过",
                    )
                    if record is not None and record.evicted:
                        _w(f"⚖️ [RSI] 技能 {skill_id} 连败达阈值，已淘汰并下架\n")
            except Exception as exc:  # noqa: BLE001
                _w(f"⚖️ [RSI] 对决记账失败（不影响交付）: {exc}\n")

    def _evolve_skills(self) -> None:
        """从成功轨迹里挖可复用的修复宏。

        ``min_frequency=2``：只出现一次的是偶然，不是模式。
        旧实现用 1，且异常被裸 ``pass`` 吞掉，挖失败也看不出原因。
        合成被拒也要打原因——"学不到"和"坏了但没人发现"必须能分开。
        """
        try:
            evicted = (
                self.skill_registry.state.evicted_trajectories()
                if hasattr(self.skill_registry, "state")
                else set()
            )
            patterns = self.skill_miner.mine_successful_patterns(
                min_frequency=2, evicted_trajectories=evicted
            )
            for pattern in patterns:
                path = self.skill_synthesizer.synthesize_skill(pattern)
                if path is None:
                    reason = getattr(self.skill_synthesizer, "last_reject_reason", "")
                    _w(f"🌱 [RSI] 跳过合成 {pattern.pattern_id}: {reason or '未知原因'}\n")
                    self.emit(
                        "skill_rejected",
                        {"pattern_id": pattern.pattern_id, "reason": reason},
                    )
            reloaded = self.skill_registry.reload_skills()
            blocked = getattr(self.skill_registry, "promotion_blocked", []) or []
            for item in blocked:
                _w(
                    f"🛑 [RSI] 晋升被拒（快照没建出来）: "
                    f"{item.get('from')} -> {item.get('to')}\n"
                )
            if blocked:
                self.emit(
                    "skill_promotion_blocked",
                    {"count": len(blocked), "items": blocked},
                )
            if reloaded > 0:
                _w(f"🌱 [RSI-Evolution] 当前挂载技能数: {reloaded}\n")
                self.emit("skill_reload", {"count": reloaded})
        except Exception as exc:  # noqa: BLE001
            _w(f"🌱 [RSI-Evolution] 技能挖掘失败（不影响交付）: {exc}\n")

    def _backfill_harness(self) -> None:
        """把事件流沉淀进唯一一份 HARNESS.md。

        优先走跨任务重建：口径是「N 个不同任务里复现」，同一任务重跑不会虚增，
        重复调用结果完全一致（幂等）。事件流拿不到时回落到单任务增量，
        保证本轮至少留痕。
        """
        project_path = self.context.get("project_path")
        if not project_path:
            return
        try:
            events = (
                self.event_store.replay(self.task_id) if self.event_store is not None else []
            )
            verdict = "SUCCESS" if any(
                e.get("kind") == EventKind.TASK_FINISHED
                and str((e.get("payload") or {}).get("verdict", "")).upper() == "SUCCESS"
                for e in events
            ) else "INCOMPLETE"
            from runtime.lineage import HarnessLedger, write_harness_ledger

            res = None
            if self.event_store is not None and events:
                from runtime.curator import curate

                ledger = HarnessLedger(project_path)
                # 显式指定全局账本时统计所有项目；否则只统计本项目，避免跨项目串味
                scope = (
                    None
                    if os.environ.get("MAS_HARNESS_PATH", "").strip()
                    else project_path
                )
                try:
                    res = curate(self.event_store, ledger, project_path=scope)
                except Exception as exc:  # noqa: BLE001
                    _w(f"📐 [Harness] 跨任务聚合失败，回落单任务回填: {exc}\n")

            if res is None or not res.path:
                res = write_harness_ledger(
                    project_path,
                    events,
                    goal=self.task_description or self.context.get("description", ""),
                    verdict=verdict,
                    iterations=self.iteration,
                )

            if res.path and not res.path.startswith("<failed"):
                _w(
                    f"📐 [Harness] 团队规范已回填: {res.path}"
                    f"（入规范 {res.added} 条 / 待观察 {res.merged} 条 / 累计 {res.total_tasks} 个任务）\n"
                )
            elif res.path.startswith("<failed"):
                _w(f"📐 [Harness] 规范回填失败（不影响交付）: {res.path}\n")
        except Exception as exc:  # noqa: BLE001
            _w(f"📐 [Harness] 规范回填异常（不影响交付）: {exc}\n")


def render_report(
    *,
    task_id: str,
    context: dict[str, Any],
    final_state: str | None = None,
    state_machine: Any = None,
) -> str:
    """生成任务报告文本（纯函数，便于单测）。"""
    from state_machine import AgentState

    if final_state is None and state_machine is not None:
        task_data = state_machine.get_task_state(task_id) or {}
        final_state = task_data.get("current_state", "unknown")

    lines: list[str] = []
    lines.append("\n" + "=" * 50)
    lines.append("📋 MAS-Engine 任务报告")
    lines.append("=" * 50)
    lines.append(f"任务 ID        : {task_id}")
    lines.append(f"项目路径      : {context.get('project_path', '未指定')}")

    analysis_error = context.get("analysis_error", "")
    if analysis_error:
        lines.append(f"项目分析      : ❌ 失败 - {analysis_error}")
    else:
        lines.append("项目分析      : ✅ 成功")

    last_build = context.get("last_build_result", {})
    if last_build.get("success") is True:
        status = "✅ 成功"
    elif final_state == AgentState.HUMAN_INTERRUPT:
        status = "⚠️ 失败/中断"
    elif final_state == AgentState.DELIVERY_COMPLETED:
        status = "✅ 成功"
    else:
        status = "⏹️ 未完成/未知"
    lines.append(f"最终状态      : {status}")
    lines.append(f"构建命令      : {context.get('build_command', '未推理')}")

    if last_build:
        if last_build.get("success") is True:
            lines.append("构建结果      : ✅ 成功")
            stdout_preview = last_build.get("stdout", "").strip()
            if stdout_preview:
                lines.append(f"构建输出摘要  : {stdout_preview[:200]}")
        elif last_build.get("success") is False:
            lines.append(f"构建结果      : ❌ 失败 (退出码 {last_build.get('exit_code', '?')})")
            stderr_preview = last_build.get("stderr", "").strip()
            if stderr_preview:
                lines.append(f"错误摘要      : {stderr_preview[:200]}")
        else:
            lines.append("构建结果      : 未执行构建")
    else:
        if analysis_error:
            lines.append("构建结果      : ⚠️ 因项目分析失败，未执行构建")
        else:
            lines.append("构建结果      : 未执行构建")

    lines.append(f"构建重试次数  : {context.get('build_retry_count', 0)}")
    failure_reason = context.get("failure_reason", "")
    if failure_reason:
        lines.append(f"失败原因      : {failure_reason}")
    lines.append("=" * 50)
    return "\n".join(lines) + "\n"
