"""Deterministic random numbers: a bit-exact port of the game's ``mulberry32``.

Seeding this generator with the same value as the game reproduces the game's draws, which
is what the parity tests rely on.
"""
from __future__ import annotations

from typing import Sequence, TypeVar

T = TypeVar("T")
_M32 = 0xFFFFFFFF


def _i32(x: int) -> int:
    x &= _M32
    return x - 0x100000000 if x & 0x80000000 else x


def _imul(a: int, b: int) -> int:
    return _i32((a & _M32) * (b & _M32))


class Mulberry32:
    """``Mulberry32(seed)()`` returns floats in [0, 1), identical to the JavaScript version."""

    __slots__ = ("a",)

    def __init__(self, seed: int) -> None:
        self.a = _i32(int(seed))

    def __call__(self) -> float:
        a = _i32(self.a + 0x6D2B79F5)
        self.a = a
        t = _imul(a ^ ((a & _M32) >> 15), 1 | a)
        t = _i32(_i32(t + _imul(t ^ ((t & _M32) >> 7), 61 | t)) ^ t)
        return ((t ^ ((t & _M32) >> 14)) & _M32) / 4294967296.0


class Rng:
    """Convenience wrapper with the game's helpers (``rnd``, ``rndr``, ``rndi``, ``pick``)."""

    __slots__ = ("_g", "draws")

    def __init__(self, seed: int = 0x2545F491) -> None:
        self._g = Mulberry32(seed)
        self.draws = 0

    def rnd(self) -> float:
        self.draws += 1
        return self._g()

    __call__ = rnd

    def rndr(self, a: float, b: float) -> float:
        return a + (b - a) * self.rnd()

    def rndi(self, a: int, b: int) -> int:
        import math
        return math.floor(a + (b - a + 1) * self.rnd())

    def pick(self, seq: Sequence[T]) -> T:
        import math
        return seq[math.floor(self.rnd() * len(seq))]

    def seed(self, s: int) -> None:
        self._g = Mulberry32(s)
        self.draws = 0


__all__ = ["Mulberry32", "Rng"]
