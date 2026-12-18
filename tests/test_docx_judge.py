from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from pydantic import ValidationError


class DummyChatOpenAI:
    def __init__(self, *args, **kwargs):
        pass

    def with_structured_output(self, *args, **kwargs):
        return self


sys.modules.setdefault("langchain_openai", SimpleNamespace(ChatOpenAI=DummyChatOpenAI))
sys.modules.setdefault("langchain_core.messages", SimpleNamespace(HumanMessage=object))

from example.checks.llm import get_llm_profile
from example.checks.llm.docx import (
    GROUNDING_SYSTEM_PROMPT,
    GroundingResult,
    JudgeResult,
    SYSTEM_PROMPT,
    build_scoped_input,
    build_text_prompt,
    build_vision_prompt,
)
from example.judge.client import _validate_grounding_result
from example.judge.runner import _is_pass, run_judge
from example.models import Artifact, ArtifactContext, Check, TestCase


class DocxJudgeSchemaTests(unittest.TestCase):
    def test_schema_is_strict_and_runner_compatible(self):
        passed = JudgeResult(success="True", reason="Явное нарушение не подтверждено.")
        failed = JudgeResult(success="failed", reason="Нарушение: «лишний текст».")
        self.assertTrue(_is_pass(passed))
        self.assertFalse(_is_pass(failed))
        for value in ("true", "failed ", "PASS", True, False):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                JudgeResult(success=value, reason="Короткая причина.")
        with self.assertRaises(ValidationError):
            JudgeResult(success="True", reason="x" * 301)

    def test_grounding_schema_normalizes_pass_and_requires_failure_evidence(self):
        passed = GroundingResult(
            success="True",
            reason="Нарушений нет",
            document_quote="NO_MATCH",
            source_quote="NO_MATCH",
        )
        self.assertEqual(passed.document_quote, "")
        self.assertEqual(passed.source_quote, "")
        with self.assertRaises(ValidationError):
            GroundingResult(success="failed", reason="Нет доказательств")
        failed = GroundingResult(
            success="failed",
            reason="Добавлено событие",
            document_quote="И. Петров выполнит проверку",
            source_quote="NO_MATCH",
        )
        _validate_grounding_result(failed, "=== document ===\nИ. Петров выполнит проверку")
        with self.assertRaisesRegex(ValueError, "document_quote"):
            _validate_grounding_result(failed, "=== document ===\nДругой текст")
        self.assertIn("Пример PASS", GROUNDING_SYSTEM_PROMPT)
        self.assertIn("риск", GROUNDING_SYSTEM_PROMPT)

    def test_prompt_targets_one_factor_and_disables_vision(self):
        self.assertIn("Одна проверка измеряет один фактор", SYSTEM_PROMPT)
        self.assertIn("точную цитату", SYSTEM_PROMPT)
        prompt = build_text_prompt("SOURCE:\nA\n\nFINAL:\nB", "Запрос", "FAILED, если изменён смысл")
        self.assertIn("CHECK_INSTRUCTION", prompt)
        self.assertIn("FAILED, если изменён смысл", prompt)
        self.assertIn("SOURCE:\nA\n\nFINAL:\nB", prompt)
        with self.assertRaisesRegex(ValueError, "только текстовый"):
            build_vision_prompt(None, "check", 1)
        self.assertIs(get_llm_profile("docx").JudgeResult, JudgeResult)


class DocxJudgeScopeTests(unittest.TestCase):
    def test_paragraph_pair_uses_exact_heading_and_same_zero_based_index(self):
        source = Artifact(
            path="/source.docx",
            role="source",
            name="source",
            raw_structure=SimpleNamespace(
                blocks=[
                    SimpleNamespace(
                        kind="paragraph",
                        data={"text": "2. Раздел", "heading": True},
                    ),
                    SimpleNamespace(
                        kind="paragraph",
                        data=SimpleNamespace(text="source first", style_id="Normal"),
                    ),
                    SimpleNamespace(kind="table", data={"rows": [["ignored"]]}),
                    SimpleNamespace(
                        kind="paragraph",
                        data={"text": "source second", "style_name": "Normal"},
                    ),
                    SimpleNamespace(
                        kind="paragraph",
                        data={"text": "3. Раздел", "style_id": "Heading1"},
                    ),
                    SimpleNamespace(kind="paragraph", data={"text": "outside"}),
                ]
            ),
        )
        final = Artifact(
            path="/final.docx",
            role="final",
            name="final",
            raw_structure={
                "blocks": [
                    {
                        "kind": "paragraph",
                        "data": {"text": "2. Раздел", "style_name": "Heading 1"},
                    },
                    {"kind": "paragraph", "data": {"text": "final first"}},
                    {"kind": "paragraph", "data": {"text": "final second"}},
                    {
                        "kind": "paragraph",
                        "data": {"text": "3. Раздел", "style_id": "Heading1"},
                    },
                    {"kind": "paragraph", "data": {"text": "changed outside"}},
                ]
            },
        )
        text, source_label = build_scoped_input(
            [final, source],
            {"scope": "paragraph_pair", "heading": "2. Раздел", "paragraph_index": 1},
        )
        self.assertEqual(text, "SOURCE:\nsource second\n\nFINAL:\nfinal second")
        self.assertNotIn("outside", text)
        self.assertNotIn("ignored", text)
        self.assertIn("scope=paragraph_pair", source_label)

    def test_paragraph_pair_rejects_inexact_heading_and_invalid_index(self):
        structure = {
            "blocks": [
                {"kind": "paragraph", "data": {"text": "Раздел", "heading": True}},
                {"kind": "paragraph", "data": {"text": "body"}},
            ]
        }
        selected = [
            Artifact(path=None, role="source", raw_structure=structure),
            Artifact(path=None, role="final", raw_structure=structure),
        ]
        for options in (
            {"scope": "paragraph_pair", "heading": "раздел", "paragraph_index": 0},
            {"scope": "paragraph_pair", "heading": "Раздел", "paragraph_index": -1},
            {"scope": "paragraph_pair", "heading": "Раздел", "paragraph_index": 1},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                build_scoped_input(selected, options)

    def test_whole_documents_uses_only_selected_names_and_text(self):
        selected = [
            Artifact(path="/private/source.docx", role="source", name="source", text="Source full"),
            Artifact(path="/private/final.docx", role="final", name="report", text="Final full"),
        ]
        text, source_label = build_scoped_input(selected, {"scope": "whole_documents"})
        self.assertEqual(text, "--- source ---\nSource full\n\n--- report ---\nFinal full")
        self.assertNotIn("/private/", text)
        self.assertNotIn("template", text)
        self.assertEqual(source_label, "scope=whole_documents; artifacts=2")
        with self.assertRaisesRegex(ValueError, "Неподдерживаемый scope"):
            build_scoped_input(selected, {"scope": "unknown"})


class DocxSectionPairTests(unittest.TestCase):
    def test_section_pairs_include_only_matching_source_and_final_sections(self):
        from example.checks.processors import get_processor

        root = Path(__file__).resolve().parents[1]
        processor = get_processor("docx")
        source = SimpleNamespace(name="source", role="source", path=str(root / "example/data/docx/assets/US03.docx"), structure_hints={})
        final = SimpleNamespace(name="document", role="final", path=str(root / "tests/fixtures/docx/agent_results/US03-01.docx"), structure_hints={})
        source.raw_structure = processor.build_raw_structure(source)
        final.raw_structure = processor.build_raw_structure(final)
        text, _ = build_scoped_input([source, final], {
            "scope": "section_pairs",
            "section_pairs": [
                {"source": "Согласованные решения", "document": ["Решения", "Согласованные решения"]},
                {"source": "Вопросы без решения", "document": ["Открытые вопросы", "Вопросы без решения"]},
            ],
        })
        self.assertIn("Приоритет до следующего совещания", text)
        self.assertIn("особо длинных документов", text)
        self.assertNotIn("Составить список проблемных запросов", text)
        self.assertNotIn("Пилот охватывает шесть подразделений", text)


class DocxJudgeRunnerTests(unittest.TestCase):
    def test_runner_uses_scoped_hook_without_network(self):
        source = Artifact(path="/source.docx", role="source", name="source", text="Source full")
        final = Artifact(path="/final.docx", role="final", name="final", text="Final full")
        check = Check(
            text="FAILED, если потерян текст",
            kind="llm",
            input="text",
            artifacts=["source", "final"],
            options={"scope": "whole_documents"},
            use_user_phrase=False,
        )
        case = TestCase(
            id="docx",
            user_phrase="Проверь",
            skill="docx",
            artifact_type=".docx",
            scenario="docx",
            check_list=[check],
        )
        verdict = JudgeResult(success="True", reason="Явное нарушение не подтверждено.")
        with patch("example.judge.runner.judge_text", AsyncMock(return_value=verdict)) as judge:
            results = asyncio.run(
                run_judge(case, ArtifactContext(items=[source, final], processed=True))
            )
        self.assertEqual(
            judge.await_args.kwargs["agent_text"],
            "--- source ---\nSource full\n\n--- final ---\nFinal full",
        )
        self.assertEqual(judge.await_args.kwargs["scenario"], "docx")
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].success)
        self.assertEqual(results[0].source, "scope=whole_documents; artifacts=2")

    def test_runner_selects_grounding_schema_and_appends_evidence(self):
        source = Artifact(path=None, role="source", name="source", text="Исходный текст")
        final = Artifact(path=None, role="final", name="final", text="И. Петров выполнит проверку")
        check = Check(
            text="FAILED, если добавлен факт",
            kind="llm",
            input="text",
            artifacts=["source", "final"],
            options={"scope": "whole_documents", "judge_schema": "GroundingResult"},
        )
        case = TestCase(id="docx", user_phrase="Проверь", scenario="docx", skill="word", artifact_type=".docx", check_list=[check])
        verdict = GroundingResult(
            success="failed",
            reason="Добавлено действие",
            document_quote="И. Петров выполнит проверку",
            source_quote="NO_MATCH",
        )
        with patch("example.judge.runner.judge_text", AsyncMock(return_value=verdict)) as judge:
            results = asyncio.run(run_judge(case, ArtifactContext(items=[source, final], processed=True)))
        self.assertEqual(judge.await_args.kwargs["schema_name"], "GroundingResult")
        self.assertFalse(results[0].success)
        self.assertIn("И. Петров выполнит проверку", results[0].reason)
        self.assertIn("NO_MATCH", results[0].reason)

    def test_scope_option_does_not_change_profiles_without_hook(self):
        artifact = Artifact(path=None, role="final", name="final", text="body")
        check = Check(
            text="check",
            kind="llm",
            input="text",
            artifacts=["final"],
            options={"scope": "whole_documents"},
            use_user_phrase=False,
        )
        case = TestCase(
            id="presentation",
            user_phrase="",
            skill="demo",
            artifact_type=".pptx",
            scenario="presentation",
            check_list=[check],
        )
        verdict = SimpleNamespace(success="True", reason="ok")
        with patch("example.judge.runner.judge_text", AsyncMock(return_value=verdict)) as judge:
            result = asyncio.run(
                run_judge(case, ArtifactContext(items=[artifact], processed=True))
            )[0]
        self.assertEqual(judge.await_args.kwargs["agent_text"], "--- final ---\nbody")
        self.assertTrue(result.source.startswith("текст:"))


if __name__ == "__main__":
    unittest.main()
