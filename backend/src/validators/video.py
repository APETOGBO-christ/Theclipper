"""
Video file validation module.

Validates video files before processing to catch corrupt files,
incompatible formats, and other issues early.
"""

import logging
from pathlib import Path
from typing import Optional, Tuple
import ffmpeg

logger = logging.getLogger(__name__)


class VideoValidationError(Exception):
    """Raised when video validation fails."""
    pass


class VideoValidator:
    """
    Validates video files for processing.

    Checks:
    - File exists and is readable
    - File is a valid video format
    - Video has at least one video stream
    - Video is not corrupt
    - Duration is within acceptable range
    """

    # Supported video codecs
    SUPPORTED_CODECS = {
        'h264', 'h265', 'hevc', 'vp8', 'vp9', 'av1',
        'mpeg4', 'mpeg2video', 'theora'
    }

    # Supported container formats
    SUPPORTED_FORMATS = {
        'mp4', 'mov', 'avi', 'mkv', 'webm', 'flv', 'm4v'
    }

    def __init__(
        self,
        min_duration: float = 1.0,  # 1 second
        max_duration: float = 18000.0,  # 5 hours
        min_width: int = 320,
        min_height: int = 240,
        max_filesize_mb: int = 5000,  # 5 GB
    ):
        """
        Initialize validator with constraints.

        Args:
            min_duration: Minimum video duration in seconds
            max_duration: Maximum video duration in seconds
            min_width: Minimum video width
            min_height: Minimum video height
            max_filesize_mb: Maximum file size in MB
        """
        self.min_duration = min_duration
        self.max_duration = max_duration
        self.min_width = min_width
        self.min_height = min_height
        self.max_filesize_bytes = max_filesize_mb * 1024 * 1024

    def validate(self, video_path: Path) -> Tuple[bool, Optional[str]]:
        """
        Validate video file.

        Args:
            video_path: Path to video file

        Returns:
            Tuple of (is_valid, error_message)
            - (True, None) if valid
            - (False, "error reason") if invalid

        Example:
            >>> validator = VideoValidator()
            >>> is_valid, error = validator.validate(Path("video.mp4"))
            >>> if not is_valid:
            ...     print(f"Invalid video: {error}")
        """
        try:
            # Check file exists
            if not video_path.exists():
                return False, f"File not found: {video_path}"

            if not video_path.is_file():
                return False, f"Path is not a file: {video_path}"

            # Check file size
            file_size = video_path.stat().st_size
            if file_size == 0:
                return False, "File is empty (0 bytes)"

            if file_size > self.max_filesize_bytes:
                size_mb = file_size / (1024 * 1024)
                max_mb = self.max_filesize_bytes / (1024 * 1024)
                return False, f"File too large: {size_mb:.1f}MB (max: {max_mb}MB)"

            # Check file extension
            extension = video_path.suffix.lstrip('.').lower()
            if extension not in self.SUPPORTED_FORMATS:
                return False, (
                    f"Unsupported format: {extension}. "
                    f"Supported: {', '.join(self.SUPPORTED_FORMATS)}"
                )

            # Probe video with ffprobe
            try:
                probe = ffmpeg.probe(str(video_path))
            except ffmpeg.Error as e:
                error_msg = e.stderr.decode() if e.stderr else str(e)
                return False, f"Cannot read video file (may be corrupt): {error_msg}"

            # Check for video stream
            video_streams = [
                s for s in probe.get('streams', [])
                if s.get('codec_type') == 'video'
            ]

            if not video_streams:
                return False, "No video stream found in file"

            video_stream = video_streams[0]

            # Check codec
            codec = video_stream.get('codec_name', '').lower()
            if codec not in self.SUPPORTED_CODECS:
                return False, (
                    f"Unsupported video codec: {codec}. "
                    f"Supported: {', '.join(sorted(self.SUPPORTED_CODECS))}"
                )

            # Check resolution
            width = int(video_stream.get('width', 0))
            height = int(video_stream.get('height', 0))

            if width < self.min_width or height < self.min_height:
                return False, (
                    f"Resolution too low: {width}x{height} "
                    f"(minimum: {self.min_width}x{self.min_height})"
                )

            # Check duration
            format_info = probe.get('format', {})
            duration_str = format_info.get('duration')

            if duration_str is None:
                return False, "Cannot determine video duration"

            try:
                duration = float(duration_str)
            except ValueError:
                return False, f"Invalid duration value: {duration_str}"

            if duration < self.min_duration:
                return False, (
                    f"Video too short: {duration:.1f}s "
                    f"(minimum: {self.min_duration}s)"
                )

            if duration > self.max_duration:
                return False, (
                    f"Video too long: {duration:.1f}s "
                    f"(maximum: {self.max_duration}s)"
                )

            # Check corruption indicators
            probe_score = format_info.get('probe_score', 100)
            if probe_score < 50:
                return False, (
                    f"Video file may be corrupted "
                    f"(probe score: {probe_score}/100)"
                )

            # All checks passed
            logger.debug(
                f"✅ Video validated: {video_path.name} "
                f"({width}x{height}, {duration:.1f}s, {codec})"
            )
            return True, None

        except Exception as e:
            logger.error(f"Unexpected validation error: {e}", exc_info=True)
            return False, f"Validation error: {str(e)}"

    def validate_or_raise(self, video_path: Path) -> None:
        """
        Validate video and raise exception if invalid.

        Args:
            video_path: Path to video

        Raises:
            VideoValidationError: If video is invalid

        Example:
            >>> validator = VideoValidator()
            >>> try:
            ...     validator.validate_or_raise(Path("video.mp4"))
            ...     # Proceed with processing
            ... except VideoValidationError as e:
            ...     print(f"Invalid video: {e}")
        """
        is_valid, error_msg = self.validate(video_path)
        if not is_valid:
            raise VideoValidationError(error_msg)

    async def validate_async(self, video_path: Path) -> Tuple[bool, Optional[str]]:
        """
        Async version of validate (runs in thread pool).

        Args:
            video_path: Path to video

        Returns:
            Tuple of (is_valid, error_message)
        """
        import asyncio
        return await asyncio.to_thread(self.validate, video_path)
