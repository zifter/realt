"""Простая статистика без внешних библиотек. Все функции чистые и не зависят от порядка входа."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

# Меньше MIN_N наблюдений — медиану не показываем; крайние 10 % и 90 % честны только с MIN_TAILS.
MIN_N = 8
MIN_TAILS = 20


def quantile(values: Iterable[float], q: float) -> float | None:
    """Квантиль с линейной интерполяцией между соседними значениями."""
    data = sorted(values)
    if not data:
        return None
    place = (len(data) - 1) * q
    low = int(place)
    high = min(low + 1, len(data) - 1)
    return data[low] + (data[high] - data[low]) * (place - low)


def median(values: Iterable[float]) -> float | None:
    return quantile(values, 0.5)


def weighted_quantile(pairs: Sequence[tuple[float, float]], q: float) -> float:
    """Квантиль с весами: пары (значение, вес). Интерполяция по серединам накопленных весов."""
    data = sorted(pairs)
    total = sum(w for _, w in data)
    if not data or total <= 0:
        raise ValueError("нужны значения с положительными весами")
    target, passed = q * total, 0.0
    previous: tuple[float, float] | None = None
    for value, weight in data:
        middle = passed + weight / 2
        if middle >= target:
            if previous is None:
                return value
            before, at = previous
            return before + (value - before) * (target - at) / (middle - at)
        previous = (value, middle)
        passed += weight
    return data[-1][0]


def spread(values: Iterable[float], digits: int = 0) -> dict[str, float | int | None]:
    """Квантили среза по контракту. Число без достаточной выборки — null, а n остаётся."""
    data = list(values)
    n = len(data)

    def cut(q: float, need: int) -> float | int | None:
        value = quantile(data, q) if n >= need else None
        if value is None:
            return None
        return round(value) if digits == 0 else round(value, digits)

    return {
        "n": n,
        "p10": cut(0.10, MIN_TAILS),
        "p25": cut(0.25, MIN_N),
        "median": cut(0.50, MIN_N),
        "p75": cut(0.75, MIN_N),
        "p90": cut(0.90, MIN_TAILS),
    }


def solve(matrix: list[list[float]], right: list[float]) -> list[float]:
    """Решение линейной системы методом Гаусса с выбором главного элемента."""
    size = len(right)
    rows = [[*line, value] for line, value in zip(matrix, right, strict=True)]
    for col in range(size):
        pivot = max(range(col, size), key=lambda r: abs(rows[r][col]))
        if abs(rows[pivot][col]) < 1e-12:
            raise ValueError("вырожденная система")
        rows[col], rows[pivot] = rows[pivot], rows[col]
        head = rows[col]
        for line in rows[col + 1 :]:
            factor = line[col] / head[col]
            if factor:
                for k in range(col, size + 1):
                    line[k] -= factor * head[k]
    result = [0.0] * size
    for row in reversed(range(size)):
        tail = sum(rows[row][k] * result[k] for k in range(row + 1, size))
        result[row] = (rows[row][size] - tail) / rows[row][row]
    return result
