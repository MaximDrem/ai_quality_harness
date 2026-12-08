from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

from example.artifacts import ArtifactCollector
from example.cases import available_scenarios, build_check_list, load_test_cases
from example.checks.functional import _load_handler, run_functional_check
from example.checks.functional.xlsx._xlsx_helpers import file_sha256
from example.checks.processors import get_processor
from example.evaluate import _judge_case
from example.models import Artifact, ArtifactContext, Check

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
    headers = {cell.value: cell.column for cell in worksheet[1]}
    for row in range(2, worksheet.max_row + 1):
        plan = worksheet.cell(row, headers["План, запросов"]).value
        fact = worksheet.cell(row, headers["Факт, запросов"]).value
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
        with patch("example.checks.processors._office.render_office_file", return_value={"correct": True, "photos_path": ["page.png"]}):
            get_processor("xlsx").process(artifact)
        self.assertEqual(artifact.processing_errors, {})
        self.assertEqual(artifact.raw_structure.workbook["План_факт"]["G2"].value, "=F2-E2")
        self.assertEqual(artifact.raw_structure.cached_values["План_факт"]["G2"], -40)
        self.assertEqual(artifact.raw_structure.workbook["Архив"].sheet_state, "hidden")
        self.assertIn('"cached_value": -40', artifact.serialized_raw_structure)
        self.assertEqual(artifact.rendered_photos, ["page.png"])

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
            with patch("example.checks.processors._office.render_office_file", return_value={"correct": False, "photos_path": []}):
                get_processor("xlsx").process(artifact)
            self.assertIn("text", artifact.processing_errors)
            self.assertIn("raw_structure", artifact.processing_errors)


class XlsxScenarioTests(unittest.TestCase):
    def test_scenarios_are_declarative_and_discoverable(self):
        self.assertIn("xlsx_creation", available_scenarios())
        self.assertIn("xlsx_editing", available_scenarios())
        expected = {"xlsx_creation": [12, 12], "xlsx_editing": [9, 7]}
        for scenario, counts in expected.items():
            cases = load_test_cases(scenario=scenario)
            checklists = [build_check_list(case) for case in cases]
            self.assertEqual([len(checks) for checks in checklists], counts)
            for case, checks in zip(cases, checklists):
                self.assertTrue(all(check.kind == "function" for check in checks))
                for check in checks:
                    self.assertTrue(callable(_load_handler(check.handler)))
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
                    "xlsx/raw_structure/summary_alignment",
                    "xlsx/raw_structure/summary_number_formats",
                    "xlsx/raw_structure/summary_compactness",
                    "xlsx/raw_structure/summary_emphasis",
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
        for handler in (
            "summary_formulas",
            "summary_alignment",
            "summary_number_formats",
            "summary_compactness",
            "summary_emphasis",
        ):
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
        for handler in (
            "summary_structure",
            "summary_formulas",
            "summary_alignment",
            "summary_number_formats",
            "summary_compactness",
            "summary_emphasis",
        ):
            result = evaluate(
                "xlsx/raw_structure/" + handler,
                US01_SOURCE,
                path,
                summary_options("Сценарий ИИ"),
                hints,
            )
            self.assertTrue(result.success, result.reason)

    def test_editing_references_pass_preservation_checks(self):
        for filename, mode in (("US02-01.xlsx", "add_column"), ("US02-02.xlsx", "set_value")):
            with self.subTest(filename=filename):
                options = edit_options(mode)
                for handler in (
                    "xlsx/raw_structure/requested_edit",
                    "xlsx/raw_structure/workbook_preservation",
                    "xlsx/raw_structure/source_unmodified",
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
        result = evaluate(
            "xlsx/raw_structure/new_column_style",
            US02_SOURCE,
            FIXTURES / "US02-01.xlsx",
            {
                "sheet": "План_факт",
                "key_header": "Код",
                "target_header": "Выполнение плана, %",
                "reference_header": "Отклонение бюджета",
            },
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
