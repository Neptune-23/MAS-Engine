import json
import os
import re
import time
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from typing import Optional

from utils.token_budget import ContextBudget, estimate_tokens


class LLMProvider(ABC):
    @abstractmethod
    def generate_response(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        current_state: Optional[str] = None,
    ) -> str:
        pass


class DeepSeekProvider(LLMProvider):
    def __init__(self, api_key: str, model: str = "deepseek-coder"):
        try:
            from openai import OpenAI

            self.client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com/v1")
            self.model = model
        except ImportError:
            raise ImportError("请先安装 openai 库: pip install openai") from None

    def generate_response(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        current_state: Optional[str] = None,
    ) -> str:
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=temperature,
            )
            return response.choices[0].message.content or ""
        except Exception as e:
            raise RuntimeError(f"DeepSeek API 调用失败: {e}") from e


class OpenAIProvider(LLMProvider):
    def __init__(self, api_key: str, model: str = "gpt-4o"):
        try:
            from openai import OpenAI

            self.client = OpenAI(api_key=api_key)
            self.model = model
        except ImportError:
            raise ImportError("请先安装 openai 库: pip install openai") from None

    def generate_response(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        current_state: Optional[str] = None,
    ) -> str:
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=temperature,
            )
            return response.choices[0].message.content or ""
        except Exception as e:
            raise RuntimeError(f"OpenAI API 调用失败: {e}") from e


class TruncatedError(RuntimeError):
    """生成被 max_tokens 截断。

    产物必须丢弃：残缺代码继续往下跑会污染文件（历史事故根因）。
    继承 RuntimeError 以兼容 server.py 主循环既有的 except RuntimeError 兜底。
    """

    def __init__(self, message: str, metrics: Optional[dict] = None):
        self.metrics = metrics or {}
        super().__init__(message)


# 与服务端 mas_service.py ADAPTER_MAP 严格一致；服务端缺项会在 probe() 立刻暴露，
# 而不是像现在这样静默 fallback 到 mas-architect (mas_service.py:197)。
KNOWN_ROLES = {
    "mas-architect",
    "mas-developer",
    "mas-tester",
    "mas-fixer",
    "mas-auditor",
}


class LocalLLMProvider(LLMProvider):
    """本地 7B 多 LoRA 动态路由提供者 (标准 HTTP 直连: 8000 端口)"""

    STATE_MODEL_MAP = {
        "requirement_extraction": "mas-architect",
        "requirement_analysis": "mas-architect",
        "resource_loading": "mas-architect",
        "code_construction": "mas-developer",
        "web_testing": "mas-tester",
        "self_healing": "mas-fixer",
        "fix_apply": "mas-fixer",
        "delivery_completed": "mas-auditor",
    }

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000/v1",
        api_key: str = "none",
        default_model: str = "mas-developer",
        budget: Optional[ContextBudget] = None,
    ):
        raw_url = str(base_url).strip()
        url_match = re.search(r"https?://[0-9a-zA-Z\.\:\-_]+(?:\/[0-9a-zA-Z\.\:\-_]*)*", raw_url)
        if url_match:
            clean_url = url_match.group(0)
        else:
            clean_url = re.sub(r"[\[\]\(\)\s]", "", raw_url)
            if not clean_url.startswith("http://") and not clean_url.startswith("https://"):
                clean_url = f"http://{clean_url}"

        clean_url = clean_url.rstrip("/")
        if not clean_url.endswith("/v1"):
            clean_url = f"{clean_url}/v1"

        self.base_url = clean_url
        self.endpoint = f"{clean_url}/chat/completions"
        self.api_key = api_key
        self.default_model = default_model
        # 单一预算源：prompt 上限与输出预留都由 budget 导出，max_tokens 不许另行硬编码。
        # 默认 900/512 对应 RTX4060 Laptop 8G NF4 常驻的实测基线，换硬件改这里即可。
        self.budget = budget or ContextBudget()
        self.last_metrics: dict = {}

    def probe(self) -> dict:
        """探 /v1/models，返回 {"models": [...], "missing_adapters": [...]}。

        服务重启后 adapter 可能没挂全，而服务端对未知 model 会静默 fallback 到
        mas-architect——缺项必须在这里显式暴露，让 orchestrator 快速失败。
        """
        req = urllib.request.Request(
            f"{self.base_url}/models",
            headers={"Authorization": f"Bearer {self.api_key}"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"探测模型列表返回 HTTP {e.code} 错误: {err_body}") from e
        except Exception as e:
            raise RuntimeError(
                f"本地推理服务不可达（{self.base_url}/models）: {e}。"
                f"请先启动 mas_service，不要让生成请求 hang 到读超时"
            ) from e

        models = [m.get("id", "") for m in data.get("data", [])]
        missing = sorted(KNOWN_ROLES - set(models))
        return {"models": models, "missing_adapters": missing}

    def generate_response(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        current_state: Optional[str] = None,
        top_p: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> str:
        target_model = self.default_model
        if current_state:
            state_key = str(current_state).lower()
            target_model = self.STATE_MODEL_MAP.get(state_key, self.default_model)

        # 预算闸在 HTTP 发出之前：超了直接拒发（fail-closed），
        # 估算走 utils.token_budget 的保守口径，全系统唯一一份账。
        self.budget.reserve(estimate_tokens(system_prompt) + estimate_tokens(user_prompt))

        # 单函数填充只需要一小段输出；默认仍用全局预算，避免出现第二个数字源
        out_limit = int(max_tokens) if max_tokens else self.budget.reserve_output_tokens
        payload = {
            "model": target_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": max(0.01, float(temperature)),
            "max_tokens": out_limit,
        }
        if top_p is not None:
            payload["top_p"] = float(top_p)

        req = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )

        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"本地模型返回 HTTP {e.code} 错误: {err_body}") from e
        except Exception as e:
            raise RuntimeError(f"本地模型推理服务请求失败: {e}") from e
        elapsed = time.perf_counter() - t0

        choice = data["choices"][0]
        usage = data.get("usage") or {}
        prompt_tokens = usage.get("prompt_tokens", 0)
        completion_tokens = usage.get("completion_tokens", 0)
        finish_reason = choice.get("finish_reason") or "stop"

        metrics = {
            "role": target_model,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "finish_reason": finish_reason,
            "elapsed_s": round(elapsed, 3),
            "speed_tok_s": round(completion_tokens / max(elapsed, 1e-6), 2),
            "truncated": finish_reason == "length",
        }
        self.last_metrics = metrics

        if finish_reason == "length":
            # 截断 = 失败，产物丢弃。曾经就是因为拿残缺代码继续改才污染了文件。
            # 重试只在调用方决定降级/换候选时才有意义，provider 不自动原地重跑。
            raise TruncatedError(
                f"[{target_model}] 生成被 max_tokens={payload['max_tokens']} 截断"
                f"（{completion_tokens} tok, {metrics['speed_tok_s']} tok/s），产物已丢弃",
                metrics=metrics,
            )

        return choice["message"]["content"] or ""


def get_llm_provider() -> LLMProvider:
    provider_type = os.getenv("LLM_PROVIDER", "local").lower()

    if provider_type == "local":
        base_url = os.getenv("LOCAL_LLM_URL", "http://127.0.0.1:8000/v1")
        default_model = os.getenv("LOCAL_LLM_MODEL", "mas-developer")
        return LocalLLMProvider(base_url=base_url, default_model=default_model)

    elif provider_type == "deepseek":
        api_key = os.getenv("DEEPSEEK_API_KEY")
        if not api_key:
            raise ValueError("未配置 DEEPSEEK_API_KEY")
        model = os.getenv("DEEPSEEK_MODEL", "deepseek-coder")
        return DeepSeekProvider(api_key=api_key, model=model)

    elif provider_type == "openai":
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise ValueError("未配置 OPENAI_API_KEY")
        model = os.getenv("OPENAI_MODEL", "gpt-4o")
        return OpenAIProvider(api_key=api_key, model=model)

    else:
        raise ValueError(f"未知的 LLM 提供者: {provider_type} (支持: local, deepseek, openai)")
