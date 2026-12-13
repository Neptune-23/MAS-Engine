"""服务层修完后的两项事实核验：标记是否真的被切掉、finish_reason 是否说真话。

直接打 OpenAI 兼容端点，不经过 provider，避免 TruncatedError 把结果吃掉。
"""

import json
import urllib.request

URL = "http://127.0.0.1:8000/v1/chat/completions"


def call(system, user, max_tokens=512):
    payload = {
        "model": "mas-fixer",
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.1,
        "max_tokens": max_tokens,
    }
    req = urllib.request.Request(
        URL,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        return json.loads(resp.read().decode())


SYS = "你是一个代码修复专家 Fixer。请修复 PYTHON 代码缺陷。"

# A：OOD 输入（从零构造代码）——改造前这条会带出 "### Instruction"
r = call(SYS, "请从零实现一个快速排序函数，直接给代码。")
content = r["choices"][0]["message"]["content"]
print("[A] finish_reason =", r["choices"][0]["finish_reason"])
print("[A] 含 ### 标记 :", "###" in content)
print("[A] 前 60 字符   :", repr(content[:60]))

# B：故意把 max_tokens 压到 24，逼它撞上限——改造前一定报 stop
r = call(SYS, "请从零实现一个完整的二叉搜索树，包含插入、删除、查找。", max_tokens=24)
print("[B] finish_reason =", r["choices"][0]["finish_reason"], "(截断就必须是 length)")
print("[B] content       :", repr(r["choices"][0]["message"]["content"][:60]))
