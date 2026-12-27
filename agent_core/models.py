import os

from langchain_core.messages import AIMessage, message_chunk_to_message
from langchain_openai import ChatOpenAI

from .events import Event


class UsageChatOpenAI(ChatOpenAI):
    """Normalize compatible endpoints which send cache hits outside prompt_tokens_details."""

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
    max_retries=2,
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
    total = None
    for chunk in model.stream(messages):
        total = chunk if total is None else total + chunk
        if chunk.text:
            emit(Event("text_delta", {"text": str(chunk.text)}))
    if total is None:
        raise ValueError("empty stream")
    reply = message_chunk_to_message(total)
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
