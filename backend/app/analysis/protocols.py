"""Non-streaming text generation protocols used by the analysis pipeline."""
import os
from urllib.parse import quote, urlsplit

BASES = {
    "chat": "https://api.openai.com/v1",
    "responses": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "ollama": "http://127.0.0.1:11434",
}
CREDENTIALS = {
    BASES["chat"]: "OPENAI_API_KEY",
    BASES["anthropic"]: "ANTHROPIC_API_KEY",
    BASES["gemini"]: "GEMINI_API_KEY",
    "https://api.deepseek.com": "DEEPSEEK_API_KEY",
    "https://dashscope.aliyuncs.com/compatible-mode/v1": "DASHSCOPE_API_KEY",
}
TASKS = ("classify", "translate", "summarize", "score", "brief")


def validate_base(base):
    if not isinstance(base, str) or not base or len(base) > 2048 or any(
        ch.isspace() or ord(ch) < 32 or ch in "\\?#" for ch in base
    ):
        raise ValueError("请输入不含查询参数的服务根地址")
    parts = urlsplit(base)
    if not parts.hostname or parts.username is not None or parts.password is not None:
        raise ValueError("服务地址不可包含凭据")
    local = parts.hostname in {"localhost", "127.0.0.1", "::1"}
    if parts.scheme != "https" and not (local and parts.scheme == "http"):
        raise ValueError("远程服务须使用 HTTPS，本机服务可使用 HTTP")
    _ = parts.port
    return base.rstrip("/")


def credentials(base):
    from ..config import settings

    base = base.rstrip("/")
    if base == settings.ai_base_url.rstrip("/") and settings.ai_api_key:
        return settings.ai_api_key
    variable = CREDENTIALS.get(base)
    return os.getenv(variable, "") if variable else ""


def local_service(base, protocol):
    return protocol in ("chat", "responses", "ollama") and urlsplit(base).hostname in {
        "127.0.0.1", "localhost", "::1"
    }


def request_parts(protocol, base, model, key, system, user, temperature, budget, json_output):
    base = base.rstrip("/")
    headers = {"Content-Type": "application/json"}
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    if protocol == "anthropic":
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
        return base + "/messages", headers, {
            "model": model, "system": system, "messages": messages[1:], "max_tokens": budget,
        }
    if protocol == "gemini":
        headers["x-goog-api-key"] = key
        generation = {"maxOutputTokens": budget, "temperature": temperature}
        if json_output:
            generation["responseMimeType"] = "application/json"
        path = quote(model.removeprefix("models/"), safe="")
        return base + "/models/" + path + ":generateContent", headers, {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": generation,
        }
    if key:
        headers["Authorization"] = "Bearer " + key
    if protocol == "ollama":
        payload = {"model": model, "messages": messages, "stream": False,
                   "options": {"num_predict": budget, "temperature": temperature}}
        if json_output:
            payload["format"] = "json"
        return base + "/api/chat", headers, payload
    if protocol == "responses":
        payload = {"model": model, "instructions": system, "input": user, "store": False,
                   "max_output_tokens": budget}
        if json_output:
            payload["text"] = {"format": {"type": "json_object"}}
        return base + "/responses", headers, payload
    if protocol != "chat":
        raise ValueError("未知模型协议")
    payload = {"model": model, "messages": messages}
    if model.startswith(("o1", "o3", "o4", "gpt-5")):
        payload["max_completion_tokens"] = budget
    else:
        payload.update(max_tokens=budget, temperature=temperature)
    if json_output:
        payload["response_format"] = {"type": "json_object"}
    return base + "/chat/completions", headers, payload


def response_parts(protocol, data):
    """Map native text and billable tokens into accounting fields."""
    usage = dict(data.get("usage") or {})
    if protocol == "anthropic":
        content = "".join(b["text"] for b in data.get("content", []) if b.get("type") == "text")
        usage.update(prompt_tokens=sum(usage.get(k, 0) or 0 for k in
                     ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")),
                     completion_tokens=usage.get("output_tokens"))
        return content, data.get("stop_reason"), usage
    if protocol == "responses":
        content = "".join(b["text"] for item in data.get("output", []) if item.get("type") == "message"
                          for b in item.get("content", []) if b.get("type") == "output_text")
        usage.update(prompt_tokens=usage.get("input_tokens"), completion_tokens=usage.get("output_tokens"),
                     completion_thinking_tokens=(usage.get("output_tokens_details") or {}).get("reasoning_tokens"))
        return content, data.get("status"), usage
    if protocol == "gemini":
        native = data.get("usageMetadata") or {}
        candidate = (data.get("candidates") or [{}])[0]
        content = "".join(p.get("text", "") for p in (candidate.get("content") or {}).get("parts", [])
                          if not p.get("thought"))
        return content, candidate.get("finishReason"), {
            "prompt_tokens": native.get("promptTokenCount"),
            "completion_tokens": (native.get("candidatesTokenCount") or 0) + (native.get("thoughtsTokenCount") or 0),
            "completion_thinking_tokens": native.get("thoughtsTokenCount"),
        }
    if protocol == "ollama":
        return (data.get("message") or {}).get("content", ""), data.get("done_reason"), {
            "prompt_tokens": data.get("prompt_eval_count"), "completion_tokens": data.get("eval_count"),
        }
    choice = (data.get("choices") or [{}])[0]
    return (choice.get("message") or {}).get("content") or "", choice.get("finish_reason"), usage
