"""
Local transcription service built on faster-whisper.

This module keeps the transcript shape close to the previous provider output so
the rest of the pipeline can keep using cached words/utterances, precise
subtitle timings, and grounded transcript analysis.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Any, Iterable
import logging

from .config import Config, get_config

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class TranscriptWord:
    text: str
    start: int
    end: int
    confidence: float = 1.0
    speaker: str | None = None


@dataclass(slots=True)
class TranscriptUtterance:
    text: str
    start: int
    end: int
    speaker: str | None = None
    words: list[TranscriptWord] = field(default_factory=list)


@dataclass(slots=True)
class TranscriptResult:
    text: str
    words: list[TranscriptWord]
    utterances: list[TranscriptUtterance]
    language: str | None = None
    language_probability: float | None = None


class FasterWhisperTranscriptionService:
    """
    Local STT adapter that returns a provider-agnostic transcript structure.
    """

    _model_cache: dict[tuple[str, str, str, int, int], Any] = {}
    _model_lock = Lock()

    def __init__(self, config: Config | None = None):
        self.config = config or get_config()

    def transcribe(
        self,
        media_path: Path,
        processing_mode: str = "balanced",
    ) -> TranscriptResult:
        if not media_path.exists():
            raise FileNotFoundError(f"Media file not found: {media_path}")

        normalized_mode = self._normalize_processing_mode(processing_mode)
        model_name = self._resolve_model_name(normalized_mode)
        model = self._get_model(model_name)
        options = self._build_transcribe_options(normalized_mode)

        logger.info(
            "Starting faster-whisper transcription for %s with model=%s mode=%s",
            media_path,
            model_name,
            normalized_mode,
        )

        try:
            segments_iter, info = model.transcribe(str(media_path), **options)
            segments = list(segments_iter)
        except Exception as exc:
            raise RuntimeError(
                "Local faster-whisper transcription failed. "
                f"Technical detail: {exc}"
            ) from exc

        result = self._build_result(segments, info)
        logger.info(
            "Completed faster-whisper transcription: %s utterances, %s words, language=%s",
            len(result.utterances),
            len(result.words),
            result.language,
        )
        return result

    @staticmethod
    def _normalize_processing_mode(value: str | None) -> str:
        normalized = (value or "balanced").strip().lower()
        if normalized in {"fast", "balanced", "quality"}:
            return normalized
        return "balanced"

    def _resolve_model_name(self, processing_mode: str) -> str:
        if processing_mode == "fast":
            return self.config.faster_whisper_fast_model
        if processing_mode == "quality":
            return self.config.faster_whisper_quality_model
        return self.config.faster_whisper_balanced_model

    def _get_model(self, model_name: str):
        cache_key = (
            model_name,
            self.config.faster_whisper_device,
            self.config.faster_whisper_compute_type,
            self.config.faster_whisper_cpu_threads,
            self.config.faster_whisper_num_workers,
        )

        cached = self._model_cache.get(cache_key)
        if cached is not None:
            return cached

        with self._model_lock:
            cached = self._model_cache.get(cache_key)
            if cached is not None:
                return cached

            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise RuntimeError(
                    "faster-whisper is not installed. Rebuild the backend and worker "
                    "images after updating dependencies."
                ) from exc

            logger.info(
                "Loading faster-whisper model=%s device=%s compute_type=%s",
                model_name,
                self.config.faster_whisper_device,
                self.config.faster_whisper_compute_type,
            )
            model = WhisperModel(
                model_name,
                device=self.config.faster_whisper_device,
                compute_type=self.config.faster_whisper_compute_type,
                cpu_threads=self.config.faster_whisper_cpu_threads,
                num_workers=self.config.faster_whisper_num_workers,
            )
            self._model_cache[cache_key] = model
            return model

    def _build_transcribe_options(self, processing_mode: str) -> dict[str, Any]:
        beam_size = 1 if processing_mode == "fast" else 5
        best_of = 1 if processing_mode == "fast" else 3
        if processing_mode == "quality":
            beam_size = 6
            best_of = 5

        options: dict[str, Any] = {
            "beam_size": beam_size,
            "best_of": best_of,
            "word_timestamps": True,
            "vad_filter": self.config.faster_whisper_vad_filter,
            "condition_on_previous_text": processing_mode != "fast",
            "temperature": 0.0,
            "task": "transcribe",
        }

        if self.config.faster_whisper_language:
            options["language"] = self.config.faster_whisper_language

        return options

    def _build_result(self, segments: Iterable[Any], info: Any) -> TranscriptResult:
        utterances: list[TranscriptUtterance] = []
        words: list[TranscriptWord] = []
        transcript_parts: list[str] = []

        for segment in segments:
            segment_text = (getattr(segment, "text", "") or "").strip()
            start_ms = int(round(float(getattr(segment, "start", 0.0)) * 1000))
            end_ms = int(round(float(getattr(segment, "end", 0.0)) * 1000))
            segment_words = self._extract_segment_words(segment, start_ms, end_ms)

            if not segment_words and segment_text:
                segment_words = self._approximate_words(segment_text, start_ms, end_ms)

            words.extend(segment_words)

            if segment_text:
                utterances.append(
                    TranscriptUtterance(
                        text=segment_text,
                        start=start_ms,
                        end=end_ms,
                        words=segment_words,
                    )
                )
                transcript_parts.append(segment_text)

        return TranscriptResult(
            text=" ".join(part for part in transcript_parts if part).strip(),
            words=words,
            utterances=utterances,
            language=getattr(info, "language", None),
            language_probability=getattr(info, "language_probability", None),
        )

    def _extract_segment_words(
        self,
        segment: Any,
        segment_start_ms: int,
        segment_end_ms: int,
    ) -> list[TranscriptWord]:
        segment_words: list[TranscriptWord] = []
        for word in getattr(segment, "words", None) or []:
            text = (getattr(word, "word", "") or "").strip()
            if not text:
                continue

            start_seconds = getattr(word, "start", None)
            end_seconds = getattr(word, "end", None)
            start_ms = (
                int(round(float(start_seconds) * 1000))
                if start_seconds is not None
                else segment_start_ms
            )
            end_ms = (
                int(round(float(end_seconds) * 1000))
                if end_seconds is not None
                else max(start_ms + 1, segment_end_ms)
            )
            probability = getattr(word, "probability", None)

            segment_words.append(
                TranscriptWord(
                    text=text,
                    start=start_ms,
                    end=max(end_ms, start_ms + 1),
                    confidence=float(probability) if probability is not None else 1.0,
                )
            )

        return segment_words

    @staticmethod
    def _approximate_words(
        segment_text: str,
        segment_start_ms: int,
        segment_end_ms: int,
    ) -> list[TranscriptWord]:
        tokens = [token for token in segment_text.split() if token.strip()]
        if not tokens:
            return []

        total_duration = max(segment_end_ms - segment_start_ms, len(tokens))
        slice_duration = total_duration / len(tokens)

        approximated: list[TranscriptWord] = []
        for index, token in enumerate(tokens):
            word_start = int(round(segment_start_ms + slice_duration * index))
            word_end = int(
                round(
                    segment_start_ms + slice_duration * (index + 1)
                )
            )
            approximated.append(
                TranscriptWord(
                    text=token.strip(),
                    start=word_start,
                    end=max(word_end, word_start + 1),
                    confidence=0.75,
                )
            )

        return approximated
