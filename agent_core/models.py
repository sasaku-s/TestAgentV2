import os

from langchain_core.messages import AIMessage, message_chunk_to_message
from langchain_openai import ChatOpenAI

from .events import Event
from .retry import request


class UsageChatOpenAI(ChatOpenAI):
    # 辅助 invoke（摘要、记忆判断、补搜）也共享额度。主对话走 graph 的流式入口。
    def _generate(self, messages, *args, **kwargs):
        generate_once = super()._generate
        return request(
            lambda: generate_once(messages, *args, **kwargs),
            self.openai_api_base or "default",
            tokens=sum(len(str(m.content)) for m in messages) // 2,
        )

    def _convert_chunk_to_generation_chunk(self, chunk, *args, **kwargs):
        usage = chunk.get("usage") or {}
        details = usage.get("prompt_tokens_details") or {}
        if "prompt_cache_hit_tokens" in usage and "cached_tokens" not in details:
            chunk = {
                **chunk,
                "usage": {
                    **usage,
                    "prompt_tokens_details": {
                        **details,
                        "cached_tokens": usage["prompt_cache_hit_tokens"],
                    },
                },
            }
        return super()._convert_chunk_to_generation_chunk(chunk, *args, **kwargs)


def openai_model(
    model: str,
    *,
    base_url=None,
    api_key=None,
    timeout=45,
    max_retries=0,
    stream_usage=True,
):
    return UsageChatOpenAI(
        model=model,
        base_url=base_url,
        api_key=api_key or os.environ["OPENAI_API_KEY"],
        timeout=timeout,
        max_retries=max_retries,
        stream_usage=stream_usage,
        http_socket_options=(),
    )


def generate(model, messages, emit):
    # 兼容服务有时每个分片都附累计 usage；相加会把输入放大数百倍。
    # 只取最后一个携带统计的分片，正文和工具参数仍按原顺序拼接。
    usage = None
    total = None
    for chunk in model.stream(messages):
        if chunk.usage_metadata:
            usage = chunk.usage_metadata
            chunk = chunk.model_copy(update={"usage_metadata": None})
        total = chunk if total is None else total + chunk
        if chunk.text:
            emit(Event("text_delta", {"text": str(chunk.text)}))
    if total is None:
        raise ValueError("empty stream")
    reply = message_chunk_to_message(total)
    if usage:
        reply.usage_metadata = usage
    if isinstance(
        getattr(model, "bound", model), ChatOpenAI
    ) and not reply.response_metadata.get("finish_reason"):
        raise ValueError("missing completion marker")
    if (
        not isinstance(reply, AIMessage)
        or reply.invalid_tool_calls
        or reply.response_metadata.get("finish_reason") in ("length", "content_filter")
    ):
        raise ValueError("incomplete response")
    if not reply.tool_calls and not reply.text:
        raise ValueError("empty response")
    if reply.usage_metadata:
        emit(Event("usage", dict(reply.usage_metadata)))
    return reply
