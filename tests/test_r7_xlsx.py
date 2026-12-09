from __future__ import annotations

import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from openpyxl import Workbook

from example.checks.processors._xlsx_io import load_xlsx
from example.render.xlsx import (
    _active_workbook_xml,
    _active_worksheet_xml,
    _inject_cell_value,
    _params_xml,
    _truncated_text_cells,
    _write_active_copy,
    find_all_fonts,
    render_xlsx,
)
from example.checks.functional.xlsx._xlsx_helpers import _libreoffice_path


class R7XlsxTests(unittest.TestCase):
    def test_params_xml_passes_original_paths_and_font_list(self):
        xml = _params_xml(Path("/tmp/source.xlsx"), Path("/tmp/result.pdf"), Path("/tmp/AllFonts.js"))
        self.assertIn("<m_sFileFrom>/tmp/source.xlsx</m_sFileFrom>", xml)
        self.assertIn("<m_sFileTo>/tmp/result.pdf</m_sFileTo>", xml)
        self.assertIn("<m_sAllFontsPath>/tmp/AllFonts.js</m_sAllFontsPath>", xml)

    def test_active_tab_and_sheet_selection_are_updated(self):
        workbook = '<workbook><bookViews><workbookView activeTab="0"/></bookViews><sheets/></workbook>'
        self.assertIn('activeTab="2"', _active_workbook_xml(workbook.encode(), 2).decode())
        worksheet = '<worksheet><sheetViews><sheetView tabSelected="0"/></sheetViews></worksheet>'
        self.assertIn('tabSelected="1"', _active_worksheet_xml(worksheet.encode(), True).decode())
        self.assertIn('tabSelected="0"', _active_worksheet_xml(worksheet.encode(), False).decode())

    def test_empty_view_containers_are_reused(self):
        workbook = '<workbook><bookViews/><sheets/></workbook>'
        updated = _active_workbook_xml(workbook.encode(), 1).decode()
        self.assertEqual(updated.count("<bookViews"), 1)
        self.assertIn('activeTab="1"', updated)
        worksheet = '<worksheet><sheetViews/><sheetData/></worksheet>'
        updated = _active_worksheet_xml(worksheet.encode(), True).decode()
        self.assertEqual(updated.count("<sheetViews"), 1)
        self.assertIn('tabSelected="1"', updated)

    def test_cached_value_injection_preserves_formula(self):
        xml = '<worksheet><sheetData><row r="1"><c r="B1"><f>A1+A2</f><v></v></c></row></sheetData></worksheet>'
        updated = _inject_cell_value(xml, "B1", 5)
        self.assertIn("<f>A1+A2</f>", updated)
        self.assertIn("<v>5</v>", updated)
        prefixed = '<x:worksheet xmlns:x="urn:test"><x:sheetData><x:row><x:c r="B1"><x:f>A1+A2</x:f></x:c></x:row></x:sheetData></x:worksheet>'
        updated = _inject_cell_value(prefixed, "B1", "готово")
        self.assertIn("<x:f>A1+A2</x:f>", updated)
        self.assertIn("<x:v>готово</x:v>", updated)
        self.assertIn('t="str"', updated)

    def test_font_and_libreoffice_environment_overrides_have_priority(self):
        with tempfile.TemporaryDirectory() as directory:
            fonts = Path(directory) / "AllFonts.js"
            fonts.write_text("x" * 1025, encoding="utf-8")
            with patch.dict(os.environ, {"R7_ALL_FONTS_JS": str(fonts)}):
                self.assertEqual(find_all_fonts(), fonts)
        with patch.dict(os.environ, {"LIBREOFFICE_PATH": "/tmp/custom-libreoffice"}):
            self.assertEqual(_libreoffice_path(), "/tmp/custom-libreoffice")

    def test_truncated_pdf_cell_suffix_is_rejected(self):
        workbook = Workbook()
        worksheet = workbook.active
        worksheet["A1"] = "Источник содержит полный текст без обрезки окончания"
        self.assertEqual(
            _truncated_text_cells(worksheet, "Источник содержит полный текст без обрезки окончания"),
            [],
        )
        truncated = _truncated_text_cells(worksheet, "Источник содержит полный текст")
        self.assertEqual(len(truncated), 1)
        self.assertIn("A1", truncated[0])
        repeated = _truncated_text_cells(
            worksheet,
            "Источник содержит полный текст без обрезки окончания\fИсточник содержит полный текст",
        )
        self.assertEqual(len(repeated), 1)
        worksheet.row_dimensions[1].hidden = True
        self.assertEqual(_truncated_text_cells(worksheet, ""), [])
        worksheet.row_dimensions[1].hidden = False
        worksheet["A2"] = "Проверка: сумма по подразделениям"
        interleaved = (
            "Источник содержит полный текст без обрезки окончания\n"
            "Проверка " + "шум " * 20 + "сумма по подразделениям"
        )
        self.assertEqual(_truncated_text_cells(worksheet, interleaved), [])
        workbook.close()

    def test_renderer_rejects_pdf_without_source_text(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.xlsx"
            workbook = Workbook()
            workbook.active["A1"] = "Код"
            workbook.active["A2"] = "PF-001"
            workbook.save(source)
            workbook.close()
            def fake_convert(_, target, _warnings):
                Path(target).write_bytes(b"%PDF")
                return Path(target)
            with (
                patch("example.render.xlsx.convert_xlsx", side_effect=fake_convert),
                patch("example.render.xlsx.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout="8", stderr="")),
            ):
                with self.assertRaisesRegex(RuntimeError, "текстовых образцов"):
                    render_xlsx(source, Path(directory) / "render")


if __name__ == "__main__":
    unittest.main()
