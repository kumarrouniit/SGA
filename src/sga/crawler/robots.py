"""Match robots rules against the path and query of a crawl URL."""

import re
from urllib.parse import quote, urlsplit

_UNRESERVED = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
_ESCAPE = re.compile(r"%([a-fA-F0-9]{2})")


def _normalize(value: str) -> str:
    def normalize_escape(match: re.Match) -> str:
        char = chr(int(match[1], 16))
        return char if char in _UNRESERVED else match[0].upper()

    return _ESCAPE.sub(normalize_escape, quote(value, safe="/:?#[]@!$&'()*+,;=%"))


def _matches(pattern: str, target: str) -> bool:
    anchored = pattern.endswith("$")
    first, *remaining = (
        pattern.removesuffix("$").split("*") if anchored else pattern.split("*")
    )
    if not target.startswith(first):
        return False
    if not remaining:
        return not anchored or target == first
    cursor = len(first)
    if anchored:
        suffix = remaining.pop()
        if not target.endswith(suffix):
            return False
        target = target[: len(target) - len(suffix)]
    for part in remaining:
        position = target.find(part, cursor)
        if position == -1:
            return False
        cursor = position + len(part)
    return cursor <= len(target)


class RobotsPolicy:
    def __init__(self, content: str = "") -> None:
        self.groups: list[tuple[list[str], list[tuple[str, bool]]]] = []
        agents: list[str] = []
        rules: list[tuple[str, bool]] = []
        for line in content.splitlines():
            name, _, value = line.partition("#")[0].partition(":")
            name, value = name.strip().lower(), value.strip()
            if name == "user-agent":
                if rules:
                    self.groups.append((agents, rules))
                    agents, rules = [], []
                # Google accepts a trailing wildcard or a version on its product token.
                # Do not treat Googlebot-News, Googlebot-Image or other bots as Googlebot.
                agent = value.lower()
                if re.fullmatch(r"googlebot(?:\*|/[0-9]+(?:\.[0-9]+)*)?", agent):
                    agent = "googlebot"
                agents.append(agent)
            elif agents and name in {"allow", "disallow"}:
                # Empty directives end the agent list without matching URLs.
                rules.append((_normalize(value), name == "allow"))
        if agents:
            self.groups.append((agents, rules))

    def can_fetch(self, user_agent: str, url: str) -> bool:
        product = user_agent.split()[0].split("/", 1)[0].lower()
        exact = [rules for agents, rules in self.groups if product in agents]
        applicable = exact or [rules for agents, rules in self.groups if "*" in agents]
        parsed = urlsplit(url)
        target = _normalize(
            (parsed.path or "/") + ("?" + parsed.query if parsed.query else "")
        )
        return max(
            (
                (len(_ESCAPE.sub("x", pattern.rstrip("$").replace("*", ""))), allow)
                for rules in applicable
                for pattern, allow in rules
                if pattern and _matches(pattern, target)
            ),
            default=(0, True),
        )[1]
