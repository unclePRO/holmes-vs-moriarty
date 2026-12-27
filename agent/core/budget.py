"""Hard limits for one investigation, read from the environment."""
import os
from time import monotonic


def _limit(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, "") or default)
    except ValueError:
        return default
    return value if value > 0 else default


class Budget:
    """Stops new tool and model calls once a limit is reached; the diagnosis uses what was collected."""

    def __init__(self, used: int = 0):
        self.max_calls = _limit("MAX_TOOL_CALLS", 12)
        self.max_seconds = _limit("MAX_SECONDS_PER_INCIDENT", 900)
        self.max_tokens = _limit("MAX_TOKENS_PER_INCIDENT", 60_000)
        self.calls = used
        self.started = monotonic()
        self.stopped = None
        self.model_calls = 0
        self.model_turns = 0
        self.model_retries = 0
        self.reserved_tokens = 0

    def allow_call(self) -> bool:
        if self.calls >= self.max_calls:
            self.stopped = f"Reached the {self.max_calls}-call limit."
        elif monotonic() - self.started >= self.max_seconds:
            self.stopped = f"Reached the {self.max_seconds}-second limit."
        else:
            self.calls += 1
            return True
        return False

    def allow_model(self, tokens: int) -> bool:
        if tokens >= self.max_tokens:
            self.stopped = f"Reached the {self.max_tokens}-token limit."
        elif monotonic() - self.started >= self.max_seconds:
            self.stopped = f"Reached the {self.max_seconds}-second limit."
        else:
            return True
        return False

    def model_capacity(self, tokens: int, text: str, *, retry=False, deadline=None, output_limit=256, max_turns=1) -> tuple[int, int] | None:
        """Reserve output within a conservative UTF-8 request allowance and the deadline."""
        if not self.allow_model(tokens):
            return None
        input_allowance = len(text.encode("utf-8")) + 256
        accounted = max(tokens, self.reserved_tokens)
        remaining = self.max_tokens - accounted - input_allowance
        seconds = self.max_seconds - (monotonic() - self.started)
        if deadline is not None:
            seconds = min(seconds, deadline - monotonic())
        if retry and self.model_retries or not retry and self.model_turns >= max_turns:
            return None
        if remaining < 64 or seconds <= 0:
            self.stopped = "Insufficient remaining budget for another hosted evidence request."
            return None
        self.model_calls += 1
        self.model_retries += int(retry)
        self.model_turns += int(not retry)
        output = min(output_limit, remaining)
        self.reserved_tokens = accounted + input_allowance + output
        return output, max(1, min(20_000, int(seconds * 1000)))
