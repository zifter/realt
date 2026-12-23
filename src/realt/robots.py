"""robots.txt по RFC 9309: группы, `*` и `$`, побеждает самое длинное правило.

Стандартный urllib.robotparser подстановочные знаки не понимает, а они есть у Bazaraki и Realting.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit


def _pattern(path: str) -> re.Pattern[str]:
    anchored = path.endswith("$")
    body = ".*".join(re.escape(part) for part in path.removesuffix("$").split("*"))
    return re.compile(body + ("$" if anchored else ""))


@dataclass
class _Group:
    agents: list[str] = field(default_factory=list)
    rules: list[tuple[int, bool, re.Pattern[str]]] = field(default_factory=list)
    delay: float | None = None


class Robots:
    def __init__(self, text: str, agent: str) -> None:
        token = agent.split("/", 1)[0].lower()
        groups: list[_Group] = []
        current: _Group | None = None
        in_agents = False
        for line in text.splitlines():
            name, sep, value = line.split("#", 1)[0].partition(":")
            if not sep:
                continue
            name, value = name.strip().lower(), value.strip()
            if name == "user-agent":
                if current is None or not in_agents:
                    current = _Group()
                    groups.append(current)
                current.agents.append(value.lower())
                in_agents = True
                continue
            in_agents = False
            if current is None:
                continue
            if name in ("allow", "disallow") and value:
                current.rules.append((len(value), name == "allow", _pattern(value)))
            elif name == "crawl-delay":
                try:
                    current.delay = float(value)
                except ValueError:
                    continue
        exact = [g for g in groups if any(a != "*" and a and a in token for a in g.agents)]
        chosen = exact or [g for g in groups if "*" in g.agents]
        self.rules = [rule for group in chosen for rule in group.rules]
        delays = [g.delay for g in chosen if g.delay is not None]
        self.delay = max(delays) if delays else None

    def allows(self, url: str) -> bool:
        parts = urlsplit(url)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        hits = [(length, allow) for length, allow, pattern in self.rules if pattern.match(path)]
        # При равной длине побеждает allow.
        return max(hits)[1] if hits else True
