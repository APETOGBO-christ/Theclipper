"""
Video service - handles video processing business logic.
"""

from pathlib import Path
from time import perf_counter
from typing import List, Dict, Any, Optional, Callable, Awaitable
import json
import logging
import subprocess

from ..ai import get_most_relevant_parts_by_transcript
from ..cache.redis_cache import RedisTranscriptCache
from ..config import Config, get_config
from ..observability import get_metrics
from ..utils.async_helpers import run_in_thread
from ..validators.video import VideoValidator
from ..video import FFmpegVideoProcessor
from ..video_utils import (
    create_optimized_clip,
    detect_optimal_crop_region,
    get_scaled_font_size,
    get_video_transcript,
    get_words_in_range,
    load_cached_transcript_data,
    parse_timestamp_to_seconds,
)
from ..youtube_utils import (
    async_download_youtube_video,
    async_get_youtube_video_info,
    async_get_youtube_video_title,
    get_youtube_video_id,
)

logger = logging.getLogger(__name__)
UPLOAD_URL_PREFIX = "upload://"


class VideoService:
    """Service for video processing operations."""

    _ffmpeg_processor: FFmpegVideoProcessor | None = None
    _ffmpeg_unavailable = False

    @staticmethod
    def _get_config() -> Config:
        return get_config()

    @classmethod
    def _get_ffmpeg_processor(cls) -> FFmpegVideoProcessor | None:
        if cls._ffmpeg_unavailable:
            return None
        if cls._ffmpeg_processor is None:
            try:
                cls._ffmpeg_processor = FFmpegVideoProcessor()
            except Exception as exc:
                cls._ffmpeg_unavailable = True
                logger.warning(
                    "FFmpeg processor unavailable, falling back to legacy renderer: %s",
                    exc,
                )
                return None
        return cls._ffmpeg_processor

    @staticmethod
    def _get_validator() -> VideoValidator:
        config = VideoService._get_config()
        return VideoValidator(max_duration=float(config.max_video_duration))

    @staticmethod
    def _analysis_payload_has_segments(payload: Optional[Dict[str, Any]]) -> bool:
        if not payload:
            return False
        segments = payload.get("most_relevant_segments")
        return isinstance(segments, list) and len(segments) > 0

    @staticmethod
    def _get_file_duration(path: Path) -> Optional[float]:
        """Return video duration in seconds via ffprobe, or None on failure."""
        try:
            result = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "csv=p=0",
                    str(path),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            return float(result.stdout.strip())
        except Exception:
            return None

    @staticmethod
    def _hex_to_ass_color(value: str) -> str:
        cleaned = (value or "#FFFFFF").strip().lstrip("#")
        if len(cleaned) != 6:
            cleaned = "FFFFFF"
        try:
            red = int(cleaned[0:2], 16)
            green = int(cleaned[2:4], 16)
            blue = int(cleaned[4:6], 16)
        except ValueError:
            red, green, blue = 255, 255, 255
        return f"&H00{blue:02X}{green:02X}{red:02X}"

    @staticmethod
    def _seconds_to_srt_timestamp(seconds: float) -> str:
        total_ms = max(0, int(round(seconds * 1000)))
        hours = total_ms // 3_600_000
        total_ms %= 3_600_000
        minutes = total_ms // 60_000
        total_ms %= 60_000
        secs = total_ms // 1000
        millis = total_ms % 1000
        return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"

    @staticmethod
    def _build_subtitle_style(
        font_family: str,
        font_size: int,
        font_color: str,
        target_width: int,
        target_height: int,
    ) -> str:
        style_parts = [
            "Alignment=2",
            "BorderStyle=1",
            "Outline=2",
            "Shadow=0",
            f"PrimaryColour={VideoService._hex_to_ass_color(font_color)}",
            "OutlineColour=&H00000000",
            f"FontSize={get_scaled_font_size(font_size, target_width)}",
            f"MarginV={max(48, int(target_height * 0.07))}",
        ]
        if font_family:
            style_parts.append(f"FontName={font_family}")
        return ",".join(style_parts)

    @staticmethod
    def _write_srt_subtitles(
        video_path: Path,
        clip_path: Path,
        clip_start: float,
        clip_end: float,
    ) -> Path | None:
        transcript_data = load_cached_transcript_data(video_path)
        if not transcript_data or not transcript_data.get("words"):
            logger.warning("No cached transcript data available for ffmpeg subtitles")
            return None

        relevant_words = get_words_in_range(transcript_data, clip_start, clip_end)
        if not relevant_words:
            logger.warning("No words found in selected clip range for subtitles")
            return None

        srt_path = clip_path.with_suffix(".srt")
        groups = []
        words_per_subtitle = 3
        for index in range(0, len(relevant_words), words_per_subtitle):
            word_group = relevant_words[index : index + words_per_subtitle]
            if not word_group:
                continue
            start_seconds = float(word_group[0]["start"])
            end_seconds = float(word_group[-1]["end"])
            if end_seconds <= start_seconds:
                continue
            groups.append(
                (
                    start_seconds,
                    end_seconds,
                    " ".join(str(word["text"]).strip() for word in word_group).strip(),
                )
            )

        if not groups:
            return None

        lines: list[str] = []
        for index, (start_seconds, end_seconds, text) in enumerate(groups, start=1):
            lines.extend(
                [
                    str(index),
                    (
                        f"{VideoService._seconds_to_srt_timestamp(start_seconds)} --> "
                        f"{VideoService._seconds_to_srt_timestamp(end_seconds)}"
                    ),
                    text or "...",
                    "",
                ]
            )

        srt_path.write_text("\n".join(lines), encoding="utf-8")
        return srt_path

    @staticmethod
    def _resolve_fonts_dir() -> Path | None:
        fonts_dir = Path(__file__).resolve().parents[2] / "fonts"
        if fonts_dir.exists():
            return fonts_dir
        return None

    @staticmethod
    def _build_render_plan(
        video_path: Path,
        start_seconds: float,
        end_seconds: float,
        output_format: str,
    ) -> tuple[int, int, dict[str, int] | None]:
        processor = VideoService._get_ffmpeg_processor()
        if processor is None:
            raise RuntimeError("FFmpeg processor unavailable")

        if output_format == "original":
            info = processor.get_video_info(video_path)
            return info.width, info.height, None

        from moviepy import VideoFileClip

        video_clip = VideoFileClip(str(video_path))
        try:
            x_offset, y_offset, width, height = detect_optimal_crop_region(
                video_clip,
                start_seconds,
                end_seconds,
                target_ratio=9 / 16,
            )
            return width, height, {
                "x": x_offset,
                "y": y_offset,
                "width": width,
                "height": height,
            }
        finally:
            video_clip.close()

    @staticmethod
    async def _create_clip_with_ffmpeg(
        video_path: Path,
        clip_path: Path,
        start_seconds: float,
        end_seconds: float,
        *,
        add_subtitles: bool,
        font_family: str,
        font_size: int,
        font_color: str,
        caption_template: str,
        output_format: str,
    ) -> tuple[bool, str]:
        processor = VideoService._get_ffmpeg_processor()
        if processor is None:
            return False, "moviepy"

        if add_subtitles and caption_template != "default":
            logger.info(
                "Using legacy renderer for template '%s' because ffmpeg subtitle parity is only enabled for the default template",
                caption_template,
            )
            return False, "moviepy"

        try:
            target_width, target_height, crop_params = await run_in_thread(
                VideoService._build_render_plan,
                video_path,
                start_seconds,
                end_seconds,
                output_format,
            )
        except Exception as exc:
            logger.warning("FFmpeg render planning failed: %s", exc)
            return False, "moviepy"

        subtitle_path: Path | None = None
        try:
            if add_subtitles:
                subtitle_path = await run_in_thread(
                    VideoService._write_srt_subtitles,
                    video_path,
                    clip_path,
                    start_seconds,
                    end_seconds,
                )
                if subtitle_path is None:
                    return False, "moviepy"

                success = await run_in_thread(
                    processor.create_clip_with_subtitles,
                    video_path,
                    clip_path,
                    subtitle_path,
                    start_seconds,
                    end_seconds,
                    target_width,
                    target_height,
                    crop_params,
                    "medium",
                    VideoService._resolve_fonts_dir(),
                    VideoService._build_subtitle_style(
                        font_family,
                        font_size,
                        font_color,
                        target_width,
                        target_height,
                    ),
                )
                return success, "ffmpeg"

            success = await run_in_thread(
                processor.create_clip,
                video_path,
                clip_path,
                start_seconds,
                end_seconds,
                target_width,
                target_height,
                crop_params,
                "medium",
                23,
            )
            return success, "ffmpeg"
        finally:
            if subtitle_path and subtitle_path.exists():
                subtitle_path.unlink(missing_ok=True)

    @staticmethod
    def resolve_local_video_path(url: str) -> Path:
        """Resolve uploaded-video references without exposing server filesystem paths."""
        config = VideoService._get_config()
        if url.startswith(UPLOAD_URL_PREFIX):
            filename = Path(url.removeprefix(UPLOAD_URL_PREFIX)).name
            return Path(config.temp_dir) / "uploads" / filename
        return Path(url)

    @staticmethod
    async def download_video(url: str, task_id: Optional[str] = None) -> Optional[Path]:
        """
        Download a YouTube video asynchronously.
        """
        logger.info("Starting video download: %s", url)
        video_path = await async_download_youtube_video(url, 3, task_id)

        if not video_path:
            logger.error("Failed to download video: %s", url)
            return None

        logger.info("Video downloaded successfully: %s", video_path)
        return video_path

    @staticmethod
    async def get_video_title(url: str) -> str:
        """
        Get video title asynchronously.
        Returns a default title if retrieval fails.
        """
        try:
            title = await async_get_youtube_video_title(url)
            return title or "YouTube Video"
        except Exception as exc:
            logger.warning("Failed to get video title: %s", exc)
            return "YouTube Video"

    @staticmethod
    async def generate_transcript(
        video_path: Path, processing_mode: str = "balanced"
    ) -> str:
        """
        Generate transcript from video using local faster-whisper.
        Runs in thread pool to avoid blocking.
        """
        logger.info("Generating transcript for: %s", video_path)

        transcript = await run_in_thread(get_video_transcript, video_path, processing_mode)
        logger.info("Transcript generated: %s characters", len(transcript))
        return transcript

    @staticmethod
    async def analyze_transcript(
        transcript: str,
        *,
        target_clip_duration_seconds: int | None = None,
    ) -> Any:
        """
        Analyze transcript with AI to find relevant segments.
        This is already async, no need to wrap.
        """
        logger.info("Starting AI analysis of transcript")
        relevant_parts = await get_most_relevant_parts_by_transcript(
            transcript,
            target_duration_seconds=target_clip_duration_seconds,
        )
        logger.info(
            "AI analysis complete: %s segments found",
            len(relevant_parts.most_relevant_segments),
        )
        return relevant_parts

    @staticmethod
    async def create_video_clips(
        video_path: Path,
        segments: List[Dict[str, Any]],
        font_family: str = "TikTokSans-Regular",
        font_size: int = 24,
        font_color: str = "#FFFFFF",
        caption_template: str = "default",
        output_format: str = "vertical",
        add_subtitles: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        Create standalone video clips from segments with optional subtitles.
        """
        logger.info("Creating %s video clips subtitles=%s", len(segments), add_subtitles)
        clips_output_dir = Path(VideoService._get_config().temp_dir) / "clips"
        clips_output_dir.mkdir(parents=True, exist_ok=True)

        clips_info: list[dict[str, Any]] = []
        for index, segment in enumerate(segments):
            clip_info = await VideoService.create_single_clip(
                video_path,
                segment,
                index,
                clips_output_dir,
                font_family,
                font_size,
                font_color,
                caption_template,
                output_format,
                add_subtitles,
            )
            if clip_info:
                clips_info.append(clip_info)

        logger.info("Successfully created %s clips", len(clips_info))
        return clips_info

    @staticmethod
    async def create_single_clip(
        video_path: Path,
        segment: Dict[str, Any],
        clip_index: int,
        output_dir: Path,
        font_family: str = "TikTokSans-Regular",
        font_size: int = 24,
        font_color: str = "#FFFFFF",
        caption_template: str = "default",
        output_format: str = "vertical",
        add_subtitles: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """Render a single clip and return clip_info dict, or None on failure."""
        metrics = get_metrics()
        render_started = perf_counter()
        renderer = "moviepy"

        try:
            start_seconds = parse_timestamp_to_seconds(segment["start_time"])
            end_seconds = parse_timestamp_to_seconds(segment["end_time"])
            duration = end_seconds - start_seconds

            if duration <= 0:
                logger.warning(
                    "Skipping clip %s: invalid duration %.1fs",
                    clip_index + 1,
                    duration,
                )
                return None

            clip_filename = (
                f"clip_{clip_index + 1}_"
                f"{segment['start_time'].replace(':', '')}-"
                f"{segment['end_time'].replace(':', '')}.mp4"
            )
            clip_path = output_dir / clip_filename

            success, renderer = await VideoService._create_clip_with_ffmpeg(
                video_path,
                clip_path,
                start_seconds,
                end_seconds,
                add_subtitles=add_subtitles,
                font_family=font_family,
                font_size=font_size,
                font_color=font_color,
                caption_template=caption_template,
                output_format=output_format,
            )

            if not success:
                success = await run_in_thread(
                    create_optimized_clip,
                    video_path,
                    start_seconds,
                    end_seconds,
                    clip_path,
                    add_subtitles,
                    font_family,
                    font_size,
                    font_color,
                    caption_template,
                    output_format,
                )
                renderer = "moviepy"

            if not success:
                logger.error("Failed to create clip %s", clip_index + 1)
                return None

            metrics.record_clip_duration(
                duration,
                output_format=output_format,
                subtitles_enabled=add_subtitles,
            )
            metrics.record_clip_render_duration(
                perf_counter() - render_started,
                output_format=output_format,
                subtitles_enabled=add_subtitles,
                renderer=renderer,
            )

            logger.info(
                "Created clip %s with %s renderer: %.1fs",
                clip_index + 1,
                renderer,
                duration,
            )
            return {
                "clip_id": clip_index + 1,
                "filename": clip_filename,
                "path": str(clip_path),
                "start_time": segment["start_time"],
                "end_time": segment["end_time"],
                "duration": duration,
                "text": segment.get("text", ""),
                "relevance_score": segment.get("relevance_score", 0.0),
                "reasoning": segment.get("reasoning", ""),
                "virality_score": segment.get("virality_score", 0),
                "hook_score": segment.get("hook_score", 0),
                "engagement_score": segment.get("engagement_score", 0),
                "value_score": segment.get("value_score", 0),
                "shareability_score": segment.get("shareability_score", 0),
                "hook_type": segment.get("hook_type"),
                "renderer": renderer,
            }
        except Exception as exc:
            logger.error("Error creating clip %s: %s", clip_index + 1, exc)
            return None

    @staticmethod
    async def apply_single_transition(
        prev_clip_path: Path,
        current_clip_info: Dict[str, Any],
        clip_index: int,
        output_dir: Path,
    ) -> Dict[str, Any]:
        """Return the original clip info.

        Standalone exports intentionally do not depend on adjacent clips.
        """
        logger.info(
            "Skipping inter-clip transition for clip %s to preserve standalone exports",
            clip_index + 1,
        )
        return current_clip_info

    @staticmethod
    def determine_source_type(url: str) -> str:
        """Determine if source is YouTube or uploaded file."""
        video_id = get_youtube_video_id(url)
        return "youtube" if video_id else "video_url"

    @staticmethod
    async def process_video_complete(
        url: str,
        source_type: str,
        task_id: Optional[str] = None,
        font_family: str = "TikTokSans-Regular",
        font_size: int = 24,
        font_color: str = "#FFFFFF",
        caption_template: str = "default",
        processing_mode: str = "fast",
        output_format: str = "vertical",
        add_subtitles: bool = True,
        cached_transcript: Optional[str] = None,
        cached_analysis_json: Optional[str] = None,
        transcript_cache: Optional[RedisTranscriptCache] = None,
        transcript_cache_key: Optional[str] = None,
        analysis_cache_key: Optional[str] = None,
        target_clip_duration_seconds: int | None = None,
        progress_callback: Optional[Callable[[int, str, str], Awaitable[None]]] = None,
        should_cancel: Optional[Callable[[], Awaitable[bool]]] = None,
    ) -> Dict[str, Any]:
        """
        Complete video processing pipeline.
        Returns dict with segments and clips info.

        progress_callback: Optional function to call with progress updates
                          Signature: async def callback(progress: int, message: str, status: str)
        """
        metrics = get_metrics()
        config = VideoService._get_config()
        cache_layer: str | None = None
        transcript_cache_hit = False
        analysis_cache_hit = False

        try:
            if should_cancel and await should_cancel():
                raise Exception("Task cancelled")

            if progress_callback:
                await progress_callback(10, "Downloading video...", "processing")

            if source_type == "youtube":
                video_info = await async_get_youtube_video_info(url, task_id=task_id)
                if video_info:
                    duration = video_info.get("duration", 0)
                    if duration and duration > config.max_video_duration:
                        mins = config.max_video_duration // 60
                        raise Exception(
                            f"Video is too long ({duration // 60} min). "
                            f"Maximum allowed duration is {mins} minutes."
                        )

                video_path = await VideoService.download_video(url, task_id=task_id)
                if not video_path:
                    raise Exception("Failed to download video")
            else:
                video_path = VideoService.resolve_local_video_path(url)
                if not video_path.exists():
                    raise Exception("Video file not found")

            validator = VideoService._get_validator()
            is_valid, validation_error = await validator.validate_async(video_path)
            if not is_valid:
                raise Exception(validation_error or "Video validation failed")

            file_duration = VideoService._get_file_duration(video_path)
            if file_duration and file_duration > config.max_video_duration:
                mins = config.max_video_duration // 60
                raise Exception(
                    f"Video is too long ({int(file_duration) // 60} min). "
                    f"Maximum allowed duration is {mins} minutes."
                )

            if should_cancel and await should_cancel():
                raise Exception("Task cancelled")

            if progress_callback:
                await progress_callback(30, "Generating transcript...", "processing")

            transcript_started = perf_counter()
            transcript: Optional[str] = None
            if transcript_cache and transcript_cache_key:
                transcript = await transcript_cache.get_transcript(transcript_cache_key)
                transcript_cache_hit = bool(transcript)
                metrics.record_cache_lookup(
                    layer="redis",
                    payload="transcript",
                    hit=transcript_cache_hit,
                )
                if transcript_cache_hit:
                    cache_layer = "redis"

            if transcript is None and cached_transcript:
                transcript = cached_transcript
                transcript_cache_hit = True
                cache_layer = cache_layer or "postgres"

            if transcript is None:
                transcript = await VideoService.generate_transcript(
                    video_path,
                    processing_mode=processing_mode,
                )
                if transcript_cache and transcript_cache_key:
                    await transcript_cache.set_transcript(
                        transcript_cache_key,
                        transcript,
                    )

            metrics.record_transcription_duration(
                perf_counter() - transcript_started,
                source_type=source_type,
                processing_mode=processing_mode,
                cache_hit=transcript_cache_hit,
            )

            if should_cancel and await should_cancel():
                raise Exception("Task cancelled")

            if progress_callback:
                await progress_callback(50, "Analyzing content with AI...", "processing")

            analysis_started = perf_counter()
            relevant_parts = None
            cached_analysis_payload: Dict[str, Any] | None = None

            if transcript_cache and analysis_cache_key:
                cached_analysis_payload = await transcript_cache.get_analysis(
                    analysis_cache_key
                )
                analysis_cache_hit = cached_analysis_payload is not None
                metrics.record_cache_lookup(
                    layer="redis",
                    payload="analysis",
                    hit=analysis_cache_hit,
                )
                if analysis_cache_hit:
                    cache_layer = "redis"
                if (
                    cached_analysis_payload is not None
                    and not VideoService._analysis_payload_has_segments(
                        cached_analysis_payload
                    )
                ):
                    logger.warning(
                        "Ignoring stale Redis analysis cache with zero segments for key %s",
                        analysis_cache_key,
                    )
                    await transcript_cache.invalidate(analysis_cache_key)
                    cached_analysis_payload = None
                    analysis_cache_hit = False
                    cache_layer = None

            if cached_analysis_payload is None and cached_analysis_json:
                try:
                    cached_analysis_payload = json.loads(cached_analysis_json)
                    if VideoService._analysis_payload_has_segments(
                        cached_analysis_payload
                    ):
                        analysis_cache_hit = True
                        cache_layer = cache_layer or "postgres"
                    else:
                        logger.warning(
                            "Ignoring stale database analysis cache with zero segments"
                        )
                        cached_analysis_payload = None
                except Exception:
                    cached_analysis_payload = None

            if cached_analysis_payload is not None:
                segments = cached_analysis_payload.get("most_relevant_segments", [])

                class _SimpleResult:
                    def __init__(self, payload: Dict[str, Any]):
                        self.summary = payload.get("summary")
                        self.key_topics = payload.get("key_topics")
                        self.most_relevant_segments = payload.get(
                            "most_relevant_segments", []
                        )

                relevant_parts = _SimpleResult(
                    {
                        "summary": cached_analysis_payload.get("summary"),
                        "key_topics": cached_analysis_payload.get("key_topics", []),
                        "most_relevant_segments": segments,
                    }
                )

            if relevant_parts is None:
                relevant_parts = await VideoService.analyze_transcript(
                    transcript,
                    target_clip_duration_seconds=target_clip_duration_seconds,
                )
                analysis_payload = {
                    "summary": relevant_parts.summary if relevant_parts else None,
                    "key_topics": relevant_parts.key_topics if relevant_parts else [],
                    "most_relevant_segments": [
                        (
                            segment
                            if isinstance(segment, dict)
                            else segment.model_dump()
                        )
                        for segment in relevant_parts.most_relevant_segments
                    ],
                }
                if (
                    transcript_cache
                    and analysis_cache_key
                    and VideoService._analysis_payload_has_segments(analysis_payload)
                ):
                    await transcript_cache.set_analysis(
                        analysis_cache_key,
                        analysis_payload,
                    )
                elif transcript_cache and analysis_cache_key:
                    await transcript_cache.invalidate(analysis_cache_key)

            metrics.record_analysis_duration(
                perf_counter() - analysis_started,
                processing_mode=processing_mode,
                cache_hit=analysis_cache_hit,
            )

            if should_cancel and await should_cancel():
                raise Exception("Task cancelled")

            if progress_callback:
                await progress_callback(70, "Creating video clips...", "processing")

            raw_segments = relevant_parts.most_relevant_segments
            segments_json: List[Dict[str, Any]] = []
            for segment in raw_segments:
                if isinstance(segment, dict):
                    virality = segment.get("virality") or {}
                    segment_payload = {
                        "start_time": segment.get("start_time"),
                        "end_time": segment.get("end_time"),
                        "text": segment.get("text", ""),
                        "relevance_score": segment.get("relevance_score", 0.0),
                        "reasoning": segment.get("reasoning", ""),
                        "virality_score": segment.get(
                            "virality_score",
                            virality.get("total_score", 0),
                        ),
                        "hook_score": segment.get(
                            "hook_score",
                            virality.get("hook_score", 0),
                        ),
                        "engagement_score": segment.get(
                            "engagement_score",
                            virality.get("engagement_score", 0),
                        ),
                        "value_score": segment.get(
                            "value_score",
                            virality.get("value_score", 0),
                        ),
                        "shareability_score": segment.get(
                            "shareability_score",
                            virality.get("shareability_score", 0),
                        ),
                        "hook_type": segment.get(
                            "hook_type",
                            virality.get("hook_type"),
                        ),
                    }
                else:
                    virality = getattr(segment, "virality", None)
                    segment_payload = {
                        "start_time": segment.start_time,
                        "end_time": segment.end_time,
                        "text": segment.text,
                        "relevance_score": segment.relevance_score,
                        "reasoning": segment.reasoning,
                        "virality_score": getattr(virality, "total_score", 0),
                        "hook_score": getattr(virality, "hook_score", 0),
                        "engagement_score": getattr(virality, "engagement_score", 0),
                        "value_score": getattr(virality, "value_score", 0),
                        "shareability_score": getattr(
                            virality, "shareability_score", 0
                        ),
                        "hook_type": getattr(virality, "hook_type", None),
                    }
                segments_json.append(segment_payload)

            if processing_mode == "fast":
                segments_json = segments_json[: config.fast_mode_max_clips]

            analysis_json = json.dumps(
                {
                    "summary": relevant_parts.summary if relevant_parts else None,
                    "key_topics": relevant_parts.key_topics if relevant_parts else [],
                    "most_relevant_segments": segments_json,
                }
            )

            return {
                "segments": segments_json,
                "segments_to_render": segments_json,
                "video_path": str(video_path),
                "clips": [],
                "summary": relevant_parts.summary if relevant_parts else None,
                "key_topics": relevant_parts.key_topics if relevant_parts else None,
                "transcript": transcript,
                "analysis_json": analysis_json,
                "cache_hit": transcript_cache_hit and analysis_cache_hit,
                "cache_layer": cache_layer,
            }

        except Exception as exc:
            logger.error("Error in video processing pipeline: %s", exc)
            raise
