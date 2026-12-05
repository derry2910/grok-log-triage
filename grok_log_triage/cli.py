"""Command-line entry point."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .grok import DEFAULT_BASE_URL, DEFAULT_MODEL, GrokClient, GrokError, parse_json_payload
from .parser import Incident, parse_log, summarize
from .report import render

SYSTEM_PROMPT = """\
You are a debugging assistant for Unity game mods that are written in C#,
compiled against the game's own assemblies, and patched with Harmony.

The game ships a static mod scanner (ModScanner) and a sandboxed mod API
(ModHelper, ModHook, IMod). Common failure families:

- ModScanner rejects a package: bundled framework DLLs, or non-empty
  <Capabilities> asking for permissions the mod does not need.
- Harmony fails to apply a patch because the target method's signature changed
  after a game update.
- The mod API is called before it is ready (for example PlayerStore.Instance
  is null in IMod.Init because no save is loaded yet).

You will receive log incidents extracted by a parser: an exception type, its
message, stack frames, and a few lines of preceding context. Diagnose each one.

Rules:
- Ground every claim in the supplied frames or message. If the frames do not
  support a root cause, say so and set confidence to "low".
- Prefer "here is how to confirm this" over confident guessing.
- Never invent file paths, method names, or log lines that are not present.
- Keep root_cause to 2-3 sentences. Fix steps must be actionable, max 4.

Reply with JSON only, matching exactly:
{"diagnoses": [{"id": "i1", "category": "short-slug", "root_cause": "...",
"confidence": "high|medium|low", "fix": ["...", "..."],
"evidence": ["exact substring from the log"]}]}
One entry per incident id you were given, no extras.
"""


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def _build_user_prompt(incidents: list[Incident], context_text: str | None) -> str:
    payload = {
        "incident_count": len(incidents),
        "incidents": [incident.as_dict(i) for i, incident in enumerate(incidents, start=1)],
    }
    parts = [json.dumps(payload, ensure_ascii=False, indent=2)]
    if context_text:
        trimmed = context_text.strip()
        if len(trimmed) > 6000:
            trimmed = trimmed[:6000] + "\n... (truncated)"
        parts.append(
            "Project notes supplied by the maintainer, for grounding only -- "
            "do not treat them as log evidence:\n" + trimmed
        )
    return "\n\n".join(parts)


def _parse_headers(pairs: list[str] | None) -> dict[str, str]:
    headers: dict[str, str] = {}
    for raw in pairs or []:
        if ":" not in raw:
            raise SystemExit(f"bad --header (want 'Name: Value'): {raw}")
        name, value = raw.split(":", 1)
        headers[name.strip()] = value.strip()
    return headers


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="grok-log-triage",
        description="Extract failures from a Unity/mod log and have Grok diagnose each one.",
    )
    parser.add_argument("log", type=Path, nargs="?", help="path to Player.log (or any text log)")
    parser.add_argument("-o", "--out", type=Path, help="write the markdown report here")
    parser.add_argument("--json", type=Path, help="also write the raw structure + diagnoses as JSON")
    parser.add_argument(
        "--context",
        type=Path,
        help="project notes (e.g. DEV_NOTES.md) passed to the model as grounding",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"model id (default: {DEFAULT_MODEL})")
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help="OpenAI-compatible endpoint (default: %(default)s); "
        "a gateway URL ending in /v1 is accepted too",
    )
    parser.add_argument(
        "--probe",
        action="store_true",
        help="list the models available at --base-url, then exit",
    )
    parser.add_argument(
        "--header",
        action="append",
        metavar="NAME:VALUE",
        help="extra request header, repeatable (e.g. 'x-api-key: sk-...')",
    )
    parser.add_argument("--api-key", help="xAI API key (default: $XAI_API_KEY)")
    parser.add_argument("--max-incidents", type=int, default=8, help="cap model input (default: 8)")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="skip the API and emit parser output with heuristics only",
    )
    parser.add_argument("--quiet", action="store_true", help="suppress the stderr progress line")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.probe:
        try:
            client = GrokClient(
                api_key=args.api_key,
                model=args.model,
                base_url=args.base_url,
                headers=_parse_headers(args.header),
            )
            for model_id in client.list_models():
                print(model_id)
        except GrokError as exc:
            print(f"probe failed: {exc}", file=sys.stderr)
            return 1
        return 0

    if args.log is None:
        print("error: a log path is required (or use --probe)", file=sys.stderr)
        return 2

    if not args.log.exists():
        print(f"error: no such file: {args.log}", file=sys.stderr)
        return 2

    lines = _read_text(args.log).splitlines()
    all_incidents = parse_log(lines)
    stats = summarize(all_incidents)

    if not all_incidents:
        print(f"no failures found in {args.log}", file=sys.stderr)
        return 2

    incidents = all_incidents[: max(1, args.max_incidents)]
    annotations: list[str] = []
    if len(all_incidents) > len(incidents):
        annotations.append(
            f"{len(all_incidents) - len(incidents)} further unique incidents omitted "
            f"(raise --max-incidents)"
        )


    diagnoses: dict[str, dict] = {}
    model_label = None
    usage_line = None

    if args.offline:
        if not args.quiet:
            print(f"{len(incidents)} incident(s) parsed; offline mode, no API call", file=sys.stderr)
    else:
        context_text = _read_text(args.context) if args.context else None
        try:
            client = GrokClient(
                api_key=args.api_key,
                model=args.model,
                base_url=args.base_url,
                headers=_parse_headers(args.header),
            )
            if not args.quiet:
                print(
                    f"{len(incidents)} incident(s) parsed; asking {args.model}...",
                    file=sys.stderr,
                )
            completion = client.complete(
                SYSTEM_PROMPT, _build_user_prompt(incidents, context_text)
            )
            payload = parse_json_payload(completion.text)
            for item in payload.get("diagnoses") or []:
                key = str(item.get("id", "")).strip()
                if key:
                    diagnoses[key] = item
            model_label = completion.model
            usage_line = (
                f"{completion.usage.prompt_tokens} prompt + "
                f"{completion.usage.completion_tokens} completion tokens · "
                f"{completion.latency_s:.1f}s"
            )
            missing = [f"i{i}" for i in range(1, len(incidents) + 1) if f"i{i}" not in diagnoses]
            if missing:
                annotations.append(f"model returned no diagnosis for: {', '.join(missing)}")
        except GrokError as exc:
            print(f"warning: {exc}", file=sys.stderr)
            annotations.append(f"model call failed ({exc}); falling back to heuristics")
            model_label = None

    markdown = render(
        incidents,
        source=str(args.log),
        model=model_label,
        usage_line=usage_line,
        diagnoses=diagnoses or None,
        annotations=annotations,
    )

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(markdown, encoding="utf-8")
        if not args.quiet:
            print(f"wrote {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(markdown)

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(
                {
                    "source": str(args.log),
                    "stats": stats,
                    "incidents": [i.as_dict(n) for n, i in enumerate(incidents, start=1)],
                    "diagnoses": diagnoses,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        if not args.quiet:
            print(f"wrote {args.json}", file=sys.stderr)

    return 0
