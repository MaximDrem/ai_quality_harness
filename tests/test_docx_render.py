from __future__ import annotations

import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from example.render.docx import render_docx
from example.render.xlsx import convert_xlsx


class DocxRenderTests(unittest.TestCase):
    def test_r7_and_pdftoppm_pipeline_preserves_source_and_font_warnings(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.docx"
            source.write_bytes(b"original-docx")
            original_state = (source.read_bytes(), source.stat().st_mtime_ns)
            output = root / "render"
            converter = Path("/tmp/r7/converter/x2t")
            fonts = Path("/tmp/r7/AllFonts.js")
            commands = []

            def run_x2t(command, **kwargs):
                commands.append(command)
                self.assertEqual(command[0], str(converter))
                self.assertEqual(kwargs["cwd"], converter.parent)
                params = ET.fromstring(Path(command[1]).read_text(encoding="utf-8"))
                self.assertEqual(params.findtext("m_sFileFrom"), str(source.resolve()))
                self.assertEqual(params.findtext("m_sAllFontsPath"), str(fonts))
                target = Path(params.findtext("m_sFileTo"))
                self.assertEqual(target, output / "preview.pdf")
                target.write_bytes(b"%PDF-1.4\ncontent")
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            def run_pdftoppm(command, **kwargs):
                commands.append(command)
                self.assertEqual(command[:4], ["pdftoppm", "-png", "-r", "150"])
                self.assertEqual(command[4], str(output / "preview.pdf"))
                self.assertEqual(command[5], str(output / "page"))
                self.assertEqual(kwargs["timeout"], 180)
                with Image.new("L", (100, 100), 255) as image:
                    for y in range(100):
                        for x in range(50):
                            image.putpixel((x, y), 0)
                    image.save(output / "page-1.png")
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            def run_subprocess(command, **kwargs):
                if command[0] == "pdftoppm":
                    return run_pdftoppm(command, **kwargs)
                return run_x2t(command, **kwargs)

            with (
                patch("example.render.xlsx.x2t_path", return_value=converter),
                patch("example.render.xlsx.find_all_fonts", return_value=fonts),
                patch(
                    "example.render.xlsx.sanitized_all_fonts",
                    return_value=(fonts, ["Font substitution: test"]),
                ),
                patch("example.render.xlsx.subprocess.run", side_effect=run_subprocess),
                patch("example.render.office.shutil.which", return_value="/usr/bin/pdftoppm"),
            ):
                result = render_docx(source, output)

            self.assertTrue(result["correct"], result)
            self.assertEqual(result["renderer"], "r7")
            self.assertEqual(result["photos_path"], [str(output / "page-1.png")])
            self.assertEqual(result["pdf_path"], str(output / "preview.pdf"))
            self.assertEqual(result["warnings"], ["Font substitution: test"])
            self.assertEqual(result["errors"], [])
            self.assertEqual(len(commands), 2)
            self.assertEqual(commands[0][0], str(converter))
            self.assertEqual(commands[1][0], "pdftoppm")
            self.assertFalse(
                any("libreoffice" in str(part).lower() for command in commands for part in command)
            )
            self.assertEqual((source.read_bytes(), source.stat().st_mtime_ns), original_state)

    def test_r7_failure_is_returned_in_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.docx"
            source.write_bytes(b"docx")
            with (
                patch("example.render.docx.convert_r7", side_effect=RuntimeError("x2t failed")),
                patch("example.render.docx._pdf_to_pngs") as pdf_to_pngs,
            ):
                result = render_docx(source, root / "render")
            self.assertFalse(result["correct"])
            self.assertEqual(result["photos_path"], [])
            self.assertIsNone(result["pdf_path"])
            self.assertIn("R7 DOCX→PDF: x2t failed", result["errors"])
            pdf_to_pngs.assert_not_called()

    def test_empty_pdf_is_an_error(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.docx"
            source.write_bytes(b"docx")

            def empty_convert(_, target, _warnings):
                Path(target).write_bytes(b"")
                return Path(target)

            with (
                patch("example.render.docx.convert_r7", side_effect=empty_convert),
                patch("example.render.docx._pdf_to_pngs") as pdf_to_pngs,
            ):
                result = render_docx(source, root / "render")
            self.assertFalse(result["correct"])
            self.assertIsNone(result["pdf_path"])
            self.assertTrue(any("пустой PDF" in error for error in result["errors"]))
            pdf_to_pngs.assert_not_called()

    def test_pdf_without_png_pages_is_an_error(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.docx"
            source.write_bytes(b"docx")

            def fake_convert(_, target, _warnings):
                Path(target).write_bytes(b"%PDF")
                return Path(target)

            with (
                patch("example.render.docx.convert_r7", side_effect=fake_convert),
                patch("example.render.docx._pdf_to_pngs", return_value=[]),
            ):
                result = render_docx(source, root / "render")
            self.assertFalse(result["correct"])
            self.assertEqual(result["photos_path"], [])
            self.assertTrue(any("не создал PNG" in error for error in result["errors"]))

    def test_blank_pages_make_render_incorrect(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.docx"
            source.write_bytes(b"docx")
            output = root / "render"
            pages = [root / "page-1.png", root / "page-2.png"]
            for page in pages:
                page.write_bytes(b"png")

            def fake_convert(_, target, _warnings):
                Path(target).write_bytes(b"%PDF")
                return Path(target)

            with (
                patch("example.render.docx.convert_r7", side_effect=fake_convert),
                patch("example.render.docx._pdf_to_pngs", return_value=pages),
                patch("example.render.docx._is_blank_png", side_effect=[False, True]),
            ):
                result = render_docx(source, output)
            self.assertFalse(result["correct"])
            self.assertEqual(result["photos_path"], [str(page) for page in pages])
            self.assertEqual(result["pdf_path"], str(output / "preview.pdf"))
            self.assertIn("R7 DOCX: пустые страницы [2]", result["errors"])

    def test_pdftoppm_failure_preserves_pdf_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.docx"
            source.write_bytes(b"docx")
            output = root / "render"

            def fake_convert(_, target, _warnings):
                Path(target).write_bytes(b"%PDF")
                return Path(target)

            with (
                patch("example.render.docx.convert_r7", side_effect=fake_convert),
                patch("example.render.docx._pdf_to_pngs", side_effect=RuntimeError("pdftoppm failed")),
            ):
                result = render_docx(source, output)
            self.assertFalse(result["correct"])
            self.assertEqual(result["photos_path"], [])
            self.assertEqual(result["pdf_path"], str(output / "preview.pdf"))
            self.assertIn("DOCX PDF→PNG: pdftoppm failed", result["errors"])

    def test_convert_xlsx_remains_backward_compatible(self):
        warnings = []
        target = Path("result.pdf")
        with patch("example.render.xlsx.convert_r7", return_value=target) as convert:
            self.assertEqual(convert_xlsx("source.xlsx", target, warnings), target)
        convert.assert_called_once_with("source.xlsx", target, warnings)


if __name__ == "__main__":
    unittest.main()
