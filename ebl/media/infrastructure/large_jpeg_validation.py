import os
import subprocess
from typing import BinaryIO

from ebl.media.application.backfill_plan import SourceRejected


def validate_large_jpeg(content: BinaryIO) -> None:
    """Validate coding tables and entropy with libjpeg-turbo's bounded decoder."""
    descriptor = content.fileno()
    content.seek(0, os.SEEK_END)
    content.seek(0)
    try:
        result = subprocess.run(
            [
                "djpeg",
                "-strict",
                "-maxmemory",
                "256m",
                "-maxscans",
                "100",
                "-scale",
                "1/8",
            ],
            stdin=descriptor,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
            check=False,
        )
    except OSError as error:
        raise SourceRejected("review", "jpeg-validator-unavailable") from error
    except subprocess.TimeoutExpired as error:
        raise SourceRejected("review", "jpeg-validation-timeout") from error
    finally:
        content.seek(0, os.SEEK_END)
        content.seek(0)
    if result.returncode:
        raise SourceRejected("review", "jpeg-failed-bounded-validation")
