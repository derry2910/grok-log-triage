"""Parser tests. Run with: python -m unittest discover -s tests"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from grok_log_triage.parser import parse_log, summarize  # noqa: E402

SAMPLE = ROOT / "examples" / "sample-player.log"


def load() -> list[str]:
    return SAMPLE.read_text(encoding="utf-8").splitlines()


class ParseSampleLog(unittest.TestCase):
    def setUp(self) -> None:
        self.incidents = parse_log(load())

    def test_finds_all_failure_families(self) -> None:
        types = {i.type for i in self.incidents}
        self.assertIn("FLAG_BUNDLED_FRAMEWORK", types)
        self.assertIn("MissingMethodException", types)
        self.assertIn("HarmonyException", types)
        self.assertIn("NullReferenceException", types)
        self.assertEqual(len(self.incidents), 4)

    def test_scanner_flag_is_first_and_tagged(self) -> None:
        first = self.incidents[0]
        self.assertEqual(first.kind, "scanner")
        self.assertEqual(first.type, "FLAG_BUNDLED_FRAMEWORK")
        self.assertIn("mod-scanner", first.tags)

    def test_repeated_crash_is_deduplicated(self) -> None:
        null_refs = [i for i in self.incidents if i.type == "NullReferenceException"]
        self.assertEqual(len(null_refs), 1)
        self.assertEqual(len(null_refs[0].occurrences), 2)

    def test_stack_frames_are_captured(self) -> None:
        missing = next(i for i in self.incidents if i.type == "MissingMethodException")
        self.assertTrue(any("WildeTechTree.RegisterAll" in f for f in missing.frames))
        self.assertIn("mod-api", missing.tags)

    def test_harmony_incident_is_tagged(self) -> None:
        harmony = next(i for i in self.incidents if i.type == "HarmonyException")
        self.assertIn("harmony", harmony.tags)
        self.assertTrue(harmony.frames)

    def test_summary_counts(self) -> None:
        stats = summarize(self.incidents)
        self.assertEqual(stats["unique_incidents"], 4)
        self.assertEqual(stats["total_occurrences"], 5)
        self.assertIn("mod-scanner", stats["by_tag"])

    def test_dict_shape_matches_prompt_contract(self) -> None:
        payload = self.incidents[0].as_dict(1)
        self.assertEqual(payload["id"], "i1")
        for key in ("kind", "type", "message", "line", "occurrences", "tags", "frames", "context"):
            self.assertIn(key, payload)


class EdgeCases(unittest.TestCase):
    def test_empty_log(self) -> None:
        self.assertEqual(parse_log([]), [])

    def test_clean_log_has_no_incidents(self) -> None:
        self.assertEqual(parse_log(["Loading...", "All good", ""]), [])

    def test_multiline_exception_keeps_first_message(self) -> None:
        incidents = parse_log(
            [
                "ArgumentException: Value cannot be null.",
                "Parameter name: employeeId",
                "  at Foo.Bar () [0x00001] in <abc>:0",
            ]
        )
        self.assertEqual(len(incidents), 1)
        self.assertEqual(incidents[0].type, "ArgumentException")
        self.assertTrue(incidents[0].message.startswith("Value cannot be null"))

    def test_fingerprints_differ_across_types(self) -> None:
        a = parse_log(["NullReferenceException: boom"])[0]
        b = parse_log(["ArgumentException: boom"])[0]
        self.assertNotEqual(a.fingerprint, b.fingerprint)


if __name__ == "__main__":
    unittest.main()
