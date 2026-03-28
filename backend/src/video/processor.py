"""
High-performance video processing module using ffmpeg-python.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Optional
import logging
import shutil
import subprocess

import ffmpeg

logger = logging.getLogger(__name__)


@dataclass
class VideoInfo:
    """Video metadata from ffprobe."""

    width: int
    height: int
    duration: float
    fps: float
    codec: str
    has_audio: bool


class FFmpegVideoProcessor:
    """
    High-performance video processor using ffmpeg-python.

    Faster than MoviePy for extraction, crop, scale, and subtitle burn-in.
    """

    def __init__(self):
        self._verify_ffmpeg_installed()

    @staticmethod
    def _verify_ffmpeg_installed() -> None:
        """Check if ffmpeg is available."""
        try:
            subprocess.run(
                ["ffmpeg", "-version"],
                capture_output=True,
                check=True,
                timeout=5,
            )
        except (
            FileNotFoundError,
            subprocess.TimeoutExpired,
            subprocess.CalledProcessError,
        ) as exc:
            raise RuntimeError(
                "ffmpeg not found. Install ffmpeg before enabling the fast video processor."
            ) from exc

    @staticmethod
    def get_video_info(video_path: Path) -> VideoInfo:
        """Get video metadata using ffprobe."""
        try:
            probe = ffmpeg.probe(str(video_path))
            video_stream = next(
                (stream for stream in probe["streams"] if stream["codec_type"] == "video"),
                None,
            )
            if not video_stream:
                raise ValueError("No video stream found in file")

            has_audio = any(
                stream["codec_type"] == "audio" for stream in probe["streams"]
            )
            fps_str = video_stream.get("r_frame_rate", "30/1")
            numerator, denominator = fps_str.split("/")
            fps = float(numerator) / float(denominator)

            return VideoInfo(
                width=int(video_stream["width"]),
                height=int(video_stream["height"]),
                duration=float(probe["format"]["duration"]),
                fps=fps,
                codec=video_stream["codec_name"],
                has_audio=has_audio,
            )
        except ffmpeg.Error as exc:
            logger.error(
                "FFprobe error: %s",
                exc.stderr.decode() if exc.stderr else str(exc),
            )
            raise ValueError(f"Failed to probe video: {exc}") from exc

    @staticmethod
    def create_clip(
        input_path: Path,
        output_path: Path,
        start_time: float,
        end_time: float,
        target_width: int = 1080,
        target_height: int = 1920,
        crop_params: Optional[dict] = None,
        preset: str = "medium",
        crf: int = 23,
    ) -> bool:
        """Extract and process a clip from video."""
        try:
            duration = end_time - start_time
            if duration <= 0:
                raise ValueError("Clip duration must be greater than zero")

            info = FFmpegVideoProcessor.get_video_info(input_path)
            width_even = target_width - (target_width % 2)
            height_even = target_height - (target_height % 2)

            if (
                crop_params is None
                and width_even == info.width
                and height_even == info.height
            ):
                (
                    ffmpeg
                    .input(str(input_path), ss=start_time, t=duration)
                    .output(
                        str(output_path),
                        c="copy",
                        movflags="+faststart",
                    )
                    .overwrite_output()
                    .run(capture_stdout=True, capture_stderr=True)
                )
                logger.debug("Created clip via stream copy: %s", output_path.name)
                return True

            source = ffmpeg.input(str(input_path), ss=start_time, t=duration)
            video_stream = source.video
            audio_stream = source.audio if info.has_audio else None
            if crop_params:
                video_stream = video_stream.filter(
                    "crop",
                    crop_params["width"],
                    crop_params["height"],
                    crop_params["x"],
                    crop_params["y"],
                )

            video_stream = video_stream.filter("scale", width_even, height_even)
            output_kwargs = {
                "vcodec": "libx264",
                "preset": preset,
                "crf": crf,
                "movflags": "+faststart",
                "b:v": "2M",
            }
            if audio_stream is not None:
                output_kwargs["acodec"] = "aac"
                output_kwargs["audio_bitrate"] = "128k"
                stream = ffmpeg.output(
                    video_stream,
                    audio_stream,
                    str(output_path),
                    **output_kwargs,
                )
            else:
                output_kwargs["an"] = None
                stream = ffmpeg.output(
                    video_stream,
                    str(output_path),
                    **output_kwargs,
                )
            stream.overwrite_output().run(capture_stdout=True, capture_stderr=True)

            logger.debug("Created clip: %s", output_path.name)
            return True
        except ffmpeg.Error as exc:
            logger.error(
                "FFmpeg clip creation failed: %s",
                exc.stderr.decode() if exc.stderr else str(exc),
            )
            return False
        except Exception as exc:
            logger.error("Unexpected error creating clip: %s", exc)
            return False

    @staticmethod
    def create_clip_with_subtitles(
        input_path: Path,
        output_path: Path,
        subtitles_path: Path,
        start_time: float,
        end_time: float,
        target_width: int = 1080,
        target_height: int = 1920,
        crop_params: Optional[dict] = None,
        preset: str = "medium",
        fonts_dir: Optional[Path] = None,
        subtitle_style: Optional[str] = None,
    ) -> bool:
        """Create a clip with burned-in subtitles."""
        try:
            duration = end_time - start_time
            if duration <= 0:
                raise ValueError("Clip duration must be greater than zero")

            info = FFmpegVideoProcessor.get_video_info(input_path)
            source = ffmpeg.input(str(input_path), ss=start_time, t=duration)
            video_stream = source.video
            audio_stream = source.audio if info.has_audio else None
            if crop_params:
                video_stream = video_stream.filter(
                    "crop",
                    crop_params["width"],
                    crop_params["height"],
                    crop_params["x"],
                    crop_params["y"],
                )

            width_even = target_width - (target_width % 2)
            height_even = target_height - (target_height % 2)
            video_stream = video_stream.filter("scale", width_even, height_even)

            subs_abs = str(subtitles_path.absolute()).replace("\\", "/")
            filter_kwargs = {}
            if fonts_dir:
                filter_kwargs["fontsdir"] = str(fonts_dir.absolute()).replace("\\", "/")
            if subtitle_style:
                filter_kwargs["force_style"] = subtitle_style
            video_stream = video_stream.filter("subtitles", subs_abs, **filter_kwargs)

            output_kwargs = {
                "vcodec": "libx264",
                "preset": preset,
                "crf": 23,
                "movflags": "+faststart",
            }
            if audio_stream is not None:
                output_kwargs["acodec"] = "aac"
                output_kwargs["audio_bitrate"] = "128k"
                stream = ffmpeg.output(
                    video_stream,
                    audio_stream,
                    str(output_path),
                    **output_kwargs,
                )
            else:
                output_kwargs["an"] = None
                stream = ffmpeg.output(
                    video_stream,
                    str(output_path),
                    **output_kwargs,
                )
            stream.overwrite_output().run(capture_stdout=True, capture_stderr=True)

            logger.debug("Created clip with subtitles: %s", output_path.name)
            return True
        except ffmpeg.Error as exc:
            logger.error(
                "FFmpeg subtitle burn failed: %s",
                exc.stderr.decode() if exc.stderr else str(exc),
            )
            return False
        except Exception as exc:
            logger.error("Unexpected ffmpeg subtitle error: %s", exc)
            return False

    @staticmethod
    def concatenate_clips(
        clip_paths: list[Path],
        output_path: Path,
        preset: str = "medium",
    ) -> bool:
        """Concatenate multiple clips into one video."""
        try:
            if len(clip_paths) == 0:
                raise ValueError("No clips provided")

            if len(clip_paths) == 1:
                shutil.copy(clip_paths[0], output_path)
                return True

            concat_file = output_path.parent / f"{output_path.stem}_concat.txt"
            with concat_file.open("w", encoding="utf-8") as handle:
                for clip_path in clip_paths:
                    handle.write(f"file '{clip_path.absolute()}'\n")

            try:
                (
                    ffmpeg
                    .input(str(concat_file), format="concat", safe=0)
                    .output(str(output_path), c="copy", preset=preset)
                    .overwrite_output()
                    .run(capture_stdout=True, capture_stderr=True)
                )
            finally:
                concat_file.unlink(missing_ok=True)

            logger.debug("Concatenated %s clips", len(clip_paths))
            return True
        except ffmpeg.Error as exc:
            logger.error(
                "FFmpeg concatenation failed: %s",
                exc.stderr.decode() if exc.stderr else str(exc),
            )
            return False

    @staticmethod
    def extract_audio(
        input_path: Path,
        output_path: Path,
        start_time: Optional[float] = None,
        duration: Optional[float] = None,
    ) -> bool:
        """Extract audio from video."""
        try:
            input_kwargs = {}
            if start_time is not None:
                input_kwargs["ss"] = start_time
            if duration is not None:
                input_kwargs["t"] = duration

            (
                ffmpeg
                .input(str(input_path), **input_kwargs)
                .output(
                    str(output_path),
                    acodec="libmp3lame",
                    audio_bitrate="192k",
                )
                .overwrite_output()
                .run(capture_stdout=True, capture_stderr=True)
            )

            logger.debug("Extracted audio: %s", output_path.name)
            return True
        except ffmpeg.Error as exc:
            logger.error(
                "Audio extraction failed: %s",
                exc.stderr.decode() if exc.stderr else str(exc),
            )
            return False

    @staticmethod
    def get_thumbnail(
        input_path: Path,
        output_path: Path,
        timestamp: float = 0.0,
        width: int = 320,
        height: int = 180,
    ) -> bool:
        """Extract a thumbnail from video."""
        try:
            (
                ffmpeg
                .input(str(input_path), ss=timestamp)
                .filter("scale", width, height)
                .output(str(output_path), vframes=1)
                .overwrite_output()
                .run(capture_stdout=True, capture_stderr=True)
            )

            logger.debug("Created thumbnail: %s", output_path.name)
            return True
        except ffmpeg.Error as exc:
            logger.error(
                "Thumbnail extraction failed: %s",
                exc.stderr.decode() if exc.stderr else str(exc),
            )
            return False
