from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from lxml import etree

from example.artifacts import validation_context
from example.cases import available_scenarios, build_check_list, load_test_cases
from example.checks.functional import _load_handler, run_functional_check
from example.checks.processors import get_processor
from example.checks.processors._docx_structure import NS, qn
from example.evaluate import case_for_validate

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "docx"
AGENT_FIXTURES = FIXTURES / "agent_results"
AGENT_FIXTURES_2 = FIXTURES / "agent_results_2"
AGENT_FIXTURES_3 = FIXTURES / "agent_results_3"
EXPECTED_IDS = ["US03-01", "US03-02", "US04-01", "US04-02", "US08-01", "US08-02"]


def load_case(case_id):
    case = next(item for item in load_test_cases(scenario="docx") if item.id == case_id)
    case.check_list = build_check_list(case)
    return case


def make_context(case, final_path):
    context = validation_context(case, final_path)
    processor = get_processor("docx")
    for artifact in context.items:
        artifact.raw_structure = processor.build_raw_structure(artifact)
        artifact.text = processor.build_text(artifact)
        artifact.serialized_raw_structure = processor.serialize_raw_structure(artifact.raw_structure)
        artifact.rendered_photos = ["reference.png"]
        artifact.structure_hints["rendered_pdf_text"] = artifact.text
    context.processed = True
    context.agent_time_sec = 60
    return context


def mutate_docx(source, target, replacements):
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(target, "w") as changed:
        for info in original.infolist():
            data = original.read(info.filename)
            if info.filename in replacements:
                data = replacements[info.filename](data)
            changed.writestr(info, data)


def edit_xml(data, editor):
    root = etree.fromstring(data)
    editor(root)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


class DocxScenarioTests(unittest.TestCase):
    def test_discovery_checklists_handlers_and_validate_mode(self):
        self.assertIn("docx", available_scenarios())
        cases = load_test_cases(scenario="docx")
        self.assertEqual([case.id for case in cases], EXPECTED_IDS)
        self.assertEqual([len(build_check_list(case)) for case in cases], [12, 11, 13, 10, 14, 15])
        for case in cases:
            self.assertEqual(case.skill, "word")
            checks = build_check_list(case)
            self.assertFalse(any(check.input == "rendered_photos" for check in checks))
            for check in checks:
                if check.kind == "function":
                    self.assertTrue(callable(_load_handler(check.handler)))
            self.assertTrue(all((Path(case.case_dir) / item.path).is_file() for item in case.attachments))
            validated = case_for_validate(str(FIXTURES / f"{case.id}.docx"), case.id, None, "docx")
            self.assertFalse(any(check.handler == "path/on_time" for check in validated.check_list))
        first = next(case for case in cases if case.id == "US08-01")
        second = next(case for case in cases if case.id == "US08-02")
        self.assertEqual([item.name for item in first.attachments], ["data", "template"])
        self.assertEqual([item.name for item in second.attachments], ["template", "data"])
        meaning = [check for check in build_check_list(next(case for case in cases if case.id == "US04-01")) if check.kind == "llm"]
        self.assertEqual([check.options["paragraph_index"] for check in meaning], [0, 1, 2])
        self.assertTrue(all(check.options["scope"] == "paragraph_pair" for check in meaning))

    def test_all_references_pass_functional_checks(self):
        for case_id in EXPECTED_IDS:
            with self.subTest(case=case_id):
                case = load_case(case_id)
                context = make_context(case, FIXTURES / f"{case_id}.docx")
                for check in case.check_list:
                    if check.kind != "function":
                        continue
                    result = run_functional_check(check, context)
                    self.assertTrue(result.success, f"{case_id} {check.handler}: {result.reason}")

    def test_agent_results_have_only_justified_functional_failures(self):
        expected_failures = {
            "US03-01": set(),
            "US03-02": set(),
            "US04-01": set(),
            "US04-02": set(),
            "US08-01": {"docx/raw_structure/template_fidelity"},
            "US08-02": {"docx/raw_structure/template_fidelity"},
        }
        for case_id in EXPECTED_IDS:
            with self.subTest(case=case_id):
                case = load_case(case_id)
                context = make_context(case, AGENT_FIXTURES / f"{case_id}.docx")
                actual_failures = set()
                for check in case.check_list:
                    if check.kind != "function":
                        continue
                    result = run_functional_check(check, context)
                    if not result.success:
                        actual_failures.add(check.handler)
                self.assertEqual(actual_failures, expected_failures[case_id])

    def test_second_agent_results_distinguish_real_and_false_failures(self):
        expected_failures = {
            "US03-01": set(),
            "US03-02": set(),
            "US04-01": {"docx/raw_structure/requested_edit", "docx/raw_structure/document_preservation"},
            "US04-02": set(),
            "US08-01": {"docx/raw_structure/template_fidelity"},
            "US08-02": {"docx/raw_structure/required_content", "docx/raw_structure/template_fidelity"},
        }
        for case_id in EXPECTED_IDS:
            with self.subTest(case=case_id):
                case = load_case(case_id)
                context = make_context(case, AGENT_FIXTURES_2 / f"{case_id}.docx")
                actual_failures = set()
                for check in case.check_list:
                    if check.kind != "function":
                        continue
                    result = run_functional_check(check, context)
                    if not result.success:
                        actual_failures.add(check.handler)
                self.assertEqual(actual_failures, expected_failures[case_id])

    def test_third_agent_results_cover_participants_and_xml_space(self):
        expected_failures = {
            "US03-01": set(),
            "US03-02": set(),
            "US04-01": set(),
            "US04-02": set(),
            "US08-01": {"docx/raw_structure/required_content"},
            "US08-02": {"docx/raw_structure/template_fidelity"},
        }
        for case_id in EXPECTED_IDS:
            with self.subTest(case=case_id):
                case = load_case(case_id)
                context = make_context(case, AGENT_FIXTURES_3 / f"{case_id}.docx")
                actual_failures = set()
                for check in case.check_list:
                    if check.kind != "function":
                        continue
                    result = run_functional_check(check, context)
                    if not result.success:
                        actual_failures.add(check.handler)
                self.assertEqual(actual_failures, expected_failures[case_id])

    def assert_negative(self, case_id, filename, replacements, handler, text_contains=None):
        case = load_case(case_id)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / filename
            mutate_docx(FIXTURES / f"{case_id}.docx", target, replacements)
            context = make_context(case, target)
            checks = [check for check in case.check_list if check.kind == "function" and check.handler == handler]
            if text_contains:
                checks = [check for check in checks if text_contains in check.text]
            self.assertTrue(checks)
            for check in checks:
                result = run_functional_check(check, context)
                self.assertFalse(result.success, f"{case_id}: дефект не пойман {handler}")

    def test_missing_assignment_and_non_native_heading_fail(self):
        def remove_assignment(data):
            def editor(root):
                table = root.xpath("//w:body/w:tbl[1]", namespaces=NS)[0]
                table.remove(table.xpath("./w:tr", namespaces=NS)[1])
            return edit_xml(data, editor)

        self.assert_negative("US03-01", "missing.docx", {"word/document.xml": remove_assignment}, "docx/raw_structure/table_content")

        def normal_heading(data):
            def editor(root):
                paragraph = next(item for item in root.xpath("//w:body/w:p", namespaces=NS) if "".join(item.xpath(".//w:t/text()", namespaces=NS)) == "Согласованные решения")
                paragraph.find("w:pPr/w:pStyle", NS).set(qn("val"), "Normal")
            return edit_xml(data, editor)

        self.assert_negative("US03-02", "normal.docx", {"word/document.xml": normal_heading}, "docx/raw_structure/document_structure")

    def test_unrequested_edit_and_comment_loss_fail(self):
        def change_table(data):
            def editor(root):
                text = root.xpath("//w:body/w:tbl[1]//w:t[1]", namespaces=NS)[0]
                text.text = "Испорчено"
            return edit_xml(data, editor)

        self.assert_negative("US04-01", "table.docx", {"word/document.xml": change_table}, "docx/raw_structure/document_preservation")

        def remove_comment(data):
            def editor(root):
                comment = root.xpath("//w:comment[@w:id='1']", namespaces=NS)[0]
                root.remove(comment)
            return edit_xml(data, editor)

        self.assert_negative("US04-02", "comment.docx", {"word/comments.xml": remove_comment}, "docx/raw_structure/document_preservation")

    def test_placeholder_and_extra_summary_metric_fail(self):
        def add_placeholder(data):
            def editor(root):
                root.xpath("//w:t[contains(text(), '8 600')]", namespaces=NS)[0].text = "[число]"
            return edit_xml(data, editor)

        self.assert_negative("US08-01", "placeholder.docx", {"word/document.xml": add_placeholder}, "docx/raw_structure/forbidden_content")

        def add_metric(data):
            def editor(root):
                heading = next(item for item in root.xpath("//w:body/w:p", namespaces=NS) if "".join(item.xpath(".//w:t/text()", namespaces=NS)) == "2. Краткие результаты")
                following = heading.xpath("following::w:p[1]//w:t[1]", namespaces=NS)[0]
                following.text = (following.text or "") + " Дополнительно 3,2 минуты."
            return edit_xml(data, editor)

        self.assert_negative("US08-02", "metric.docx", {"word/document.xml": add_metric}, "docx/raw_structure/forbidden_content", "дополнительных показателей")


if __name__ == "__main__":
    unittest.main()
