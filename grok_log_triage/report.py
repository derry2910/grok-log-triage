"""Markdown rendering, plus the offline heuristics used when no API key is set."""

from __future__ import annotations

from datetime import datetime, timezone

from .parser import Incident

# Offline hints: what a domain-aware human checks first for each tag.
# These are heuristics, not diagnoses -- the model is asked for the real thing.
HINTS: dict[str, tuple[str, list[str]]] = {
    "mod-scanner": (
        "The game's static mod scanner rejected the assembly.",
        [
            "Confirm `<Capabilities />` is still empty in manifest.xml.",
            "Check bin/ for game framework DLLs (0Harmony, Assembly-CSharp, UnityEngine.*).",
            "Every game reference needs `<Private>false</Private>` or it gets copied into the package.",
        ],
    ),
    "harmony": (
        "A Harmony patch could not be applied -- usually a changed target signature.",
        [
            "Compare the patched method's signature against the current Assembly-CSharp.",
            "Harmony patches against methods that got renamed or gained parameters fail on load.",
            "`PatchAll` failures surface as one exception per class, so fix the first one first.",
        ],
    ),
    "mod-api": (
        "The game's mod API was called at a point in its lifecycle where it is not ready.",
        [
            "`PlayerStore.Instance` does not exist before a save is loaded -- defer to ModHook events.",
            "Register tech-tree nodes / upgrades from OnGameLoaded*, never from IMod.Init.",
            "Check that every ModHook subscription is unbound in OnDisable.",
        ],
    ),
    "null-ref": (
        "A null reference, most often an order-of-initialisation problem rather than a logic bug.",
        [
            "Look at the first frame that is your own code, not a Unity or game frame.",
            "Check for singletons used before their owner was constructed.",
        ],
    ),
    "runtime": (
        "An unhandled exception in mod code.",
        ["Read the first frame inside your assembly; everything above it is usually noise."],
    ),
    "warning": (
        "A warning or explicit error line without a stack trace.",
        ["Grep the log for the surrounding context; Unity often logs the cause after the symptom."],
    ),
}


def hint_for(tags: list[str]) -> tuple[str, list[str]]:
    for tag in tags:
        if tag in HINTS:
            return HINTS[tag]
    return HINTS["runtime"]


def _cell(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def render(
    incidents: list[Incident],
    *,
    source: str,
    model: str | None = None,
    usage_line: str | None = None,
    diagnoses: dict[str, dict] | None = None,
    annotations: list[str] | None = None,
) -> str:
    """Build the markdown report. `diagnoses` maps incident id ("i1") to the model's answer."""
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    total = sum(len(i.occurrences) for i in incidents)

    out: list[str] = [
        "# Grok log triage",
        "",
        f"- **Source**: `{source}`",
        f"- **Generated**: {stamp}",
        f"- **Incidents**: {len(incidents)} unique / {total} occurrences",
    ]
    if model:
        out.append(f"- **Model**: `{model}`" + (f" · {usage_line}" if usage_line else ""))
    else:
        out.append("- **Model**: none (offline heuristic mode)")
    for note in annotations or []:
        out.append(f"- **Note**: {note}")
    out.append("")

    out.append("| # | Type | Count | First seen | Tags |")
    out.append("|---|---|---|---|---|")
    for index, incident in enumerate(incidents, start=1):
        out.append(
            f"| i{index} | {_cell(incident.type)} | {len(incident.occurrences)} "
            f"| line {incident.line_no} | {', '.join(incident.tags)} |"
        )
    out.append("")

    for index, incident in enumerate(incidents, start=1):
        key = f"i{index}"
        out.append(f"## {key} · {incident.type}")
        meta = [f"line {incident.line_no}", f"{len(incident.occurrences)}×", ", ".join(incident.tags)]
        out.append("")
        out.append(f"`{' · '.join(meta)}`")
        out.append("")
        if incident.message:
            out.append(f"> {_cell(incident.message)}")
            out.append("")

        out.append("<details><summary>Log excerpt</summary>")
        out.append("")
        out.append("```text")
        if incident.context:
            out.extend(incident.context)
        head = incident.message
        if not head.startswith(incident.type):
            head = f"{incident.type}: {head}".strip()
        out.append(head)
        out.extend(incident.frames[:12])
        if len(incident.frames) > 12:
            out.append(f"... {len(incident.frames) - 12} more frames")
        out.append("```")
        out.append("")
        out.append("</details>")
        out.append("")

        diagnosis = (diagnoses or {}).get(key)
        if diagnosis:
            out.extend(_render_diagnosis(diagnosis))
        else:
            summary, checks = hint_for(incident.tags)
            out.append(f"**Heuristic** — {summary}")
            out.append("")
            for check in checks:
                out.append(f"- {check}")
            out.append("")

    out.append("---")
    out.append("")
    out.append(
        "Generated by [grok-log-triage](https://github.com/) · "
        "diagnoses are model output, not ground truth — verify before shipping a fix."
    )
    out.append("")
    return "\n".join(out)


def _render_diagnosis(diagnosis: dict) -> list[str]:
    confidence = str(diagnosis.get("confidence", "?")).lower()
    category = diagnosis.get("category")
    lines = [f"**Diagnosis** — confidence `{confidence}`" + (f" · category `{category}`" if category else ""), ""]
    if diagnosis.get("root_cause"):
        lines.append(str(diagnosis["root_cause"]).strip())
        lines.append("")
    fixes = diagnosis.get("fix") or []
    if fixes:
        lines.append("Fix:")
        lines.append("")
        for step in fixes:
            lines.append(f"1. {str(step).strip()}")
        lines.append("")
    evidence = diagnosis.get("evidence") or []
    if evidence:
        lines.append("Evidence from the log:")
        lines.append("")
        for item in evidence:
            lines.append(f"- `{str(item).strip()}`")
        lines.append("")
    return lines
