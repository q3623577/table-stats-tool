from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import re
import unicodedata

from table_stats_tool.models import SpecMemoryEntry, SpecRulePack
from table_stats_tool.spec_rule_pack import apply_spec_rule_pack

CHINESE_NUMBER_CHARS = "零〇一二两三四五六七八九十百千万壹贰叁肆伍陆柒捌玖拾佰仟"
NUMBER_TOKEN_CHARS = set("0123456789" + CHINESE_NUMBER_CHARS)
WEAK_UNIT_MARKER = "*"


@dataclass
class SpecQuantityParseResult:
    raw_text: str
    normalized_text: str
    target_unit: str
    value: Decimal
    confidence: str
    method: str
    matched_fragments: list[str]
    rule_name: str | None = None

    @property
    def success(self) -> bool:
        return self.confidence != "none"


def build_spec_memory_key(normalized_text: str, target_unit: str) -> str:
    return f"{target_unit}::{normalized_text}"


def normalize_spec_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value or "")
    normalized = normalized.replace("×", WEAK_UNIT_MARKER)
    normalized = normalized.replace("x", WEAK_UNIT_MARKER)
    normalized = normalized.replace("X", WEAK_UNIT_MARKER)
    normalized = normalized.replace("／", "/")
    normalized = normalized.replace("、", "+")
    normalized = normalized.replace("，", "+")
    normalized = normalized.replace(",", "+")
    normalized = normalized.replace("；", "+")
    normalized = normalized.replace(";", "+")
    normalized = re.sub(r"\s+", "", normalized)
    return normalized


def parse_spec_quantity(
    value: object,
    target_unit: str,
    memory_entry: SpecMemoryEntry | None = None,
    rule_pack: SpecRulePack | None = None,
) -> SpecQuantityParseResult:
    raw_text = "" if value is None else str(value)
    normalized_text = normalize_spec_text(raw_text)

    rule_pack_result = apply_spec_rule_pack(normalized_text, target_unit, rule_pack)
    if rule_pack_result is not None:
        return SpecQuantityParseResult(
            raw_text=raw_text,
            normalized_text=normalized_text,
            target_unit=target_unit,
            value=rule_pack_result["value"],
            confidence="high",
            method=rule_pack_result["method"],
            matched_fragments=rule_pack_result["matched_fragments"],
            rule_name=rule_pack_result["rule_name"],
        )

    if memory_entry is not None:
        return SpecQuantityParseResult(
            raw_text=raw_text,
            normalized_text=normalized_text,
            target_unit=target_unit,
            value=Decimal(str(memory_entry.resolved_value)),
            confidence="high",
            method="dictionary",
            matched_fragments=[normalized_text] if normalized_text else [],
            rule_name=None,
        )

    strong_matches = _collect_unit_matches(normalized_text, target_unit, weak=False)
    if len(strong_matches) > 1:
        return SpecQuantityParseResult(
            raw_text=raw_text,
            normalized_text=normalized_text,
            target_unit=target_unit,
            value=sum((match["value"] for match in strong_matches), Decimal("0")),
            confidence="high",
            method="unit_sum",
            matched_fragments=[match["fragment"] for match in strong_matches],
            rule_name=None,
        )

    if len(strong_matches) == 1:
        match = strong_matches[0]
        return SpecQuantityParseResult(
            raw_text=raw_text,
            normalized_text=normalized_text,
            target_unit=target_unit,
            value=match["value"],
            confidence="high",
            method="unit_single",
            matched_fragments=[match["fragment"]],
            rule_name=None,
        )

    weak_matches = _collect_unit_matches(normalized_text, target_unit, weak=True)
    if weak_matches:
        return SpecQuantityParseResult(
            raw_text=raw_text,
            normalized_text=normalized_text,
            target_unit=target_unit,
            value=sum((match["value"] for match in weak_matches), Decimal("0")),
            confidence="low",
            method="weak_unit",
            matched_fragments=[match["fragment"] for match in weak_matches],
            rule_name=None,
        )

    return SpecQuantityParseResult(
        raw_text=raw_text,
        normalized_text=normalized_text,
        target_unit=target_unit,
        value=Decimal("0"),
        confidence="none",
        method="unresolved",
        matched_fragments=[],
        rule_name=None,
    )


def _collect_unit_matches(text: str, target_unit: str, *, weak: bool) -> list[dict[str, Decimal | str]]:
    matches: list[dict[str, Decimal | str]] = []
    unit_pattern = re.escape(target_unit) + r"(?:装)?"
    if weak:
        pattern = re.compile(re.escape(WEAK_UNIT_MARKER) + unit_pattern)
    else:
        pattern = re.compile(unit_pattern)

    for unit_match in pattern.finditer(text):
        token_end = unit_match.start()
        if weak:
            token_end = unit_match.start()
        token_start = token_end
        while token_start > 0 and text[token_start - 1] in NUMBER_TOKEN_CHARS:
            token_start -= 1

        token = text[token_start:token_end]
        if not token:
            continue
        if not _is_valid_unit_token(text, token_start, token_end):
            continue

        parsed = _parse_number_token(token)
        if parsed is None or parsed < 0:
            continue

        fragment = text[token_start:unit_match.end()]
        matches.append({"value": parsed, "fragment": fragment})

    return matches


def _is_valid_unit_token(text: str, token_start: int, token_end: int) -> bool:
    if token_start > 0:
        prefix = text[token_start - 1]
        if prefix == ".":
            return False
        if prefix == "-" and token_start > 1 and text[token_start - 2] in NUMBER_TOKEN_CHARS:
            return False
        if prefix in NUMBER_TOKEN_CHARS:
            return False

    if token_start == token_end:
        return False

    return True


def _parse_number_token(token: str) -> Decimal | None:
    if re.fullmatch(r"\d+", token):
        return Decimal(token)
    return _parse_chinese_number(token)


def _parse_chinese_number(token: str) -> Decimal | None:
    if not token:
        return None

    digits = {
        "零": 0,
        "〇": 0,
        "一": 1,
        "壹": 1,
        "二": 2,
        "两": 2,
        "贰": 2,
        "三": 3,
        "叁": 3,
        "四": 4,
        "肆": 4,
        "五": 5,
        "伍": 5,
        "六": 6,
        "陆": 6,
        "七": 7,
        "柒": 7,
        "八": 8,
        "捌": 8,
        "九": 9,
        "玖": 9,
    }
    units = {
        "十": 10,
        "拾": 10,
        "百": 100,
        "佰": 100,
        "千": 1000,
        "仟": 1000,
        "万": 10000,
    }

    total = 0
    section = 0
    number = 0
    seen = False

    for char in token:
        if char in digits:
            number = digits[char]
            seen = True
            continue
        if char not in units:
            return None

        seen = True
        unit = units[char]
        if unit == 10000:
            section = (section + number) or 1
            total += section * unit
            section = 0
            number = 0
            continue

        if number == 0:
            number = 1
        section += number * unit
        number = 0

    if not seen:
        return None

    return Decimal(total + section + number)
