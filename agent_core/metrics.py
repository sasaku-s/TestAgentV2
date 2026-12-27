"""Aggregate main-model usage. Unknown fields stay null rather than fabricated zeros."""


def measure(reply, elapsed):
    usage = reply.usage_metadata or {}
    raw = reply.response_metadata.get("token_usage") or {}
    cached = (usage.get("input_token_details") or {}).get("cache_read")
    if cached is None:
        cached = raw.get(
            "prompt_cache_hit_tokens",
            (raw.get("prompt_tokens_details") or {}).get("cached_tokens"),
        )
    return {
        "input": usage.get("input_tokens", raw.get("prompt_tokens")),
        "output": usage.get("output_tokens", raw.get("completion_tokens")),
        "cached": cached,
        "model_ms": round(elapsed * 1000),
    }


def totals(messages, elapsed):
    parts = [
        m.response_metadata["measurement"]
        for m in messages
        if "measurement" in m.response_metadata
    ]

    def total(key):
        if parts and all(isinstance(p.get(key), int) for p in parts):
            return sum(p[key] for p in parts)

    return dict(
        input=total("input"),
        output=total("output"),
        cached=total("cached"),
        model_ms=total("model_ms"),
        elapsed_ms=round(elapsed * 1000),
        requests=len(parts),
    )
