from types import SimpleNamespace

import pytest

from src import ai
from src.config import Config, set_config_override
from src.ai import (
    TranscriptAnalysis,
    TranscriptSegment,
    ViralityAnalysis,
    build_duration_preferences,
    build_transcript_analysis_prompt,
    transcript_analysis_system_prompt,
)


def test_system_prompt_enforces_grounding_rules():
    assert "extraction and ranking, not creative rewriting" in (
        transcript_analysis_system_prompt
    )
    assert "Never invent facts, tone, context, or transitions" in (
        transcript_analysis_system_prompt
    )
    assert "Each selected segment must map to one contiguous range" in (
        transcript_analysis_system_prompt
    )
    assert "Do not judge, moralize, or downgrade a segment" in (
        transcript_analysis_system_prompt
    )


def test_build_transcript_analysis_prompt_requires_transcript_fidelity():
    prompt = build_transcript_analysis_prompt(
        transcript="[00:12 - 00:21] A strong opening line"
    )

    assert "Do not fabricate or embellish content." in prompt
    assert "Do not merge separate non-contiguous moments into one segment." in prompt
    assert "If there is a tradeoff between \"viral\" and \"accurate\", choose accuracy." in prompt
    assert "Do not reject or penalize a segment simply because of the subject matter" in prompt
    assert "[00:12 - 00:21] A strong opening line" in prompt


def test_build_transcript_analysis_prompt_mentions_broll_only_when_enabled():
    without_broll = build_transcript_analysis_prompt(
        transcript="[00:12 - 00:21] A strong opening line"
    )
    with_broll = build_transcript_analysis_prompt(
        transcript="[00:12 - 00:21] A strong opening line",
        include_broll=True,
    )

    assert "B-roll opportunities" not in without_broll
    assert "B-roll opportunities" in with_broll


def test_build_duration_preferences_keep_long_targets_as_soft_preference():
    preferred, minimum, maximum = build_duration_preferences(90)

    assert preferred == 90
    assert minimum == 54
    assert maximum >= 120


@pytest.mark.asyncio
async def test_transcript_analysis_retries_with_relaxed_duration_when_first_pass_is_too_short(
    monkeypatch,
):
    short_segment = TranscriptSegment(
        start_time="00:10",
        end_time="00:20",
        text="Phrase courte mais valide pour un essai de clipping.",
        relevance_score=0.82,
        reasoning="Premier passage trop court.",
        virality=ViralityAnalysis(
            hook_score=18,
            engagement_score=18,
            value_score=17,
            shareability_score=16,
            total_score=69,
            hook_type="statement",
            virality_reasoning="Correct mais trop bref.",
        ),
    )
    relaxed_segment = TranscriptSegment(
        start_time="00:20",
        end_time="00:55",
        text="Passage plus long avec un hook clair, un développement cohérent et une chute suffisante pour produire un clip exploitable.",
        relevance_score=0.93,
        reasoning="Deuxième passage plus solide.",
        virality=ViralityAnalysis(
            hook_score=22,
            engagement_score=21,
            value_score=20,
            shareability_score=19,
            total_score=82,
            hook_type="statement",
            virality_reasoning="Bonne accroche et payoff correct.",
        ),
    )

    analyses = [
        TranscriptAnalysis(
            most_relevant_segments=[short_segment],
            summary="Premier essai",
            key_topics=["test"],
            broll_opportunities=None,
        ),
        TranscriptAnalysis(
            most_relevant_segments=[relaxed_segment],
            summary="Deuxième essai",
            key_topics=["test"],
            broll_opportunities=None,
        ),
    ]

    class FakeAgent:
        def __init__(self, payloads):
            self.payloads = payloads
            self.calls = 0

        async def run(self, _prompt):
            payload = self.payloads[self.calls]
            self.calls += 1
            return SimpleNamespace(data=payload)

    fake_agent = FakeAgent(analyses)
    monkeypatch.setattr(ai, "get_transcript_agent", lambda: fake_agent)

    result = await ai.get_most_relevant_parts_by_transcript(
        transcript="[00:10 - 00:20] Court\n[00:20 - 00:55] Long",
        target_duration_seconds=90,
    )

    assert fake_agent.calls == 2
    assert len(result.most_relevant_segments) == 1
    assert result.most_relevant_segments[0].start_time == "00:20"


def test_long_ollama_transcript_bypasses_llm_analysis():
    config = Config()
    config.llm = "ollama:llama3.2:3b"
    config.llm_analysis_enable_heuristic_fallback = True
    config.ollama_analysis_max_transcript_chars = 100
    set_config_override(config)

    try:
        assert ai._should_bypass_llm_analysis(
            "[00:00 - 00:20] " + ("mot " * 60),
            target_duration_seconds=75,
        )
    finally:
        set_config_override(None)


@pytest.mark.asyncio
async def test_ollama_analysis_falls_back_to_heuristics_on_timeout(monkeypatch):
    config = Config()
    config.llm = "ollama:llama3.2:3b"
    config.llm_analysis_enable_heuristic_fallback = True
    config.ollama_analysis_max_transcript_chars = 10_000
    config.llm_analysis_timeout_seconds = 1
    set_config_override(config)

    async def fake_run_once(**_kwargs):
        raise TimeoutError("analysis timed out")

    monkeypatch.setattr(ai, "_run_transcript_analysis_once", fake_run_once)
    monkeypatch.setattr(ai, "get_transcript_agent", lambda: object())

    transcript = "\n".join(
        [
            "[00:00 - 00:18] Pourquoi personne ne parle de cette erreur critique ?",
            "[00:18 - 00:36] Parce que le vrai problème apparaît seulement quand tout semble déjà fonctionner.",
            "[00:36 - 00:54] Et c'est précisément ce détail qui fait perdre du temps et de l'argent.",
            "[00:54 - 01:12] La plupart des gens regardent au mauvais endroit et ratent le signal évident.",
            "[01:12 - 01:30] Je vais te montrer exactement quoi vérifier avant qu'il soit trop tard.",
        ]
    )

    try:
        result = await ai.get_most_relevant_parts_by_transcript(
            transcript=transcript,
            target_duration_seconds=60,
        )
    finally:
        set_config_override(None)

    assert result.most_relevant_segments
    assert result.summary
    assert result.most_relevant_segments[0].virality.total_score > 0
