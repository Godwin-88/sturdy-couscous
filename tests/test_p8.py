"""P8 tests: the documents that go with the platform."""
import unittest
from pathlib import Path


# Repo root, works on host AND inside the API container (/app).
REPO_ROOT = Path(__file__).resolve().parents[1]


class ParityEvidenceTest(unittest.TestCase):
    def test_parity_evidence_doc_exists(self):
        doc = (REPO_ROOT / "docs/p8_parity_evidence.md").read_text()
        self.assertIn("P3 — Unit Parity Test Suite", doc)
        self.assertIn("P5 — Shadow Mode Discrepancy Log", doc)
        self.assertIn("P7 — Live-Mode Parity Validation", doc)


class ArchitectureWriteupTest(unittest.TestCase):
    def test_architecture_doc_exists(self):
        doc = (REPO_ROOT / "docs/p8_architecture.md").read_text()
        self.assertIn("Python/C++ Boundary", doc)
        self.assertIn("Known Limitations", doc)

    def test_architecture_cites_p3_parity(self):
        doc = (REPO_ROOT / "docs/p8_architecture.md").read_text()
        self.assertIn("P3", doc)


class RunbookTest(unittest.TestCase):
    def test_runbook_exists(self):
        doc = (REPO_ROOT / "docs/p8_runbook.md").read_text()
        self.assertIn("Emergency Procedures", doc)
        self.assertIn("Kill Switch", doc)

    def test_runbook_live_warning(self):
        doc = (REPO_ROOT / "docs/p8_runbook.md").read_text()
        self.assertIn("WARNING", doc)


class PackagingAssessmentTest(unittest.TestCase):
    def test_packaging_doc_exists(self):
        doc = (REPO_ROOT / "docs/p8_packaging_assessment.md").read_text()
        self.assertIn("Backtest Engine as Research Tool", doc)
        self.assertIn("Execution Stack as Managed Strategy", doc)
