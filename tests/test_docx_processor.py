from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from example.checks.processors import get_processor
from example.models import Artifact

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "docx" / "US04-01.docx"


class DocxProcessorTests(unittest.TestCase):
    def test_structure_text_serialization_and_r7_render(self):
        artifact = Artifact(path=str(FIXTURE), role="final", name="document", artifact_type=".docx")
        before = hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
        render = {
            "correct": True,
            "photos_path": ["page-1.png"],
            "warnings": [],
            "errors": [],
        }
        with patch("example.render.docx.render_docx", return_value=render) as renderer:
            get_processor(path=str(FIXTURE)).process(artifact)
        self.assertEqual(artifact.processing_errors, {})
        self.assertEqual(artifact.render_backend, "r7")
        self.assertEqual(artifact.rendered_photos, ["page-1.png"])
        self.assertIn("2. Порядок подготовки и проверки ответа", artifact.text)
        self.assertEqual(len(artifact.raw_structure.comments), 2)
        self.assertEqual(len(artifact.raw_structure.comment_anchors), 6)
        self.assertTrue(any(block.kind == "table" and block.data["row_count"] == 6 for block in artifact.raw_structure.blocks))
        serialized = json.loads(artifact.serialized_raw_structure)
        self.assertEqual(len(serialized["comments"]), 2)
        self.assertIn("blocks", serialized)
        self.assertNotIn("element", artifact.serialized_raw_structure)
        self.assertEqual(hashlib.sha256(FIXTURE.read_bytes()).hexdigest(), before)
        self.assertEqual(Path(renderer.call_args.args[0]), FIXTURE)

    def test_render_failure_does_not_destroy_text_and_structure(self):
        artifact = Artifact(path=str(FIXTURE), role="final", name="document", artifact_type=".docx")
        render = {"correct": False, "photos_path": [], "warnings": [], "errors": ["R7 failed"]}
        with patch("example.render.docx.render_docx", return_value=render):
            get_processor("docx").process(artifact)
        self.assertNotIn("text", artifact.processing_errors)
        self.assertNotIn("raw_structure", artifact.processing_errors)
        self.assertIsNotNone(artifact.raw_structure)
        self.assertTrue(artifact.text)
        self.assertEqual(artifact.rendered_photos, [])
        self.assertEqual(artifact.render_errors, ["R7 failed"])

    def test_corrupt_docx_isolated_in_processing_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.docx"
            path.write_bytes(b"not docx")
            artifact = Artifact(path=str(path), role="final", name="document", artifact_type=".docx")
            with patch("example.render.docx.render_docx", return_value={"correct": False, "photos_path": [], "errors": ["R7 failed"]}):
                get_processor("docx").process(artifact)
            self.assertIn("text", artifact.processing_errors)
            self.assertIn("raw_structure", artifact.processing_errors)


if __name__ == "__main__":
    unittest.main()
