"""Optional local sample classification. No organization-specific defaults."""
from __future__ import annotations
from functools import lru_cache
import json
from dataclasses import dataclass
from datetime import date
import re
import unicodedata


@dataclass(frozen=True)
class SampleIdentity:
    kind: str  # experiment, production_a, production_b, external
    matched: str
    canonical: str
    model: str | None = None
    date: date | None = None
    year: int | None = None
    month: int | None = None
    reactor: int | None = None
    sequence: int | None = None
    repeat: int | None = None
    suffix: str = ""

    @property
    def repeated_test(self) -> bool:
        return self.repeat is not None



def read_rules(path):
    if path.stat().st_size > 65536:
        raise ValueError("编号规则文件过大")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or not data.get("patterns"):
        raise ValueError("无效的编号规则文件")
    patterns = []
    for kind, pattern in data["patterns"]:
        if kind not in ("production_a", "production_b", "experiment", "external") or not isinstance(pattern, str):
            raise ValueError("不支持的编号规则")
        patterns.append((kind, re.compile(pattern, re.I)))
    result = {"patterns": patterns}
    for key in ("dated", "quick"):
        if key in data:
            pattern = re.compile(data[key])
            if pattern.groups != 3:
                raise ValueError("编号捕获字段数量不正确")
            result[key] = pattern
    return data, result


@lru_cache(maxsize=8)
def _rules(primary):
    from .company_profile import locations
    for path in locations():
        try:
            return read_rules(path.with_name('sample-rules.json'))[1]
        except (OSError, TypeError, ValueError, re.error, OverflowError):
            continue
    return {}


def local_rules():
    from .path_settings import config_path
    return _rules(config_path())


def save_rules(data):
    from .company_profile import save_local
    save_local('sample-rules.json', data)
    _rules.cache_clear()


def parse_identifier(value, rule):
    pattern = local_rules().get(rule)
    match = pattern.fullmatch(value) if pattern else None
    if not match:
        return None
    day, first, second = match.groups()
    try:
        return day, int(first or second)
    except (ValueError, TypeError):
        return None


def recognize_sample(text: str) -> SampleIdentity | None:
    text = unicodedata.normalize("NFKC", str(text)).strip()
    for kind, pattern in local_rules().get("patterns", ()):
        for match in pattern.finditer(text):
            fields = match.groupdict()
            matched = match.group()
            suffix = text[match.end():]
            try:
                if kind == "external":
                    return SampleIdentity(kind, matched, matched.upper(),
                                          model=matched.split("-", 1)[0].upper(), suffix=suffix)
                if kind == "experiment":
                    day = date.fromisoformat(fields["day"])
                    index = int(fields.get("reactor") or fields["compact"])
                    repeat = int(fields["repeat"].lstrip("-")) if fields.get("repeat") else None
                    if index <= 0 or repeat == 0:
                        continue
                    return SampleIdentity(kind, matched, f"{fields['day']}-{index}", date=day,
                                          year=day.year, month=day.month, reactor=index,
                                          repeat=repeat, suffix=suffix)
                if kind in ("production_a", "production_b"):
                    year, month = int(fields["year"]), int(fields["month"])
                    if year < 100:
                        year += 2000
                    serial = int(fields["sequence"])
                    if serial <= 0 or not 1 <= month <= 12:
                        continue
                    day = date(year, month, int(fields["day"])) if fields.get("day") else None
                    return SampleIdentity(kind, matched, matched.upper(), model=fields["model"].upper(),
                                          date=day, year=year, month=month, sequence=serial, suffix=suffix)
            except (ValueError, TypeError, KeyError, OverflowError):
                continue
    return None
