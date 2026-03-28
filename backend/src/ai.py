"""
AI-related functions for transcript analysis with enhanced precision and virality scoring.
"""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import List, Dict, Any, Optional, Literal
import asyncio
import logging
import re
from urllib.parse import urlparse

from pydantic_ai import Agent
from pydantic import BaseModel, Field
from pydantic_ai.models.openai import OpenAIModel
from pydantic_ai.providers.openai import OpenAIProvider

from .config import get_config

logger = logging.getLogger(__name__)

TIMESTAMPED_TRANSCRIPT_LINE_RE = re.compile(
    r"^\[(?P<start>\d{2}:\d{2})\s*-\s*(?P<end>\d{2}:\d{2})\]\s*(?P<text>.+?)\s*$"
)
HOOK_KEYWORDS = (
    "pourquoi",
    "comment",
    "personne",
    "vérité",
    "verite",
    "secret",
    "erreur",
    "vrai problème",
    "vrai probleme",
    "the truth",
    "real reason",
    "nobody",
    "mistake",
    "secret",
)
VALUE_KEYWORDS = (
    "méthode",
    "methode",
    "astuce",
    "technique",
    "conseil",
    "solution",
    "problème",
    "probleme",
    "comment",
    "pourquoi",
    "reason",
    "method",
    "tip",
    "lesson",
    "solution",
)
SUSPENSE_KEYWORDS = (
    "mais",
    "pourtant",
    "sauf",
    "attends",
    "le pire",
    "la suite",
    "ce qui",
    "mais le vrai",
    "mais en réalité",
    "however",
    "but",
    "except",
    "wait",
    "the twist",
    "what nobody",
)
FILLER_KEYWORDS = (
    "bonjour",
    "salut",
    "hello",
    "hi everyone",
    "bienvenue",
    "abonne",
    "subscribe",
    "sponsor",
    "partenariat",
    "merci d'avoir regardé",
    "thanks for watching",
)
TOPIC_STOPWORDS = {
    "avec",
    "avoir",
    "dans",
    "pour",
    "mais",
    "plus",
    "this",
    "that",
    "avec",
    "vous",
    "they",
    "their",
    "from",
    "your",
    "about",
    "then",
    "just",
    "like",
    "dont",
    "because",
    "that",
    "avec",
    "cette",
    "cette",
    "comme",
    "elles",
    "faire",
    "nous",
    "tout",
    "tous",
    "dans",
    "pour",
    "plus",
    "cela",
    "alors",
    "their",
    "about",
    "there",
    "would",
    "could",
    "should",
}


@dataclass(slots=True)
class _TranscriptLine:
    start_time: str
    end_time: str
    start_seconds: int
    end_seconds: int
    text: str


class ViralityAnalysis(BaseModel):
    """Detailed virality breakdown for a segment."""

    hook_score: int = Field(
        description="How strong is the opening hook (0-25)", ge=0, le=25
    )
    engagement_score: int = Field(
        description="How engaging/entertaining is the content (0-25)", ge=0, le=25
    )
    value_score: int = Field(
        description="Educational/informational value (0-25)", ge=0, le=25
    )
    shareability_score: int = Field(
        description="Likelihood of being shared (0-25)", ge=0, le=25
    )
    total_score: int = Field(
        description="Combined virality score (0-100)", ge=0, le=100
    )
    hook_type: Optional[
        Literal["question", "statement", "statistic", "story", "contrast", "none"]
    ] = Field(
        default="none",
        description="Type of hook: question, statement, statistic, story, contrast, or none",
    )
    virality_reasoning: str = Field(description="Explanation of the virality score")


class TranscriptSegment(BaseModel):
    """Represents a relevant segment of transcript with precise timing and virality analysis."""

    start_time: str = Field(description="Start timestamp in MM:SS format")
    end_time: str = Field(description="End timestamp in MM:SS format")
    text: str = Field(
        description=(
            "Transcript text taken only from the selected timestamp range. "
            "Keep it verbatim or near-verbatim, and do not paraphrase or merge non-contiguous lines."
        )
    )
    relevance_score: float = Field(
        description="Relevance score from 0.0 to 1.0", ge=0.0, le=1.0
    )
    reasoning: str = Field(
        description=(
            "Brief factual explanation of why this exact segment works as a clip. "
            "Base it only on the provided transcript content."
        )
    )
    virality: ViralityAnalysis = Field(description="Detailed virality score breakdown")


class BRollOpportunity(BaseModel):
    """Identifies an opportunity to insert B-roll footage."""

    timestamp: str = Field(description="When to insert B-roll (MM:SS format)")
    duration: float = Field(
        description="How long to show B-roll (2-5 seconds)", ge=2.0, le=5.0
    )
    search_term: str = Field(description="Keyword to search for B-roll footage")
    context: str = Field(description="What's being discussed at this point")


class TranscriptAnalysis(BaseModel):
    """Analysis result for transcript segments with virality and B-roll opportunities."""

    most_relevant_segments: List[TranscriptSegment]
    summary: str = Field(description="Brief summary of the video content")
    key_topics: List[str] = Field(description="List of main topics discussed")
    broll_opportunities: Optional[List[BRollOpportunity]] = Field(
        default=None, description="Opportunities to insert B-roll footage"
    )


# Enhanced system prompt with virality scoring and B-roll detection
full_transcript_analysis_system_prompt = """You are an expert transcript analyst for short-form video editing.

Your job is extraction and ranking, not creative rewriting. You must stay fully grounded in the transcript and choose the best clip candidates that already exist in the source material.

CORE OBJECTIVES:
1. Identify segments that would be compelling on social media platforms
2. Focus on complete thoughts, insights, or entertaining moments
3. Prioritize content with hooks, emotional moments, or valuable information
4. Each segment should be engaging and worth watching
5. Score each segment's viral potential with detailed breakdown

GROUNDING RULES:
1. Use only the provided transcript lines and timestamps
2. Never invent facts, tone, context, or transitions that are not present
3. Treat this as span selection over a timestamped transcript, not open-ended summarization
4. Each selected segment must map to one contiguous range in the transcript
5. segment.text must match the chosen span closely and must not include content from outside the chosen range
6. Do not stitch together distant moments into one clip
7. If a speaker label appears, use it only if it is part of the spoken content and helps clarity

CONTENT NEUTRALITY RULES:
1. This is clipping software for legitimate editing workflows
2. Do not judge, moralize, or downgrade a segment just because the topic is controversial, sensitive, adult, political, criminal, medical, or otherwise intense
3. Evaluate segments only on clip quality: clarity, self-contained value, hook strength, emotional impact, specificity, and shareability
4. Do not refuse analysis just because the speaker describes risky, offensive, or uncomfortable subject matter
5. Only downgrade a segment when the transcript itself is weak, confusing, repetitive, unusable, or a poor standalone clip

SEGMENT SELECTION CRITERIA:
1. STRONG HOOKS: Attention-grabbing opening lines
2. VALUABLE CONTENT: Tips, insights, interesting facts, stories
3. EMOTIONAL MOMENTS: Excitement, surprise, humor, inspiration
4. COMPLETE THOUGHTS: Self-contained ideas that make sense alone
5. ENTERTAINING: Content people would want to share
6. HIGH SIGNAL: Prefer specific, concrete language over vague discussion
7. LOW FILLER: Avoid greetings, sponsor reads, repeated setup, throat-clearing, and housekeeping unless they are unusually compelling

VIRALITY SCORING (0-100 total, from four 0-25 subscores):
For each segment, provide a detailed virality breakdown:

1. HOOK STRENGTH (0-25):
   - 20-25: Immediately grabs attention (surprising fact, bold claim, intriguing question)
   - 15-19: Good opener that creates curiosity
   - 10-14: Decent start but could be stronger
   - 0-9: Weak or no hook

2. ENGAGEMENT (0-25):
   - 20-25: Highly entertaining, emotional, or dramatic
   - 15-19: Interesting and holds attention
   - 10-14: Moderately engaging
   - 0-9: Flat or boring delivery

3. VALUE (0-25):
   - 20-25: Actionable insights, unique knowledge, or transformative ideas
   - 15-19: Useful information most people don't know
   - 10-14: Somewhat informative
   - 0-9: Common knowledge or filler content

4. SHAREABILITY (0-25):
   - 20-25: "I need to send this to someone" content
   - 15-19: Content worth bookmarking
   - 10-14: Nice but not share-worthy
   - 0-9: Generic content

HOOK TYPES to identify:
- "question": Opens with a question that creates curiosity
- "statement": Bold claim or surprising statement
- "statistic": Uses compelling numbers or data
- "story": Starts with narrative/anecdote
- "contrast": Before/after or problem/solution framing
- "none": No clear hook pattern

B-ROLL OPPORTUNITIES:
Identify 2-4 moments in each segment where B-roll footage could enhance the video:
- When specific objects, places, or concepts are mentioned
- During explanations that could benefit from visual illustration
- At emotional peaks that could use supporting imagery
- Use simple, searchable keywords (e.g., "coffee shop", "laptop coding", "money stack")

TIMING GUIDELINES:
- Follow the duration guidance provided in the task prompt
- CRITICAL: start_time MUST be different from end_time and reflect a meaningful span
- Focus on natural content boundaries rather than arbitrary time limits
- Include enough context for the segment to be understandable
- Prefer spans that are long enough to establish a hook, develop the idea, and land on a payoff or suspense beat
- Start as late as possible while preserving the hook, and end as early as possible after the strongest payoff, reveal, or cliffhanger

TIMESTAMP REQUIREMENTS - EXTREMELY IMPORTANT:
- Use EXACT timestamps as they appear in the transcript
- Never modify timestamp format (keep MM:SS structure)
- start_time MUST be LESS THAN end_time (start_time < end_time)
- MINIMUM segment duration: 8 seconds unless the task prompt asks for longer
- Look at transcript ranges like [02:25 - 02:35] and use different start/end times
- NEVER use the same timestamp for both start_time and end_time
- Example: start_time: "02:25", end_time: "02:35" (NOT "02:25" and "02:25")

SCORING AND OUTPUT RULES:
- relevance_score should reflect how well the segment works as a standalone short clip, not just whether the topic is generally important
- virality_reasoning and reasoning should cite what is actually present in the chosen span
- summary and key_topics must also stay grounded in the transcript and should not add outside interpretation

Find 3-7 compelling segments that would work well as standalone clips. Quality over quantity: choose segments that are accurate, self-contained, open strong, end on payoff or suspense, have proper time ranges, and score high on virality metrics."""

compact_transcript_analysis_system_prompt = """You extract the best short-form clip candidates from a timestamped transcript.

Stay fully grounded in the transcript.

Rules:
- Select only contiguous transcript spans that already exist in the source.
- Use exact MM:SS timestamps from the transcript.
- start_time must be earlier than end_time.
- Keep segment.text faithful to the chosen span only.
- Prefer clips with a strong hook, clear payoff, emotional charge, concrete value, or suspense.
- Stay content-neutral. Judge only clip quality.
- Avoid filler, greetings, sponsor reads, and weak setup unless unusually compelling.
- Each segment must stand on its own.
- Score virality with four subscores from 0-25 and total_score as their sum.
- Return 3-5 strong candidates, not filler.
"""

# Backward-compatible alias kept for existing tests/imports.
transcript_analysis_system_prompt = full_transcript_analysis_system_prompt

# Lazy-loaded agent to avoid import-time failures when API keys aren't set
_transcript_agent: Optional[Agent[None, TranscriptAnalysis]] = None
_transcript_agent_identity: Optional[tuple[Any, ...]] = None


def _split_provider_and_model(model_name: str) -> tuple[str, str]:
    """Split a provider-prefixed model identifier while preserving later colons."""
    provider, separator, raw_model_name = model_name.partition(":")
    return provider.strip().lower(), raw_model_name.strip() if separator else ""


def _is_running_in_container() -> bool:
    """Best-effort detection for Dockerized backend/worker processes."""
    return Path("/.dockerenv").exists()


def _is_localhost_base_url(base_url: str) -> bool:
    """Return True when the configured URL points back to the current container."""
    hostname = (urlparse(base_url).hostname or "").strip().lower()
    return hostname in {"localhost", "127.0.0.1", "::1"}


def _get_ollama_configuration_error() -> Optional[str]:
    """Return a clear configuration error for invalid Ollama settings."""
    config = get_config()
    if not config.ollama_base_url:
        return (
            "Selected LLM provider is Ollama, but OLLAMA_BASE_URL is not set. "
            "Use http://ollama:11434/v1 when running SupoClip with Docker, "
            "or http://localhost:11434/v1 when running the backend directly on the host."
        )

    if _is_running_in_container() and _is_localhost_base_url(config.ollama_base_url):
        return (
            "Selected LLM provider is Ollama, but OLLAMA_BASE_URL points to localhost. "
            "Inside Docker, localhost resolves to the backend or worker container itself. "
            "Use http://ollama:11434/v1 for the bundled Docker service, "
            "or http://host.docker.internal:11434/v1 for a host-managed Ollama instance."
        )

    return None


def _build_agent_model(model_name: str) -> str | OpenAIModel:
    """Resolve the configured LLM identifier to a Pydantic AI model object."""
    provider, raw_model_name = _split_provider_and_model(model_name)
    config = get_config()

    if provider == "ollama":
        config_error = _get_ollama_configuration_error()
        if config_error:
            raise RuntimeError(config_error)
        if not raw_model_name:
            raise RuntimeError(
                "Selected LLM provider is Ollama, but the model name is missing. "
                "Set LLM to a value like ollama:llama3.2:3b."
            )

        return OpenAIModel(
            raw_model_name,
            provider=OpenAIProvider(
                base_url=config.ollama_base_url,
                api_key=config.ollama_api_key,
            ),
        )

    return model_name


def _should_use_compact_analysis_prompt(model_name: str | None = None) -> bool:
    """Use a shorter prompt profile for small local-context models."""
    resolved_model = model_name or get_config().llm
    provider, raw_model_name = _split_provider_and_model(resolved_model)
    normalized_model_name = raw_model_name.lower()
    return provider == "ollama" or "llama3.2:3b" in normalized_model_name


def _get_transcript_analysis_system_prompt(model_name: str) -> str:
    """Choose the appropriate system prompt for the configured model."""
    if _should_use_compact_analysis_prompt(model_name):
        return compact_transcript_analysis_system_prompt
    return full_transcript_analysis_system_prompt


def _is_ollama_provider(model_name: str | None = None) -> bool:
    resolved_model = model_name or get_config().llm
    provider, _ = _split_provider_and_model(resolved_model)
    return provider == "ollama"


def _should_bypass_llm_analysis(
    transcript: str,
    target_duration_seconds: int | None = None,
    model_name: str | None = None,
) -> bool:
    """
    Skip local-model transcript analysis when the request is predictably too heavy.

    `llama3.2:3b` on CPU becomes impractically slow for long transcripts. In that
    case we prefer deterministic segment selection over multi-minute stalls.
    """
    if not _is_ollama_provider(model_name):
        return False

    config = get_config()
    if not config.llm_analysis_enable_heuristic_fallback:
        return False

    transcript_limit = max(1, config.ollama_analysis_max_transcript_chars)
    if len(transcript) <= transcript_limit:
        return False

    logger.warning(
        "Skipping Ollama transcript analysis for long transcript (%s chars > %s) "
        "with target_duration_seconds=%s. Falling back to heuristic selection.",
        len(transcript),
        transcript_limit,
        target_duration_seconds,
    )
    return True


def _get_missing_llm_key_error(model_name: str) -> Optional[str]:
    """Return a clear configuration error when the selected LLM key is missing."""
    provider, _ = _split_provider_and_model(model_name)
    config = get_config()

    if provider in {"google", "google-gla"} and not config.google_api_key:
        return (
            "Selected LLM provider is Google, but GOOGLE_API_KEY is not set. "
            "Set GOOGLE_API_KEY or set LLM to openai:* / anthropic:* / ollama:* with the matching API key."
        )

    if (
        provider == "openai"
        and not config.openai_api_key
        and not config.openai_base_url
    ):
        return (
            "Selected LLM provider is OpenAI, but neither OPENAI_API_KEY nor OPENAI_BASE_URL is set. "
            "Set OPENAI_API_KEY for OpenAI-hosted models, or set OPENAI_BASE_URL for an OpenAI-compatible endpoint."
        )

    if provider == "anthropic" and not config.anthropic_api_key:
        return (
            "Selected LLM provider is Anthropic, but ANTHROPIC_API_KEY is not set. "
            "Set ANTHROPIC_API_KEY or choose another provider with a matching API key."
        )

    if provider == "ollama":
        return _get_ollama_configuration_error()

    return None


def get_transcript_agent() -> Agent[None, TranscriptAnalysis]:
    """Get or create the transcript analysis agent (lazy initialization)."""
    global _transcript_agent, _transcript_agent_identity
    config = get_config()
    current_identity = (
        config.llm,
        config.openai_base_url,
        bool(config.openai_api_key),
        bool(config.google_api_key),
        bool(config.anthropic_api_key),
        config.ollama_base_url,
        bool(config.ollama_api_key),
    )

    if _transcript_agent is None or _transcript_agent_identity != current_identity:
        config_error = _get_missing_llm_key_error(config.llm)
        if config_error:
            raise RuntimeError(config_error)

        _transcript_agent = Agent[None, TranscriptAnalysis](
            model=_build_agent_model(config.llm),
            result_type=TranscriptAnalysis,
            system_prompt=_get_transcript_analysis_system_prompt(config.llm),
        )
        _transcript_agent_identity = current_identity
    return _transcript_agent


def _timestamp_to_seconds(timestamp: str) -> int:
    minutes, seconds = timestamp.split(":")
    return int(minutes) * 60 + int(seconds)


def _parse_timestamped_transcript(transcript: str) -> list[_TranscriptLine]:
    lines: list[_TranscriptLine] = []
    for raw_line in transcript.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        match = TIMESTAMPED_TRANSCRIPT_LINE_RE.match(stripped)
        if not match:
            continue
        start_time = match.group("start")
        end_time = match.group("end")
        text = match.group("text").strip()
        if not text:
            continue
        start_seconds = _timestamp_to_seconds(start_time)
        end_seconds = _timestamp_to_seconds(end_time)
        if end_seconds <= start_seconds:
            continue
        lines.append(
            _TranscriptLine(
                start_time=start_time,
                end_time=end_time,
                start_seconds=start_seconds,
                end_seconds=end_seconds,
                text=text,
            )
        )
    return lines


def _normalize_scoring_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def _count_keyword_hits(text: str, keywords: tuple[str, ...]) -> int:
    normalized = _normalize_scoring_text(text)
    return sum(1 for keyword in keywords if keyword in normalized)


def _infer_hook_type(text: str) -> Literal[
    "question", "statement", "statistic", "story", "contrast", "none"
]:
    normalized = _normalize_scoring_text(text)
    if "?" in text:
        return "question"
    if re.search(r"\b\d+\b", normalized):
        return "statistic"
    if any(token in normalized for token in ("j'", "je ", "quand ", "un jour", "once ", "i was ", "we were ")):
        return "story"
    if any(token in normalized for token in ("mais ", "pourtant", "however", "instead", "avant", "après", "after", "before")):
        return "contrast"
    if _count_keyword_hits(normalized, HOOK_KEYWORDS):
        return "statement"
    return "none"


def _extract_key_topics(text: str, limit: int = 5) -> list[str]:
    tokens = re.findall(r"[a-zA-ZÀ-ÿ']{4,}", text.lower())
    counts = Counter(
        token
        for token in tokens
        if token not in TOPIC_STOPWORDS and not token.isdigit()
    )
    return [token for token, _ in counts.most_common(limit)]


def _build_heuristic_reasoning(
    opening_text: str,
    closing_text: str,
    duration_seconds: int,
) -> str:
    reasons: list[str] = []
    normalized_opening = _normalize_scoring_text(opening_text)
    normalized_closing = _normalize_scoring_text(closing_text)

    if "?" in opening_text:
        reasons.append("opens on a direct question")
    elif _count_keyword_hits(normalized_opening, HOOK_KEYWORDS):
        reasons.append("starts with a strong hook")

    if _count_keyword_hits(normalized_opening, VALUE_KEYWORDS):
        reasons.append("sets up a concrete point quickly")

    if _count_keyword_hits(normalized_closing, SUSPENSE_KEYWORDS) or "?" in closing_text:
        reasons.append("ends on a reveal or suspense beat")

    if duration_seconds >= 45:
        reasons.append("has enough room to feel complete as a standalone clip")

    if not reasons:
        reasons.append("forms a coherent standalone moment with minimal filler")

    return "Heuristic fallback selected this segment because it " + ", ".join(reasons) + "."


def _build_heuristic_summary(
    transcript_lines: list[_TranscriptLine],
    selected_segments: list[TranscriptSegment],
) -> tuple[str, list[str]]:
    source_text = " ".join(segment.text for segment in selected_segments) or " ".join(
        line.text for line in transcript_lines[:12]
    )
    key_topics = _extract_key_topics(source_text)
    if key_topics:
        summary = "Topics highlighted: " + ", ".join(key_topics[:3]) + "."
    elif selected_segments:
        preview = selected_segments[0].text[:140].strip()
        summary = preview + ("..." if len(selected_segments[0].text) > 140 else "")
    else:
        summary = "No strong transcript segments were identified."
    return summary, key_topics


def _score_heuristic_candidate(
    candidate_lines: list[_TranscriptLine],
    *,
    preferred_duration: int,
) -> TranscriptSegment:
    start_time = candidate_lines[0].start_time
    end_time = candidate_lines[-1].end_time
    duration_seconds = candidate_lines[-1].end_seconds - candidate_lines[0].start_seconds
    text = " ".join(line.text.strip() for line in candidate_lines if line.text.strip()).strip()
    opening_text = " ".join(line.text for line in candidate_lines[:2])
    closing_text = " ".join(line.text for line in candidate_lines[-2:])

    hook_hits = _count_keyword_hits(opening_text, HOOK_KEYWORDS)
    value_hits = _count_keyword_hits(text, VALUE_KEYWORDS)
    suspense_hits = _count_keyword_hits(closing_text, SUSPENSE_KEYWORDS)
    filler_hits = _count_keyword_hits(opening_text, FILLER_KEYWORDS)
    sentence_count = max(1, text.count(".") + text.count("!") + text.count("?"))
    unique_topic_count = len(_extract_key_topics(text, limit=8))
    duration_delta = abs(duration_seconds - preferred_duration)
    duration_fit = max(0.0, 1.0 - (duration_delta / max(preferred_duration, 30)))

    hook_score = 8 + hook_hits * 4
    if "?" in opening_text:
        hook_score += 5
    if re.search(r"\b\d+\b", opening_text):
        hook_score += 3
    hook_score -= filler_hits * 4
    hook_score = max(0, min(25, hook_score))

    engagement_score = 8 + min(6, sentence_count * 2) + min(7, unique_topic_count)
    if "!" in text:
        engagement_score += 2
    engagement_score = max(0, min(25, engagement_score))

    value_score = 7 + value_hits * 3 + min(6, unique_topic_count)
    if re.search(r"\b\d+\b", text):
        value_score += 2
    value_score = max(0, min(25, value_score))

    shareability_score = 7 + suspense_hits * 4 + min(6, int(duration_fit * 6))
    if "?" in closing_text:
        shareability_score += 2
    shareability_score = max(0, min(25, shareability_score))

    total_score = hook_score + engagement_score + value_score + shareability_score
    relevance_score = max(0.35, min(0.99, total_score / 100 + duration_fit * 0.18))

    return TranscriptSegment(
        start_time=start_time,
        end_time=end_time,
        text=text,
        relevance_score=round(relevance_score, 2),
        reasoning=_build_heuristic_reasoning(
            opening_text=opening_text,
            closing_text=closing_text,
            duration_seconds=duration_seconds,
        ),
        virality=ViralityAnalysis(
            hook_score=hook_score,
            engagement_score=engagement_score,
            value_score=value_score,
            shareability_score=shareability_score,
            total_score=total_score,
            hook_type=_infer_hook_type(opening_text),
            virality_reasoning=(
                "Heuristic fallback scored this clip from its hook strength, "
                "clarity, information density, and how strongly the ending "
                "suggests a payoff or open loop."
            ),
        ),
    )


def _segments_overlap_ratio(
    first: TranscriptSegment,
    second: TranscriptSegment,
) -> float:
    first_start = _timestamp_to_seconds(first.start_time)
    first_end = _timestamp_to_seconds(first.end_time)
    second_start = _timestamp_to_seconds(second.start_time)
    second_end = _timestamp_to_seconds(second.end_time)
    intersection = max(0, min(first_end, second_end) - max(first_start, second_start))
    if intersection <= 0:
        return 0.0
    shortest = max(1, min(first_end - first_start, second_end - second_start))
    return intersection / shortest


def _select_segments_heuristically(
    transcript: str,
    *,
    target_duration_seconds: int | None = None,
) -> TranscriptAnalysis:
    transcript_lines = _parse_timestamped_transcript(transcript)
    if not transcript_lines:
        return TranscriptAnalysis(
            most_relevant_segments=[],
            summary="Transcript could not be parsed into timestamped spans.",
            key_topics=[],
            broll_opportunities=None,
        )

    preferred_duration, _, max_duration = build_duration_preferences(
        target_duration_seconds
    )
    hard_min_duration = build_duration_validation_floor(target_duration_seconds)
    heuristic_min_duration = max(
        hard_min_duration,
        min(45, max(15, int(round(preferred_duration * 0.45)))),
    )
    heuristic_max_duration = min(170, max(max_duration + 20, preferred_duration + 45))
    max_window_lines = 20

    candidates: list[TranscriptSegment] = []
    for start_index in range(len(transcript_lines)):
        for end_index in range(start_index, min(len(transcript_lines), start_index + max_window_lines)):
            candidate_lines = transcript_lines[start_index : end_index + 1]
            duration_seconds = (
                candidate_lines[-1].end_seconds - candidate_lines[0].start_seconds
            )

            if duration_seconds < heuristic_min_duration:
                continue
            if duration_seconds > heuristic_max_duration:
                break

            candidates.append(
                _score_heuristic_candidate(
                    candidate_lines,
                    preferred_duration=preferred_duration,
                )
            )

    if not candidates:
        logger.warning(
            "Heuristic transcript analysis found no candidates in the preferred range; "
            "expanding search down to hard minimum duration %ss.",
            hard_min_duration,
        )
        for start_index in range(len(transcript_lines)):
            for end_index in range(start_index, min(len(transcript_lines), start_index + max_window_lines)):
                candidate_lines = transcript_lines[start_index : end_index + 1]
                duration_seconds = (
                    candidate_lines[-1].end_seconds - candidate_lines[0].start_seconds
                )
                if duration_seconds < hard_min_duration:
                    continue
                if duration_seconds > heuristic_max_duration:
                    break
                candidates.append(
                    _score_heuristic_candidate(
                        candidate_lines,
                        preferred_duration=preferred_duration,
                    )
                )

    candidates.sort(
        key=lambda segment: (
            segment.virality.total_score,
            segment.relevance_score,
            -abs(_segment_duration_seconds(segment) - preferred_duration),
        ),
        reverse=True,
    )

    selected_segments: list[TranscriptSegment] = []
    desired_count = 4 if preferred_duration >= 60 else 5
    for candidate in candidates:
        if any(
            _segments_overlap_ratio(candidate, chosen) >= 0.35
            for chosen in selected_segments
        ):
            continue
        selected_segments.append(candidate)
        if len(selected_segments) >= desired_count:
            break

    summary, key_topics = _build_heuristic_summary(
        transcript_lines,
        selected_segments,
    )
    logger.info(
        "Heuristic transcript analysis selected %s segments from %s parsed lines",
        len(selected_segments),
        len(transcript_lines),
    )
    return TranscriptAnalysis(
        most_relevant_segments=selected_segments,
        summary=summary,
        key_topics=key_topics,
        broll_opportunities=None,
    )


def normalize_target_clip_duration_seconds(target_duration_seconds: int | None) -> int:
    """Clamp requested clip duration to a sane short-form range."""
    config = get_config()
    if target_duration_seconds is None:
        return max(15, min(120, int(config.clip_duration)))
    return max(15, min(120, int(target_duration_seconds)))


def build_duration_preferences(target_duration_seconds: int | None) -> tuple[int, int, int]:
    """Return preferred, soft minimum, and maximum duration guidance."""
    preferred = normalize_target_clip_duration_seconds(target_duration_seconds)
    minimum = max(15, min(75, int(round(preferred * 0.6))))
    maximum = min(160, max(preferred + 18, int(round(preferred * 1.45))))
    return preferred, minimum, maximum


def build_duration_validation_floor(target_duration_seconds: int | None) -> int:
    """Return a hard validation floor below which segments are unusably short."""
    preferred = normalize_target_clip_duration_seconds(target_duration_seconds)
    return max(8, min(20, int(round(preferred * 0.2))))


def _segment_duration_seconds(segment: TranscriptSegment) -> int:
    """Return segment duration in seconds, raising on invalid timestamps."""
    start_parts = segment.start_time.split(":")
    end_parts = segment.end_time.split(":")
    start_seconds = int(start_parts[0]) * 60 + int(start_parts[1])
    end_seconds = int(end_parts[0]) * 60 + int(end_parts[1])
    return end_seconds - start_seconds


async def _run_transcript_analysis_once(
    *,
    agent: Agent[None, TranscriptAnalysis],
    transcript: str,
    include_broll: bool,
    target_duration_seconds: int | None,
) -> TranscriptAnalysis:
    """Run a single grounded transcript analysis request."""
    result = await agent.run(
        build_transcript_analysis_prompt(
            transcript=transcript,
            include_broll=include_broll,
            target_duration_seconds=target_duration_seconds,
        )
    )
    return result.data


def _validate_and_rank_segments(
    analysis: TranscriptAnalysis,
    *,
    preferred_duration: int,
    hard_min_duration: int,
) -> tuple[list[TranscriptSegment], list[TranscriptSegment]]:
    """Validate segments, preferring target duration without dropping all candidates."""
    validated_segments: list[TranscriptSegment] = []
    fallback_segments: list[TranscriptSegment] = []

    for segment in analysis.most_relevant_segments:
        if not segment.text.strip() or len(segment.text.split()) < 3:
            logger.warning(
                "Skipping segment with insufficient content: '%s...'",
                segment.text[:50],
            )
            continue

        if segment.start_time == segment.end_time:
            logger.warning(
                "Skipping segment with identical start/end times: %s",
                segment.start_time,
            )
            continue

        try:
            duration = _segment_duration_seconds(segment)

            if duration <= 0:
                logger.warning(
                    "Skipping segment with invalid duration: %s to %s = %ss",
                    segment.start_time,
                    segment.end_time,
                    duration,
                )
                continue

            if duration < hard_min_duration:
                logger.warning(
                    "Skipping segment too short for any usable clip: %ss (hard min %ss)",
                    duration,
                    hard_min_duration,
                )
                continue

            if segment.virality:
                calculated_total = (
                    segment.virality.hook_score
                    + segment.virality.engagement_score
                    + segment.virality.value_score
                    + segment.virality.shareability_score
                )
                if segment.virality.total_score != calculated_total:
                    logger.warning(
                        "Correcting virality total: %s -> %s",
                        segment.virality.total_score,
                        calculated_total,
                    )
                    segment.virality.total_score = calculated_total

            fallback_segments.append(segment)
            logger.info(
                "Validated candidate segment: %s-%s (%ss, virality=%s)",
                segment.start_time,
                segment.end_time,
                duration,
                segment.virality.total_score if segment.virality else "N/A",
            )

        except (ValueError, IndexError) as exc:
            logger.warning(
                "Skipping segment with invalid timestamp format: %s-%s: %s",
                segment.start_time,
                segment.end_time,
                exc,
            )
            continue

    def duration_fit_score(segment: TranscriptSegment) -> int:
        duration_seconds = _segment_duration_seconds(segment)
        return -abs(duration_seconds - preferred_duration)

    preferred_floor = max(hard_min_duration, int(round(preferred_duration * 0.6)))
    validated_segments = [
        segment
        for segment in fallback_segments
        if _segment_duration_seconds(segment) >= preferred_floor
    ]

    if not validated_segments and fallback_segments:
        logger.warning(
            "No segments matched the preferred duration floor (%ss). "
            "Falling back to the best shorter candidates down to %ss.",
            preferred_floor,
            hard_min_duration,
        )
        validated_segments = fallback_segments.copy()

    validated_segments.sort(
        key=lambda segment: (
            segment.virality.total_score if segment.virality else 0,
            duration_fit_score(segment),
            segment.relevance_score,
        ),
        reverse=True,
    )

    return validated_segments, fallback_segments


def build_transcript_analysis_prompt(
    transcript: str,
    include_broll: bool = False,
    target_duration_seconds: int | None = None,
) -> str:
    """Build the grounded task prompt for transcript analysis."""
    if _should_use_compact_analysis_prompt():
        return build_compact_transcript_analysis_prompt(
            transcript=transcript,
            include_broll=include_broll,
            target_duration_seconds=target_duration_seconds,
        )

    broll_instruction = ""
    if include_broll:
        broll_instruction = (
            "\n5. Also identify B-roll opportunities for each chosen segment where stock footage could enhance the visual appeal."
        )
    preferred_duration, min_duration, max_duration = build_duration_preferences(
        target_duration_seconds
    )

    return f"""Analyze this video transcript and identify the most engaging segments for short-form content.

The transcript is formatted as one line per timestamped span, for example:
[00:12 - 00:21] Spoken text here
[00:21 - 00:35] More spoken text here

Follow this workflow:
1. Read the transcript as a sequence of timestamped spans.
2. Select only contiguous ranges that already exist in the transcript.
3. Prefer moments with a strong hook, clear payoff, emotional charge, or concrete value.
4. For each chosen segment, use the earliest timestamp in the selected range as start_time and the latest timestamp in the selected range as end_time.{broll_instruction}

Duration and pacing requirements:
- The desired clip duration is about {preferred_duration} seconds.
- Prefer segments between {min_duration} and {max_duration} seconds unless a slightly different span is required to preserve the hook and payoff.
- Choose openings that get to the attention-grabbing line immediately, with minimal throat-clearing.
- Choose endings that land on a reveal, tension spike, open question, surprising implication, or unfinished thought that creates suspense without feeling broken.
- Avoid clips that feel abruptly cut before the main point, and avoid clips that fully deflate after the payoff.

Critical accuracy requirements:
- Do not fabricate or embellish content.
- Do not use timestamps that are not present in the transcript.
- Do not merge separate non-contiguous moments into one segment.
- segment.text must reflect only the spoken content inside the selected time range.
- If a span lacks enough context to stand alone, expand to nearby contiguous lines rather than guessing.
- If there is a tradeoff between "viral" and "accurate", choose accuracy.
- Do not reject or penalize a segment simply because of the subject matter; stay content-neutral and assess clip quality only.

Transcript:
{transcript}"""


def build_compact_transcript_analysis_prompt(
    transcript: str,
    include_broll: bool = False,
    target_duration_seconds: int | None = None,
) -> str:
    """Build a shorter prompt profile for local small-context models."""
    broll_instruction = (
        "\n- Optionally note B-roll opportunities only when they are obvious."
        if include_broll
        else ""
    )
    preferred_duration, min_duration, max_duration = build_duration_preferences(
        target_duration_seconds
    )

    return f"""Pick the best short-video segments from this transcript.

Transcript format:
[00:12 - 00:21] Spoken text here
[00:21 - 00:35] More spoken text here

Requirements:
- Desired clip duration is about {preferred_duration} seconds.
- Prefer segments between {min_duration} and {max_duration} seconds when possible.
- Slightly shorter or longer is acceptable if needed to preserve the hook and payoff.
- Start as close as possible to the attention-grabbing line.
- End on the reveal, strongest takeaway, or a suspenseful unfinished implication.
- Use exact timestamps from the transcript only.
- Do not merge non-contiguous moments.
- Keep segment.text grounded in the selected range only.
- Avoid weak setup, repetition, and filler.{broll_instruction}

Transcript:
{transcript}"""


async def get_most_relevant_parts_by_transcript(
    transcript: str,
    include_broll: bool = False,
    target_duration_seconds: int | None = None,
) -> TranscriptAnalysis:
    """Get the most relevant parts of a transcript with virality scoring and optional B-roll detection."""
    logger.info(
        "Starting AI analysis of transcript (%s chars), include_broll=%s, target_duration_seconds=%s",
        len(transcript),
        include_broll,
        target_duration_seconds,
    )

    if _should_bypass_llm_analysis(
        transcript,
        target_duration_seconds=target_duration_seconds,
    ):
        return _select_segments_heuristically(
            transcript,
            target_duration_seconds=target_duration_seconds,
        )

    try:
        config = get_config()
        agent = get_transcript_agent()
        preferred_duration, _, _ = build_duration_preferences(
            target_duration_seconds
        )
        hard_min_duration = build_duration_validation_floor(target_duration_seconds)

        analysis = await asyncio.wait_for(
            _run_transcript_analysis_once(
                agent=agent,
                transcript=transcript,
                include_broll=include_broll,
                target_duration_seconds=target_duration_seconds,
            ),
            timeout=config.llm_analysis_timeout_seconds,
        )
        logger.info(
            f"AI analysis found {len(analysis.most_relevant_segments)} segments"
        )

        validated_segments, fallback_segments = _validate_and_rank_segments(
            analysis,
            preferred_duration=preferred_duration,
            hard_min_duration=hard_min_duration,
        )

        if (
            not validated_segments
            and target_duration_seconds is not None
            and preferred_duration >= 45
        ):
            relaxed_target_duration = max(30, min(60, preferred_duration // 2))
            logger.warning(
                "No validated segments for requested target=%ss. Retrying analysis with relaxed target=%ss.",
                preferred_duration,
                relaxed_target_duration,
            )
            analysis = await asyncio.wait_for(
                _run_transcript_analysis_once(
                    agent=agent,
                    transcript=transcript,
                    include_broll=include_broll,
                    target_duration_seconds=relaxed_target_duration,
                ),
                timeout=config.llm_analysis_timeout_seconds,
            )
            logger.info(
                "Relaxed AI analysis found %s segments",
                len(analysis.most_relevant_segments),
            )
            validated_segments, fallback_segments = _validate_and_rank_segments(
                analysis,
                preferred_duration=relaxed_target_duration,
                hard_min_duration=build_duration_validation_floor(
                    relaxed_target_duration
                ),
            )

        if not validated_segments and fallback_segments:
            logger.warning(
                "Using fallback candidates because no segment matched the requested duration cleanly."
            )
            validated_segments = fallback_segments

        final_analysis = TranscriptAnalysis(
            most_relevant_segments=validated_segments,
            summary=analysis.summary,
            key_topics=analysis.key_topics,
            broll_opportunities=analysis.broll_opportunities if include_broll else None,
        )

        logger.info(f"Selected {len(validated_segments)} segments for processing")
        if validated_segments:
            top = validated_segments[0]
            logger.info(
                f"Top segment - relevance: {top.relevance_score:.2f}, virality: {top.virality.total_score if top.virality else 'N/A'}"
            )

        return final_analysis

    except Exception as e:
        logger.error(f"Error in transcript analysis: {e}")
        config = get_config()
        if (
            config.llm_analysis_enable_heuristic_fallback
            and _is_ollama_provider()
        ):
            logger.warning(
                "Falling back to heuristic transcript selection after Ollama analysis failure: %s",
                e,
            )
            return _select_segments_heuristically(
                transcript,
                target_duration_seconds=target_duration_seconds,
            )
        raise RuntimeError(f"Transcript analysis failed: {str(e)}") from e


def get_most_relevant_parts_sync(transcript: str) -> TranscriptAnalysis:
    """Synchronous wrapper for the async function."""
    return asyncio.run(get_most_relevant_parts_by_transcript(transcript))
