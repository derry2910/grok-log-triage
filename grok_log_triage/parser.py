"""Turn a raw Unity / mod-loader log into deduplicated, Grok-sized incidents.

The parser is deliberately dumb about semantics and strict about structure: it
only has to find exception blocks and their stack frames, because that is the
unit a model reasons about well.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

MAX_FRAMES = 24
CONTEXT_BEFORE = 3

_PREFIX_RE = re.compile(r"^\[[^\]]{1,48}\]\s*")
_EXC_RE = re.compile(r"^(?P<type>[A-Za-z_][\w.]*(?:Exception|Error))\s*:\s*(?P<msg>.*)$")
_SCANNER_RE = re.compile(r"\[ModScanner\][^\n]*?\b(?P<flag>FLAG_[A-Z0-9_]+)\b", re.IGNORECASE)
_ERROR_RE = re.compile(r"\b(?:ERROR|FATAL|FLAG_[A-Z0-9_]+)\b")
_LOCATION_RE = re.compile(r"\(at\s+(?P<loc>[^)]+)\)")
_METHOD_RE = re.compile(r"^[\w.<>`+]+(?:[.:][\w<>`+]+)+\s*\(")


@dataclass
class Incident:
    """One failure event, with its stack frames and a little leading context."""

    kind: str  # "exception" | "scanner" | "warning"
    type: str
    message: str
    line_no: int
    frames: list[str] = field(default_factory=list)
    context: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    occurrences: list[int] = field(default_factory=list)

    @property
    def signature(self) -> str:
        head = f"{self.type}: {_truncate(self.message, 100)}"
        return f"{head} @ {_short_frame(self.frames[0])}" if self.frames else head

    @property
    def fingerprint(self) -> str:
        raw = "|".join(
            [self.type, _truncate(self.message, 160)]
            + [_short_frame(f) for f in self.frames[:3]]
        )
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]

    def as_dict(self, index: int) -> dict:
        return {
            "id": f"i{index}",
            "kind": self.kind,
            "type": self.type,
            "message": self.message,
            "line": self.line_no,
            "occurrences": len(self.occurrences) or 1,
            "tags": self.tags,
            "frames": self.frames[:MAX_FRAMES],
            "context": self.context,
        }


def _truncate(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _short_frame(line: str) -> str:
    """`Namespace.Type:Method (args) (at Foo.cs:12)` -> `Namespace.Type:Method`."""
    text = _LOCATION_RE.sub("", line.strip())
    text = text.strip()
    if " " in text:
        text = text.split(" ")[0]
    return text.rstrip("()")


def _strip_prefix(line: str) -> str:
    return _PREFIX_RE.sub("", line).strip()


def _is_frame(line: str) -> bool:
    s = line.strip()
    if not s:
        return False
    if s.startswith(("at ", "(wrapper")):
        return True
    if "(at " in s:
        return True
    return bool(_METHOD_RE.match(s)) and "(" in s


def _classify(kind: str, type_name: str, message: str, frames: list[str]) -> list[str]:
    blob = f"{type_name} {message} {' '.join(frames)}".lower()
    tags: list[str] = []
    if "harmony" in blob or "patching exception" in blob:
        tags.append("harmony")
    if "modscanner" in blob or "flag_" in blob:
        tags.append("mod-scanner")
    if "modhelper" in blob or "modhook" in blob:
        tags.append("mod-api")
    if kind == "scanner":
        tags.append("mod-scanner")
    if not tags:
        tags.append("runtime")
    return sorted(set(tags))


def parse_log(lines: list[str]) -> list[Incident]:
    """Split a log into incidents. Never raises on malformed input."""
    raw: list[Incident] = []
    i = 0
    total = len(lines)

    while i < total:
        line = lines[i]
        stripped = _strip_prefix(line)

        scanner = _SCANNER_RE.search(line)
        if scanner:
            raw.append(
                Incident(
                    kind="scanner",
                    type=scanner.group("flag"),
                    message=stripped,
                    line_no=i + 1,
                    context=_context(lines, i),
                    tags=["mod-scanner"],
                )
            )
            i += 1
            continue

        match = _EXC_RE.match(stripped)
        if match:
            frames: list[str] = []
            j = i + 1
            while j < total and len(frames) < MAX_FRAMES:
                nxt = lines[j]
                if _is_frame(nxt):
                    frames.append(nxt.strip())
                    j += 1
                    continue
                if not nxt.strip():
                    break
                if _EXC_RE.match(_strip_prefix(nxt)) or _SCANNER_RE.search(nxt):
                    break
                j += 1
            type_name = match.group("type").split(".")[-1]
            raw.append(
                Incident(
                    kind="exception",
                    type=type_name,
                    message=match.group("msg").strip(),
                    line_no=i + 1,
                    frames=frames,
                    context=_context(lines, i),
                    tags=_classify("exception", type_name, match.group("msg"), frames),
                )
            )
            i = max(j, i + 1)
            continue

        if _ERROR_RE.search(line) and len(line.strip()) > 12:
            raw.append(
                Incident(
                    kind="warning",
                    type="Warning",
                    message=stripped,
                    line_no=i + 1,
                    context=_context(lines, i),
                    tags=["warning"],
                )
            )
        i += 1

    return _dedupe(raw)


def _context(lines: list[str], index: int) -> list[str]:
    start = max(0, index - CONTEXT_BEFORE)
    return [ln.strip() for ln in lines[start:index] if ln.strip()]


def _dedupe(incidents: list[Incident]) -> list[Incident]:
    """Collapse repeats of the same crash into one incident with occurrence lines."""
    unique: dict[str, Incident] = {}
    order: list[str] = []
    for incident in incidents:
        key = incident.fingerprint
        if key in unique:
            unique[key].occurrences.append(incident.line_no)
            continue
        incident.occurrences = [incident.line_no]
        unique[key] = incident
        order.append(key)
    return [unique[k] for k in order]


def summarize(incidents: list[Incident]) -> dict:
    by_tag: dict[str, int] = {}
    for incident in incidents:
        for tag in incident.tags:
            by_tag[tag] = by_tag.get(tag, 0) + 1
    return {
        "unique_incidents": len(incidents),
        "total_occurrences": sum(len(i.occurrences) for i in incidents),
        "by_tag": by_tag,
    }
