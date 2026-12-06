from dataclasses import dataclass


@dataclass
class SegmentState:
    alpha: float
    beta: float


class BetaBernoulliModel:
    def __init__(self, segments=None, alpha0: float = 1.0, beta0: float = 1.0):
        if alpha0 <= 0 or beta0 <= 0:
            raise ValueError("априорные параметры должны быть положительными")
        self.alpha0 = float(alpha0)
        self.beta0 = float(beta0)
        self._state: dict[int, SegmentState] = {}
        if segments is not None:
            for g in segments:
                self._state[int(g)] = SegmentState(self.alpha0, self.beta0)

    def score(self, segment: int) -> float:
        st = self._state.get(int(segment))
        if st is None:
            return self.alpha0 / (self.alpha0 + self.beta0)
        return st.alpha / (st.alpha + st.beta)

    def update(self, segment: int, successes: int, failures: int) -> None:
        if successes < 0 or failures < 0:
            raise ValueError("счётчики не могут быть отрицательными")
        g = int(segment)
        st = self._state.get(g)
        if st is None:
            st = SegmentState(self.alpha0, self.beta0)
            self._state[g] = st
        st.alpha += successes
        st.beta += failures

    def update_counts(self, counts: dict[int, tuple[int, int]]) -> None:
        for g, (s, f) in counts.items():
            self.update(g, s, f)

    def counters(self) -> dict[int, tuple[int, int]]:
        out = {}
        for g, st in self._state.items():
            out[g] = (int(round(st.alpha - self.alpha0)),
                      int(round(st.beta - self.beta0)))
        return out

    def segments(self) -> list[int]:
        return sorted(self._state.keys())
