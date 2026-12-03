from dataclasses import dataclass, field


@dataclass
class Candidate:
    """A candidate value for a field with a heuristic score in [0, 1]."""

    value: str
    score: float
    source: str
    line_index: int = 0
    extra: dict = field(default_factory=dict)


@dataclass
class FieldResult:
    value: str | None = None
    confidence: float = 0.0
    source: str | None = None
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_candidate(cls, c: "Candidate | None") -> "FieldResult":
        if c is None:
            return cls()
        return cls(value=c.value, confidence=round(min(max(c.score, 0.0), 0.99), 3), source=c.source, extra=c.extra)


def clamp(x: float) -> float:
    return min(max(x, 0.0), 1.0)
