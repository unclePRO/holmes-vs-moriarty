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
