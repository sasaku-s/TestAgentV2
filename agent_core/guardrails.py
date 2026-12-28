import json
from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    input_tokens: int = 16000
    max_steps: int = 12
    max_calls: int = 24
    max_failures: int = 2
    seconds: float = 120
    keep_turns: int = 4
    summarize_after: int = 6000
    tool_chars: int = 6000

    def __post_init__(self):
        if self.input_tokens < 0 or any(
            v <= 0 for k, v in vars(self).items() if k != "input_tokens"
        ):
            raise ValueError("limits must be positive")


def signature(call):
    return json.dumps([call["name"], call["args"]], sort_keys=True, ensure_ascii=False)
