"""Find and mask sensitive data in text.

Pattern-based, so it is fast, local and explainable, but not complete: it can't recognise
names, addresses or free-form secrets. Numbers are checked with their real checksum
(Luhn, ISO 7064), which keeps false alarms low.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Callable

SECRET, IDENTITY, CONTACT = "secret", "identity", "contact"


def _luhn(match: str) -> bool:
    number = re.sub(r"\D", "", match)
    # Real prefixes and lengths only: one digit run in ten passes the checksum by chance.
    if not re.fullmatch(r"4(\d{12}|\d{15}|\d{18})|(5[1-5]|2[2-7])\d{14}|3[47]\d{13}|(6011|65\d\d|64[4-9]\d|62\d\d)\d{12}", number):
        return False
    digits = [int(c) for c in number]
    return sum(d if i % 2 == 0 else sum(divmod(2 * d, 10)) for i, d in enumerate(reversed(digits))) % 10 == 0


def _iban(match: str) -> bool:
    s = re.sub(r"\s", "", match)
    return 15 <= len(s) <= 34 and int("".join(str(int(c, 36)) for c in s[4:] + s[:4])) % 97 == 1


# (kind, group, pattern, extra check). Order matters: earlier kinds are masked first.
_DETECTORS: list[tuple[str, str, re.Pattern[str], Callable[[str], bool]]] = [
    ("private key", SECRET, re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S), bool),
    ("access token", SECRET, re.compile(
        r"\b(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{36,}|github_pat_\w{40,}|xox[abprs]-[\w-]{10,}|sk-[\w-]{20,}|gsk_\w{20,}"
        r"|AIza[\w-]{35}|prag_[\w-]{40,}|eyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{10,})"), bool),
    ("password", SECRET, re.compile(r"(?i)(?<=password)\s{0,2}[:=]\s{0,2}\S{6,}"), bool),
    ("bank account", IDENTITY, re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b"), _iban),
    ("card number", IDENTITY, re.compile(r"\b\d(?:[ -]?\d){12,18}\b"), _luhn),
    ("US social security number", IDENTITY, re.compile(r"\b(?!000|666|9)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"), bool),
    ("email address", CONTACT, re.compile(r"\b[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+\b"), bool),
    ("phone number", CONTACT, re.compile(r"(?<![\w+])\+\d(?:[ ().-]{0,2}\d){7,14}\b"), bool),
]
GROUPS = {kind: group for kind, group, _, _ in _DETECTORS}


def mask(text: str) -> tuple[str, Counter[str]]:
    """(text with each finding replaced by e.g. "[email address removed]", counts per kind)"""
    found: Counter[str] = Counter()
    for kind, _, pattern, valid in _DETECTORS:
        def replace(m: re.Match[str], kind=kind, valid=valid) -> str:
            if not valid(m[0]):
                return m[0]
            found[kind] += 1
            return (" " if kind == "password" else "") + f"[{kind} removed]"
        text = pattern.sub(replace, text)
    return text, found


def scan(text: str) -> dict[str, int]:
    return dict(mask(text)[1])
