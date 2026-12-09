"""Offline-тесты выбора judge-профиля по сценарию."""

from __future__ import annotations

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


class DummyChatOpenAI:
    def __init__(self, *args, **kwargs):
        pass

    def with_structured_output(self, *args, **kwargs):
        return self


sys.modules.setdefault("langchain_openai", SimpleNamespace(ChatOpenAI=DummyChatOpenAI))
sys.modules.setdefault("langchain_core.messages", SimpleNamespace(HumanMessage=object))

from example.cases import build_check_list, load_test_cases
from example.checks.functional.xlsx._xlsx_helpers import find_summary
from example.checks.functional.xlsx.layout_resolver import prepare_xlsx_layouts
from example.checks.llm import clear_llm_profile_cache, get_llm_profile
from example.judge.client import judge_text, map_xlsx_layout, select_artifact_path
from example.judge.runner import run_judge
from example.models import Artifact, ArtifactContext, Check, TestCase
from example.processors import get_processor


class LlmProfileTests(unittest.TestCase):
    def tearDown(self):
        clear_llm_profile_cache()

    def test_presentations_alias_uses_presentation_profile(self):
        self.assertIs(get_llm_profile("presentations"), get_llm_profile("presentation"))
        self.assertIn("презентаций", get_llm_profile("presentations").SYSTEM_PROMPT)

    def test_xlsx_aliases_use_shared_structure_profile(self):
        for scenario in ("xlsx_creation", "xlsx_editing"):
            profile = get_llm_profile(scenario)
            self.assertIs(profile, get_llm_profile("xlsx"))
            self.assertIn("локализуешь итоговые таблицы", profile.SYSTEM_PROMPT)
            self.assertTrue(hasattr(profile, "LayoutResult"))

    def test_xlsx_mapping_uses_layout_schema(self):
        profile = get_llm_profile("xlsx_creation")
        verdict = profile.LayoutResult(found=False)
        with patch("example.judge.client._ainvoke_judge", AsyncMock(return_value=verdict)) as invoke:
            result = asyncio.run(map_xlsx_layout('{"sheets": []}', None, {}, "xlsx_creation"))
        self.assertFalse(result.found)
        self.assertEqual(invoke.await_args.args[2], "LayoutResult")

    def test_semantic_mapping_supplies_coordinates_to_functional_checks(self):
        root = Path(__file__).resolve().parents[1]
        case = load_test_cases(scenario="xlsx_creation")[0]
        case.check_list = build_check_list(case)
        source = Artifact(
            path=str(root / "example" / "data" / "xlsx_creation" / "assets" / "US01.xlsx"),
            role="source",
            name="source",
            artifact_type=".xlsx",
        )
        final = Artifact(
            path=str(root / "tests" / "fixtures" / "xlsx" / "US01-01.xlsx"),
            role="final",
            name="workbook",
            artifact_type=".xlsx",
        )
        for artifact in (source, final):
            artifact.raw_structure = get_processor("xlsx").build_raw_structure(artifact)
        summary = final.raw_structure.workbook["Итоги"]
        summary["B1"] = "Число записей"
        summary["C1"] = "Всего запросов"
        summary["D1"] = "Успешных запросов"
        verdict = get_llm_profile("xlsx").LayoutResult(
            found=True,
            sheet="Итоги",
            header_row=1,
            group_column=1,
            count_column=2,
            requests_column=3,
            successful_column=4,
            total_row=8,
        )
        context = ArtifactContext(items=[source, final], processed=True)
        with patch("example.judge.client.map_xlsx_layout", AsyncMock(return_value=verdict)) as mapper:
            asyncio.run(prepare_xlsx_layouts(case, context))
        self.assertEqual(mapper.await_count, 1)
        self.assertEqual(final.structure_hints["summary"]["header_row"], 1)
        options = next(check.options for check in case.check_list if (check.handler or "").endswith("/summary_structure"))
        layout = find_summary(source, final, options)
        self.assertEqual(len(layout.group_rows), 6)

    def test_artifact_selection_uses_structured_schema_and_validates_path(self):
        verdict = SimpleNamespace(found=True, selected_path="US02.xlsx")
        with patch("example.judge.client._ainvoke_judge", AsyncMock(return_value=verdict)) as invoke:
            result = asyncio.run(select_artifact_path("message", None, ["US02.xlsx", "US02_original.xlsx"]))
        self.assertEqual(result, "US02.xlsx")
        self.assertEqual(invoke.await_args.args[1:], ("artifact_selection", "ArtifactSelectionResult"))

    def test_custom_profile_is_loaded_without_runner_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory) / "sample_profile"
            package.mkdir()
            (package / "__init__.py").write_text(
                "from pydantic import BaseModel\n"
                "class JudgeResult(BaseModel):\n"
                "    success: str\n"
                "    reason: str\n"
                "SYSTEM_PROMPT = 'CUSTOM SYSTEM'\n"
                "def build_text_prompt(agent_text, user_instruction, check_instruction):\n"
                "    return 'CUSTOM TEXT: ' + agent_text\n"
                "def build_vision_prompt(user_instruction, check_instruction, number_of_images):\n"
                "    return 'CUSTOM VISION'\n",
                encoding="utf-8",
            )
            with patch("example.checks.llm.__path__", [directory]):
                clear_llm_profile_cache()
                profile = get_llm_profile("sample_profile")
                self.assertEqual(profile.SYSTEM_PROMPT, "CUSTOM SYSTEM")
                verdict = SimpleNamespace(success=True, reason="ok")
                with patch("example.judge.client._ainvoke_judge", AsyncMock(return_value=verdict)) as invoke:
                    result = asyncio.run(
                        judge_text("agent output", None, "check", scenario="sample_profile")
                    )
                self.assertTrue(result.success)
                messages = invoke.await_args.args[0]
                self.assertEqual(messages[0], ("system", "CUSTOM SYSTEM"))
                self.assertEqual(messages[1], ("human", "CUSTOM TEXT: agent output"))

    def test_runner_forwards_case_scenario(self):
        artifact = Artifact(path=None, role="final_message", kind="message", name="final_message", text="answer")
        check = Check(text="check", kind="llm", input="text", artifacts=["final_message"])
        case = TestCase(
            id="sample",
            user_phrase="test",
            skill="demo",
            artifact_type="",
            scenario="sample_profile",
            check_list=[check],
        )
        verdict = SimpleNamespace(success=True, reason="ok")
        with patch("example.judge.runner.judge_text", AsyncMock(return_value=verdict)) as judge:
            asyncio.run(run_judge(case, ArtifactContext(items=[artifact], processed=True)))
        self.assertEqual(judge.await_args.kwargs["scenario"], "sample_profile")

    def test_missing_profile_has_clear_error(self):
        with self.assertRaisesRegex(ValueError, "не найден"):
            get_llm_profile("missing_profile")


if __name__ == "__main__":
    unittest.main()
