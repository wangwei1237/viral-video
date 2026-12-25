"""Compatibility wrapper — use media_prep.py for local image/video/audio preparation."""
from media_prep import frame_image, main  # noqa: F401

if __name__ == "__main__":
    raise SystemExit(main())
