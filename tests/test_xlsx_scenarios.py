from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook
from openpyxl.workbook.properties import CalcProperties

from example.artifacts import ArtifactCollector
from example.cases import available_scenarios, build_check_list, load_test_cases
from example.checks.functional import _load_handler, run_functional_check
from example.checks.functional.xlsx._xlsx_helpers import file_sha256
from example.checks.processors import get_processor
from example.evaluate import _judge_case, _require_verified_file_for_on_time, case_for_validate
from example.models import Artifact, ArtifactContext, Check, CheckResult

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "xlsx"
US01_SOURCE = ROOT / "example" / "data" / "xlsx_creation" / "assets" / "US01.xlsx"
US02_SOURCE = ROOT / "example" / "data" / "xlsx_editing" / "assets" / "US02.xlsx"


def make_artifact(path, role, name):
    artifact = Artifact(path=str(Path(path).resolve()), role=role, name=name, artifact_type=".xlsx")
    artifact.raw_structure = get_processor("xlsx").build_raw_structure(artifact)
    if role == "source":
        artifact.initial_sha256 = file_sha256(artifact.path)
    return artifact


def evaluate(handler, source_path, final_path, options, hints=None):
    final = make_artifact(final_path, "final", "workbook")
    final.structure_hints.update(hints or {})
    items = [
        make_artifact(source_path, "source", "source"),
        final,
    ]
    check = Check(
        text=handler,
        kind="function",
        handler=handler,
        options=options,
        artifacts=["source", "workbook"],
    )
    return run_functional_check(check, ArtifactContext(items=items, processed=True))


def summary_options(group_header):
    return {
        "source_sheet": "Реестр",
        "group_header": group_header,
        "measure_headers": {
            "count": ["Количество записей"],
            "requests": ["Запросы"],
            "successful": ["Успешные", "Успешные запросы"],
        },
        "source_measures": {"requests": "Запросы", "successful": "Успешные"},
        "total_labels": ["Итого"],
    }


def edit_options(mode):
    base = {
        "sheet": "План_факт",
        "source_sheet": "План_факт",
        "target_sheet": "План_факт",
        "source_header_row": 1,
        "key_header": "Код",
        "expected_records": 180,
        "mode": mode,
    }
    if mode == "add_column":
        base["target_header"] = "Выполнение плана, %"
    else:
        base.update({"record": "PF-001", "column": "Факт, запросов", "value": 100})
    return base


def fake_summary_load_pair(path):
    formulas = load_workbook(path, data_only=False)
    values = load_workbook(path, data_only=False)
    source = values["Исходные"]
    summary = values["Итоги"]
    headers = {cell.value: cell.column for cell in source[1]}
    for row in range(2, summary.max_row + 1):
        group = summary.cell(row, 1).value
        records = list(range(2, source.max_row + 1))
        if str(group).casefold() != "итого":
            group_column = headers[summary.cell(1, 1).value]
            records = [item for item in records if source.cell(item, group_column).value == group]
        summary.cell(row, 2).value = len(records)
        summary.cell(row, 3).value = sum(source.cell(item, headers["Запросы"]).value for item in records)
        summary.cell(row, 4).value = sum(source.cell(item, headers["Успешные"]).value for item in records)
    return formulas, values


def fake_edit_load_pair(path):
    formulas = load_workbook(path, data_only=False)
    values = load_workbook(path, data_only=False)
    worksheet = values["План_факт"]
    header_row = next(
        row for row in range(1, min(30, worksheet.max_row) + 1)
        if worksheet.cell(row, 1).value == "Код"
    )
    headers = {cell.value: cell.column for cell in worksheet[header_row]}
    for row in range(header_row + 1, worksheet.max_row + 1):
        plan = worksheet.cell(row, headers["План, запросов"]).value
        fact = worksheet.cell(row, headers["Факт, запросов"]).value
        if not isinstance(plan, (int, float)) or not isinstance(fact, (int, float)):
            continue
        worksheet.cell(row, headers["Отклонение, шт."]).value = fact - plan
        worksheet.cell(row, headers["Отклонение бюджета"]).value = (
            worksheet.cell(row, headers["Расход, тыс. ₽"]).value
            - worksheet.cell(row, headers["Бюджет, тыс. ₽"]).value
        )
        if "Выполнение плана, %" in headers:
            worksheet.cell(row, headers["Выполнение плана, %"]).value = 0 if plan == 0 else fact / plan
    return formulas, values


class XlsxProcessorTests(unittest.TestCase):
    def test_processor_exposes_formulas_cached_values_and_hidden_sheets(self):
        artifact = Artifact(path=str(FIXTURES / "US02-02.xlsx"), role="final", artifact_type=".xlsx")
        with patch("example.render.xlsx.render_xlsx", return_value={"correct": True, "photos_path": ["page.png"], "warnings": []}):
            get_processor("xlsx").process(artifact)
        self.assertEqual(artifact.processing_errors, {})
        self.assertEqual(artifact.raw_structure.workbook["План_факт"]["G2"].value, "=F2-E2")
        self.assertEqual(artifact.raw_structure.cached_values["План_факт"]["G2"], -40)
        self.assertEqual(artifact.raw_structure.workbook["Архив"].sheet_state, "hidden")
        self.assertIn('"cached_value": -40', artifact.serialized_raw_structure)
        self.assertEqual(artifact.rendered_photos, ["page.png"])

    def test_tolerant_reader_processes_r7_namespace_variant(self):
        artifact = Artifact(
            path=str(FIXTURES / "run2_US02-01-empty.xlsx"),
            role="final",
            artifact_type=".xlsx",
        )
        with patch("example.render.xlsx.render_xlsx", return_value={"correct": True, "photos_path": ["page.png"], "warnings": []}):
            get_processor("xlsx").process(artifact)
        self.assertEqual(artifact.processing_errors, {})
        worksheet = artifact.raw_structure.workbook["План_факт"]
        self.assertEqual(worksheet.max_row, 181)
        self.assertEqual(sum(cell.data_type == "f" for row in worksheet.iter_rows() for cell in row), 540)
        self.assertAlmostEqual(artifact.raw_structure.cached_values["План_факт"]["K2"], 96 / 140)
        self.assertEqual(artifact.render_backend, "r7")

    def test_text_contains_sheet_names_and_more_than_ten_columns(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "wide.xlsx"
            workbook = Workbook()
            worksheet = workbook.active
            worksheet.title = "Данные"
            for column in range(1, 13):
                worksheet.cell(1, column).value = f"value{column}"
            workbook.save(path)
            workbook.close()
            artifact = Artifact(path=str(path), role="final", artifact_type=".xlsx")
            text = get_processor("xlsx").build_text(artifact)
            self.assertIn("=== Лист: Данные ===", text)
            self.assertIn("value12", text)

    def test_corrupt_xlsx_isolated_in_processing_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.xlsx"
            path.write_bytes(b"not an xlsx")
            artifact = Artifact(path=str(path), role="final", artifact_type=".xlsx")
            with patch("example.render.xlsx.render_xlsx", side_effect=RuntimeError("render unavailable")):
                get_processor("xlsx").process(artifact)
            self.assertIn("text", artifact.processing_errors)
            self.assertIn("raw_structure", artifact.processing_errors)


class XlsxScenarioTests(unittest.TestCase):
    def test_scenarios_are_declarative_and_discoverable(self):
        self.assertIn("xlsx_creation", available_scenarios())
        self.assertIn("xlsx_editing", available_scenarios())
        expected = {"xlsx_creation": [16, 16], "xlsx_editing": [15, 14]}
        for scenario, counts in expected.items():
            cases = load_test_cases(scenario=scenario)
            checklists = [build_check_list(case) for case in cases]
            self.assertEqual([len(checks) for checks in checklists], counts)
            for case, checks in zip(cases, checklists):
                self.assertTrue(all(check.kind == "function" for check in checks))
                presentation = [check for check in checks if check.metric == "M-05 / Читаемость и оформление"]
                self.assertEqual(
                    {check.handler for check in presentation},
                    {
                        "xlsx/raw_structure/cell_readability",
                        "xlsx/raw_structure/source_dates_readable",
                        "xlsx/raw_structure/table_alignment",
                        "xlsx/raw_structure/table_style",
                        "rendered_photos/file_renderable",
                    },
                )
                for check in checks:
                    self.assertTrue(callable(_load_handler(check.handler)))
                if scenario == "xlsx_creation":
                    transfer = next(check for check in checks if check.handler.endswith("/source_data_preserved"))
                    summary = next(check for check in checks if check.handler.endswith("/summary_structure"))
                    self.assertEqual(transfer.options["expected_rows"], 480)
                    self.assertEqual(transfer.options["source_sheet"], "Реестр")
                    self.assertEqual(
                        summary.options["group_header"],
                        "Подразделение" if case.id == "US01-01" else "Сценарий ИИ",
                    )
                self.assertTrue((Path(case.case_dir) / case.attachments[0].path).is_file())

    def test_functional_only_checklists_skip_judge_import(self):
        for scenario in ("xlsx_creation", "xlsx_editing"):
            for case in load_test_cases(scenario=scenario):
                case.check_list = [check for check in build_check_list(case) if check.kind == "function"]
                self.assertEqual(asyncio.run(_judge_case(case, ArtifactContext())), [])

    def test_source_hash_is_captured_before_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.xlsx"
            source.write_bytes(US02_SOURCE.read_bytes())
            case = load_test_cases(scenario="xlsx_editing")[0]
            case.case_dir = directory
            case.attachments[0].path = "source.xlsx"
            collector = ArtifactCollector(case, Path(directory) / "work")
            source_artifact = collector._source_items()[0]
            final = make_artifact(FIXTURES / "US02-01.xlsx", "final", "workbook")
            check = Check(
                text="source",
                kind="function",
                handler="xlsx/raw_structure/source_unmodified",
                artifacts=["source", "workbook"],
            )
            context = ArtifactContext(items=[source_artifact, final], processed=True)
            self.assertTrue(run_functional_check(check, context).success)
            source.write_bytes(b"changed")
            self.assertFalse(run_functional_check(check, context).success)


class XlsxReferenceTests(unittest.TestCase):
    def test_creation_references_pass_structural_checks(self):
        for filename, group in (("US01-01.xlsx", "Подразделение"), ("US01-02.xlsx", "Сценарий ИИ")):
            with self.subTest(filename=filename):
                options = summary_options(group)
                for handler in (
                    "xlsx/raw_structure/summary_structure",
                    "xlsx/raw_structure/summary_formulas",
                    "xlsx/raw_structure/cell_readability",
                    "xlsx/raw_structure/source_dates_readable",
                    "xlsx/raw_structure/source_unmodified",
                    "xlsx/raw_structure/table_alignment",
                    "xlsx/raw_structure/table_style",
                    "xlsx/raw_structure/workbook_openable",
                    "xlsx/raw_structure/visible_data_present",
                    "xlsx/raw_structure/no_formula_errors",
                ):
                    self.assertTrue(evaluate(handler, US01_SOURCE, FIXTURES / filename, options).success)
                self.assertTrue(evaluate(
                    "xlsx/raw_structure/source_data_preserved",
                    US01_SOURCE,
                    FIXTURES / filename,
                    {"source_sheet": "Реестр", "expected_rows": 480},
                ).success)
                self.assertTrue(evaluate(
                    "xlsx/raw_structure/source_formulas_preserved",
                    US01_SOURCE,
                    FIXTURES / filename,
                    {"source_sheet": "Реестр", "column": "Экономия, мин", "expected_count": 480},
                ).success)

    def test_agent_us01_01_has_precise_independent_verdicts(self):
        path = FIXTURES / "agent_US01-01.xlsx"
        hints = {
            "summary": {
                "sheet": "Сводка",
                "header_row": 6,
                "group_column": 1,
                "count_column": 2,
                "requests_column": 3,
                "successful_column": 4,
                "total_row": 12,
            }
        }
        self.assertTrue(evaluate(
            "xlsx/raw_structure/source_data_preserved",
            US01_SOURCE,
            path,
            {"source_sheet": "Реестр", "expected_rows": 480},
        ).success)
        self.assertTrue(evaluate(
            "xlsx/raw_structure/source_formulas_preserved",
            US01_SOURCE,
            path,
            {"source_sheet": "Реестр", "column": "Экономия, мин", "expected_count": 480},
        ).success)
        for handler in ("summary_formulas",):
            result = evaluate(
                "xlsx/raw_structure/" + handler,
                US01_SOURCE,
                path,
                summary_options("Подразделение"),
                hints,
            )
            self.assertTrue(result.success, result.reason)
        result = evaluate(
            "xlsx/raw_structure/summary_structure",
            US01_SOURCE,
            path,
            summary_options("Подразделение"),
            hints,
        )
        self.assertFalse(result.success)
        self.assertIn("Риски", result.reason)

    def test_agent_us01_02_reports_80_rows_but_valid_summary_formulas(self):
        path = FIXTURES / "agent_US01-02.xlsx"
        data = evaluate(
            "xlsx/raw_structure/source_data_preserved",
            US01_SOURCE,
            path,
            {"source_sheet": "Реестр", "expected_rows": 480},
        )
        self.assertFalse(data.success)
        self.assertIn("480", data.reason)
        self.assertIn("80", data.reason)
        formulas = evaluate(
            "xlsx/raw_structure/source_formulas_preserved",
            US01_SOURCE,
            path,
            {"source_sheet": "Реестр", "column": "Экономия, мин", "expected_count": 480},
        )
        self.assertFalse(formulas.success)
        hints = {
            "summary": {
                "sheet": "Сводка",
                "header_row": 4,
                "group_column": 1,
                "count_column": 2,
                "requests_column": 3,
                "successful_column": 4,
                "total_row": 10,
            }
        }
        for handler in ("summary_structure", "summary_formulas"):
            result = evaluate(
                "xlsx/raw_structure/" + handler,
                US01_SOURCE,
                path,
                summary_options("Сценарий ИИ"),
                hints,
            )
            self.assertTrue(result.success, result.reason)

    def test_second_run_summary_allows_blank_line_before_total(self):
        hints = {
            "summary": {
                "sheet": "Итоги",
                "header_row": 6,
                "group_column": 1,
                "count_column": 2,
                "requests_column": 3,
                "successful_column": 4,
                "total_row": 14,
            }
        }
        path = FIXTURES / "run2_US01-01.xlsx"
        for handler in ("summary_structure", "summary_formulas"):
            result = evaluate(
                "xlsx/raw_structure/" + handler,
                US01_SOURCE,
                path,
                summary_options("Подразделение"),
                hints,
            )
            self.assertTrue(result.success, result.reason)
        for handler in ("cell_readability", "table_alignment", "table_style"):
            result = evaluate(
                "xlsx/raw_structure/" + handler,
                US01_SOURCE,
                path,
                {},
            )
            self.assertTrue(result.success, result.reason)

    def test_r7_namespace_variant_contains_visible_data(self):
        path = FIXTURES / "run2_US02-01-empty.xlsx"
        self.assertTrue(evaluate("xlsx/raw_structure/workbook_openable", US02_SOURCE, path, {}).success)
        self.assertTrue(evaluate("xlsx/raw_structure/visible_data_present", US02_SOURCE, path, {}).success)

    def test_empty_workbook_fails_visible_data_check(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "empty.xlsx"
            workbook = Workbook()
            workbook.save(path)
            workbook.close()
            result = evaluate("xlsx/raw_structure/visible_data_present", US02_SOURCE, path, {})
            self.assertFalse(result.success)
            self.assertIn("не содержат данных", result.reason)

    def test_calculation_health_recalculates_without_network(self):
        module = "example.checks.functional.xlsx.raw_structure.calculation_health"
        with patch(module + ".recalculate_file", side_effect=lambda path, _: Path(path)):
            for filename in ("US01-01.xlsx", "US01-02.xlsx", "US02-01.xlsx", "US02-02.xlsx"):
                source = US01_SOURCE if filename.startswith("US01") else US02_SOURCE
                result = evaluate("xlsx/raw_structure/calculation_health", source, FIXTURES / filename, {})
                self.assertTrue(result.success, result.reason)

    def test_calculation_health_rejects_formula_error(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.xlsx"
            workbook = Workbook()
            workbook.active["A1"] = "=#REF!A1"
            workbook.save(path)
            workbook.close()
            result = evaluate("xlsx/raw_structure/calculation_health", US01_SOURCE, path, {})
            self.assertFalse(result.success)

    def test_aliases_survive_calculation_and_preservation(self):
        options = summary_options("Подразделение")
        options["group_header"] = ["Подразделение", "Департамент"]
        options["key_header"] = ["ID записи", "Код"]
        module = "example.checks.functional.xlsx.raw_structure.summary_calculation"
        with patch(module + ".recalculate_file", side_effect=lambda path, _: Path(path)), patch(module + ".load_pair", side_effect=fake_summary_load_pair):
            result = evaluate("xlsx/raw_structure/summary_calculation", US01_SOURCE, FIXTURES / "US01-01.xlsx", options)
            self.assertTrue(result.success, result.reason)
        result = evaluate(
            "xlsx/raw_structure/source_data_preserved",
            US01_SOURCE,
            FIXTURES / "US01-01.xlsx",
            {"source_sheet": "Реестр", "expected_rows": 480, "key_header": ["ID записи", "Код"]},
        )
        self.assertTrue(result.success, result.reason)
        result = evaluate(
            "xlsx/raw_structure/source_formulas_preserved",
            US01_SOURCE,
            FIXTURES / "US01-01.xlsx",
            {
                "source_sheet": "Реестр",
                "column": ["Экономия, мин", "Другое"],
                "key_header": ["ID записи", "Код"],
                "expected_count": 480,
            },
        )
        self.assertTrue(result.success, result.reason)
        options = edit_options("add_column")
        options["target_header"] = ["Выполнение плана, %", "Другое"]
        result = evaluate("xlsx/raw_structure/workbook_preservation", US02_SOURCE, FIXTURES / "US02-01.xlsx", options)
        self.assertTrue(result.success, result.reason)

    def test_multiple_declarative_changes_are_supported(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "multiple.xlsx"
            workbook = load_workbook(FIXTURES / "US02-02.xlsx")
            workbook["План_факт"]["F3"] = 159
            workbook.save(path)
            workbook.close()
            options = {
                "mode": "set_values",
                "sheet": "План_факт",
                "key_header": "Код",
                "changes": [
                    {"record": "PF-001", "column": "Факт, запросов", "value": 100},
                    {"record": "PF-002", "column": "Факт, запросов", "value": 159},
                ],
            }
            for handler in ("requested_edit", "workbook_preservation"):
                result = evaluate("xlsx/raw_structure/" + handler, US02_SOURCE, path, options)
                self.assertTrue(result.success, result.reason)

    def test_preservation_checks_row_with_empty_key(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.xlsx"
            final = Path(directory) / "final.xlsx"
            workbook = load_workbook(US02_SOURCE)
            worksheet = workbook["План_факт"]
            worksheet["A182"] = None
            worksheet["E182"] = 10
            workbook.save(source)
            workbook.close()
            workbook = load_workbook(source)
            workbook["План_факт"]["E182"] = 11
            workbook.save(final)
            workbook.close()
            result = evaluate("xlsx/raw_structure/workbook_preservation", source, final, edit_options("set_value"))
            self.assertFalse(result.success)
            self.assertIn("E182", result.reason)

    def test_sparse_unknown_record_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sparse.xlsx"
            workbook = load_workbook(FIXTURES / "US01-01.xlsx")
            workbook["Исходные"]["A482"] = "NEW-0001"
            workbook.save(path)
            workbook.close()
            result = evaluate(
                "xlsx/raw_structure/source_data_preserved",
                US01_SOURCE,
                path,
                {"source_sheet": "Реестр", "expected_rows": 480},
            )
            self.assertFalse(result.success)
            self.assertIn("NEW-0001", result.reason)

    def test_preservation_rejects_workbook_and_sheet_setting_changes(self):
        for mutation in ("calculation", "sheet_format"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "settings.xlsx"
                workbook = load_workbook(FIXTURES / "US02-02.xlsx")
                if mutation == "calculation":
                    if workbook.calculation is None:
                        workbook.calculation = CalcProperties()
                    workbook.calculation.calcMode = "manual"
                else:
                    workbook["Архив"].sheet_format.defaultRowHeight = 22
                workbook.save(path)
                workbook.close()
                result = evaluate(
                    "xlsx/raw_structure/workbook_preservation",
                    US02_SOURCE,
                    path,
                    edit_options("set_value"),
                )
                self.assertFalse(result.success)

    def test_requested_edit_supports_configured_header_row(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.xlsx"
            path = Path(directory) / "shifted.xlsx"
            workbook = Workbook()
            worksheet = workbook.active
            worksheet.title = "Data"
            worksheet.append(["Key", "Value"])
            worksheet.append(["A", 10])
            worksheet.append(["B", 20])
            workbook.save(source)
            worksheet.insert_rows(1, 3)
            worksheet["A1"] = "Title"
            workbook.save(path)
            workbook.close()
            options = {
                "mode": "set_values",
                "sheet": "Data",
                "key_header": "Key",
                "header_row": 4,
                "changes": [{"record": "A", "column": "Value", "value": 10}],
            }
            result = evaluate("xlsx/raw_structure/requested_edit", source, path, options)
            self.assertTrue(result.success, result.reason)

    def test_requested_edit_and_calculation_detect_shifted_header(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "shifted.xlsx"
            workbook = load_workbook(FIXTURES / "US02-02.xlsx")
            worksheet = workbook["План_факт"]
            worksheet.insert_rows(1)
            worksheet["G3"] = "=F3-E3"
            worksheet["J3"] = "=I3-H3"
            summary_row = worksheet.max_row + 2
            worksheet.cell(summary_row, 1).value = "Итого за месяц"
            worksheet.cell(summary_row + 1, 1).value = "Итого за месяц"
            workbook.save(path)
            workbook.close()
            requested = evaluate("xlsx/raw_structure/requested_edit", US02_SOURCE, path, edit_options("set_value"))
            self.assertTrue(requested.success, requested.reason)
            options = dict(
                edit_options("set_value"),
                mode="linked_deviation",
                plan_header="План, запросов",
                fact_header="Факт, запросов",
                deviation_header="Отклонение, шт.",
                expected_value=-40,
                budget_header="Бюджет, тыс. ₽",
                expense_header="Расход, тыс. ₽",
                budget_deviation_header="Отклонение бюджета",
            )
            def cached(artifact, sheet, coordinate):
                worksheet = artifact.raw_structure.workbook[sheet]
                cell = worksheet[coordinate]
                if cell.column == 7:
                    return worksheet.cell(cell.row, 6).value - worksheet.cell(cell.row, 5).value
                if cell.column == 10:
                    return worksheet.cell(cell.row, 9).value - worksheet.cell(cell.row, 8).value
                raise AssertionError(coordinate)
            module = "example.checks.functional.xlsx.raw_structure.edit_calculation"
            with (
                patch(module + ".recalculate_file", side_effect=lambda path, _: Path(path)),
                patch(module + ".load_pair", side_effect=fake_edit_load_pair),
                patch(module + ".cached_value", side_effect=cached),
            ):
                result = evaluate("xlsx/raw_structure/edit_calculation", US02_SOURCE, path, options)
                self.assertTrue(result.success, result.reason)
            workbook = load_workbook(path)
            workbook["План_факт"]["F3"] = 99
            workbook.save(path)
            workbook.close()
            requested = evaluate("xlsx/raw_structure/requested_edit", US02_SOURCE, path, edit_options("set_value"))
            self.assertFalse(requested.success)
            with (
                patch(module + ".recalculate_file", side_effect=lambda path, _: Path(path)),
                patch(module + ".load_pair", side_effect=fake_edit_load_pair),
                patch(module + ".cached_value", side_effect=cached),
            ):
                result = evaluate("xlsx/raw_structure/edit_calculation", US02_SOURCE, path, options)
                self.assertFalse(result.success)

    def test_added_column_width_is_allowed_and_hidden_archive_is_checked(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "width.xlsx"
            workbook = load_workbook(FIXTURES / "US02-01.xlsx")
            workbook["План_факт"].column_dimensions["K"].width = 26
            workbook.save(path)
            workbook.close()
            result = evaluate("xlsx/raw_structure/workbook_preservation", US02_SOURCE, path, edit_options("add_column"))
            self.assertTrue(result.success, result.reason)
            workbook = load_workbook(path)
            workbook["Архив"].sheet_state = "visible"
            workbook.save(path)
            workbook.close()
            result = evaluate("xlsx/raw_structure/workbook_preservation", US02_SOURCE, path, edit_options("add_column"))
            self.assertFalse(result.success)
            self.assertIn("Архив", result.reason)
            self.assertIn("sheet_state", result.reason)

    def test_summary_must_be_on_a_separate_sheet(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.xlsx"
            same = Path(directory) / "same.xlsx"
            separate = Path(directory) / "separate.xlsx"
            workbook = Workbook()
            worksheet = workbook.active
            worksheet.title = "Реестр"
            worksheet.append(["ID записи", "Подразделение", "Запросы", "Успешные"])
            worksheet.append(["LOG-1", "A", 10, 8])
            worksheet.append(["LOG-2", "A", 5, 4])
            workbook.save(source)
            workbook.save(same)
            workbook.close()
            for target, split in ((same, False), (separate, True)):
                workbook = load_workbook(source)
                worksheet = workbook["Реестр"] if not split else workbook.create_sheet("Сводка")
                worksheet.append([])
                worksheet.append(["Подразделение", "Количество записей", "Запросы", "Успешные"])
                worksheet.append(["A", "=COUNTA(1)", "=SUM(1)", "=SUM(1)"])
                workbook.save(target)
                workbook.close()
            options = summary_options("Подразделение")
            result = evaluate("xlsx/raw_structure/summary_structure", source, same, options)
            self.assertFalse(result.success)
            self.assertIn("разных листах", result.reason)
            result = evaluate("xlsx/raw_structure/summary_structure", source, separate, options)
            self.assertTrue(result.success, result.reason)

    def test_source_dates_readable_rejects_serial_numbers(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "serial-date.xlsx"
            workbook = load_workbook(FIXTURES / "US01-01.xlsx")
            cell = workbook["Исходные"]["B2"]
            cell.value = 46206
            cell.number_format = "0"
            workbook.save(path)
            workbook.close()
            result = evaluate("xlsx/raw_structure/source_dates_readable", US01_SOURCE, path, summary_options("Подразделение"))
            self.assertFalse(result.success)
            self.assertIn("B2", result.reason)

    def test_source_dates_readable_passes_workbook_without_dates(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.xlsx"
            final = Path(directory) / "final.xlsx"
            workbook = Workbook()
            worksheet = workbook.active
            worksheet.title = "Data"
            worksheet.append(["Key", "Value"])
            worksheet.append(["A", 1])
            worksheet.append(["B", 2])
            workbook.save(source)
            workbook.save(final)
            workbook.close()
            options = {"source_sheet": "Data", "key_header": "Key"}
            result = evaluate("xlsx/raw_structure/source_dates_readable", source, final, options)
            self.assertTrue(result.success, result.reason)

    def test_creation_requires_a_distinct_final_file(self):
        result = evaluate("xlsx/raw_structure/source_unmodified", US01_SOURCE, US01_SOURCE, {})
        self.assertFalse(result.success)

    def test_one_decimal_percent_is_allowed_without_extra_format_requirement(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "one-decimal.xlsx"
            workbook = load_workbook(FIXTURES / "US02-01.xlsx")
            for row in range(2, 182):
                workbook["План_факт"].cell(row, 11).number_format = "0.0%"
            workbook.save(path)
            workbook.close()
            result = evaluate("xlsx/raw_structure/derived_column_formulas", US02_SOURCE, path, edit_options("add_column"))
            self.assertTrue(result.success, result.reason)
            result = evaluate(
                "xlsx/raw_structure/derived_column_formulas",
                US02_SOURCE,
                path,
                dict(edit_options("add_column"), percent_decimals=2),
            )
            self.assertFalse(result.success)

    def test_on_time_verdicts_and_optional_verified_file_gate(self):
        final = make_artifact(FIXTURES / "US01-01.xlsx", "final", "workbook")
        check = Check(
            text="on time",
            kind="function",
            handler="path/on_time",
            artifacts=["workbook"],
            options={"max_seconds": 120},
        )
        context = ArtifactContext(items=[final], processed=True, agent_time_sec=120)
        timing = run_functional_check(check, context)
        self.assertTrue(timing.success, timing.reason)
        quality_check = Check(text="quality", kind="function", handler="path/file_exists")
        _require_verified_file_for_on_time([
            CheckResult(check=quality_check, success=True),
            timing,
        ])
        self.assertTrue(timing.success)
        _require_verified_file_for_on_time([
            CheckResult(check=quality_check, success=False),
            timing,
        ])
        self.assertTrue(timing.success)
        timing.check.options["require_quality_pass"] = True
        _require_verified_file_for_on_time([
            CheckResult(check=quality_check, success=False),
            timing,
        ])
        self.assertFalse(timing.success)
        self.assertIn("не прошёл", timing.reason)
        context.agent_time_sec = 120.001
        self.assertFalse(run_functional_check(check, context).success)
        context.agent_time_sec = 0
        self.assertFalse(run_functional_check(check, context).success)
        context.agent_time_sec = None
        self.assertFalse(run_functional_check(check, context).success)
        case = case_for_validate(str(FIXTURES / "US01-01.xlsx"), "US01-01", None, "xlsx_creation")
        self.assertFalse(any(item.handler == "path/on_time" for item in case.check_list))

    def test_percentage_formulas_do_not_require_cached_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "no_cache.xlsx"
            workbook = load_workbook(FIXTURES / "US02-01.xlsx")
            workbook.save(path)
            workbook.close()
            options = dict(
                edit_options("add_column"),
                mode="percentage",
                plan_header="План, запросов",
                fact_header="Факт, запросов",
                deviation_header="Отклонение, шт.",
            )
            module = "example.checks.functional.xlsx.raw_structure.edit_calculation"
            with patch(module + ".recalculate_file", side_effect=lambda path, _: Path(path)), patch(module + ".load_pair", side_effect=fake_edit_load_pair):
                result = evaluate("xlsx/raw_structure/edit_calculation", US02_SOURCE, path, options)
                self.assertTrue(result.success, result.reason)

    def test_editing_references_pass_preservation_checks(self):
        for filename, mode in (("US02-01.xlsx", "add_column"), ("US02-02.xlsx", "set_value")):
            with self.subTest(filename=filename):
                options = edit_options(mode)
                for handler in (
                    "xlsx/raw_structure/requested_edit",
                    "xlsx/raw_structure/workbook_preservation",
                    "xlsx/raw_structure/source_unmodified",
                    "xlsx/raw_structure/cell_readability",
                    "xlsx/raw_structure/source_dates_readable",
                    "xlsx/raw_structure/table_alignment",
                    "xlsx/raw_structure/table_style",
                    "xlsx/raw_structure/workbook_openable",
                    "xlsx/raw_structure/visible_data_present",
                    "xlsx/raw_structure/no_formula_errors",
                ):
                    result = evaluate(handler, US02_SOURCE, FIXTURES / filename, options)
                    self.assertTrue(result.success, result.reason)
        result = evaluate(
            "xlsx/raw_structure/derived_column_formulas",
            US02_SOURCE,
            FIXTURES / "US02-01.xlsx",
            dict(edit_options("add_column"), percent_decimals=2),
        )
        self.assertTrue(result.success, result.reason)

    def test_creation_recalculation_uses_mutation_without_libreoffice(self):
        module = "example.checks.functional.xlsx.raw_structure.summary_calculation"
        with patch(module + ".recalculate_file", side_effect=lambda path, _: Path(path)), patch(module + ".load_pair", side_effect=fake_summary_load_pair):
            for filename, group in (("US01-01.xlsx", "Подразделение"), ("US01-02.xlsx", "Сценарий ИИ")):
                with self.subTest(filename=filename):
                    result = evaluate("xlsx/raw_structure/summary_calculation", US01_SOURCE, FIXTURES / filename, summary_options(group))
                    self.assertTrue(result.success, result.reason)

    def test_editing_recalculation_uses_mutation_without_libreoffice(self):
        module = "example.checks.functional.xlsx.raw_structure.edit_calculation"
        percentage = dict(
            edit_options("add_column"),
            mode="percentage",
            plan_header="План, запросов",
            fact_header="Факт, запросов",
            deviation_header="Отклонение, шт.",
        )
        linked = dict(
            edit_options("set_value"),
            mode="linked_deviation",
            plan_header="План, запросов",
            fact_header="Факт, запросов",
            deviation_header="Отклонение, шт.",
            expected_value=-40,
            budget_header="Бюджет, тыс. ₽",
            expense_header="Расход, тыс. ₽",
            budget_deviation_header="Отклонение бюджета",
        )
        with patch(module + ".recalculate_file", side_effect=lambda path, _: Path(path)), patch(module + ".load_pair", side_effect=fake_edit_load_pair):
            for filename, options in (("US02-01.xlsx", percentage), ("US02-02.xlsx", linked)):
                with self.subTest(filename=filename):
                    result = evaluate("xlsx/raw_structure/edit_calculation", US02_SOURCE, FIXTURES / filename, options)
                    self.assertTrue(result.success, result.reason)

    def test_invalid_creation_mutants_fail(self):
        cases = [
            ("summary_structure", "A2", "Неизвестная группа"),
            ("summary_formulas", "B2", 80),
            ("source_formulas_preserved", "I2", 0),
        ]
        for check_name, coordinate, value in cases:
            with self.subTest(check=check_name), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "broken.xlsx"
                workbook = load_workbook(FIXTURES / "US01-01.xlsx")
                sheet = "Исходные" if coordinate == "I2" else "Итоги"
                workbook[sheet][coordinate] = value
                workbook.save(path)
                workbook.close()
                if check_name == "source_formulas_preserved":
                    options = {"source_sheet": "Реестр", "column": "Экономия, мин", "expected_count": 480}
                else:
                    options = summary_options("Подразделение")
                result = evaluate("xlsx/raw_structure/" + check_name, US01_SOURCE, path, options)
                self.assertFalse(result.success)

    def test_invalid_editing_mutants_fail(self):
        mutations = [
            ("derived_column_formulas", "US02-01.xlsx", "add_column", "K3", 0.5, None),
            ("workbook_preservation", "US02-02.xlsx", "set_value", "F3", 0, None),
            ("workbook_preservation", "US02-02.xlsx", "set_value", "G3", 999, None),
            ("workbook_preservation", "US02-02.xlsx", "set_value", None, None, "visible"),
        ]
        for check_name, filename, mode, coordinate, value, archive_state in mutations:
            with self.subTest(check=check_name, coordinate=coordinate, archive=archive_state), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "broken.xlsx"
                workbook = load_workbook(FIXTURES / filename)
                if coordinate:
                    workbook["План_факт"][coordinate] = value
                if archive_state:
                    workbook["Архив"].sheet_state = archive_state
                workbook.save(path)
                workbook.close()
                options = edit_options(mode)
                if check_name == "derived_column_formulas":
                    options["percent_decimals"] = 2
                result = evaluate("xlsx/raw_structure/" + check_name, US02_SOURCE, path, options)
                self.assertFalse(result.success)

    def test_expanded_existing_table_is_allowed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "expanded.xlsx"
            workbook = load_workbook(FIXTURES / "US02-01.xlsx")
            workbook["План_факт"].tables["AIPlanVsActual"].ref = "A1:K181"
            workbook.save(path)
            workbook.close()
            result = evaluate("xlsx/raw_structure/workbook_preservation", US02_SOURCE, path, edit_options("add_column"))
            self.assertTrue(result.success, result.reason)


if __name__ == "__main__":
    unittest.main()
