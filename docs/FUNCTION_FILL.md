# 函数级填充（scaffold + fill）

## 为什么

2026-12-13 实测，DeepSeek-Coder-6.7B + 5 LoRA，同一批 5 个函数：

| 方式 | 预算 | 通过 |
|---|---|---|
| 一次写整文件（5 函数） | 768 token | 0/5（整体不可执行） |
| 一次写整文件 | 1200 token | 0/5（仍截断） |
| 单函数 + 原始提示词 | 350 token | 2/5 |
| 单函数 + 禁 docstring/doctest | 500 token | 4/5 |
| 单函数 + 禁 docstring + 约束写成可执行步骤 | 800 token | **5/5** |

结论：瓶颈不是语法或逻辑能力，是**输出纪律**和**规格精度**。

## 用法

```python
from kernel.fill import FunctionFiller, FunctionSpec

specs = [
    FunctionSpec(
        name="next_id",
        signature="def next_id(tasks: list[dict]) -> int:",
        doc="返回下一个可用 id：空列表返回 1，否则最大 id + 1。",
        constraints="不修改入参。",
        test="assert next_id([]) == 1",          # 确定性验收
    ),
]

filler = FunctionFiller(generate, max_attempts=3, max_tokens=800, context=CONTEXT)
report = filler.fill(specs, header="import json\nimport os")
print(report.summary(), report.code)   # "5/5" + 可直接落盘的文件内容
```

`generate(system, user, max_tokens) -> str`，接 `LocalLLMProvider.generate_response` 即可。

## 三条硬保证

1. **只取目标函数**：`extract_function` 用 AST 按名字取片段，模型多给的函数、解释、截断产物全部丢弃。
2. **独立进程验收**：每个候选写进临时脚本，`spec.test` 作为断言跑一遍，退出码非 0 即拒绝。
3. **未验证不落盘**：重采耗尽仍不通过，文件里保留 `raise NotImplementedError` 骨架，绝不写入没验过的代码。

## 两个必须知道的坑

**截断要换指令，不能原样重试。** 截断是「太长」，同一 prompt 重采只会得到同样的长文。
`fill` 会把反馈替换成「禁止 docstring、函数体 8 行以内」，实测才能翻盘。

**约束要写成步骤，不能只写意图。**
`complete` 失败两次，模型把全部任务置 `done=True` 且不抛 `KeyError`。
把约束改成「先 `[dict(t) for t in tasks]` 再改；找不到 `raise KeyError(task_id)`」后一次通过。
同理 `save_tasks` 的「原子写」要写成「先写 `.tmp` 再 `os.replace`」。

## 现状与下一步

当前需要人工给 `FunctionSpec`（签名 + 语义 + 约束 + 断言）。要全自动，得把 architect 的输出
从「文件列表」升级成「函数级规划」（每个文件下的函数签名与验收点），否则骨架和断言都无处来。

在升级之前，这条路的真实成本是：**规格质量决定通过率**，而规格目前是人写的。
这也印证了 plan_v1 第二条：能写成确定性规则的部分，不要交给模型。
