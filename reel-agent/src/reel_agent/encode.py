"""Encoder settings for standard and high quality.

Standard: every step uses fast H.264 at CRF 20, which is quick but loses a little detail
each time a clip is re-encoded. High (and 4K): in-between files are near-lossless (CRF 10)
so detail is only really compressed once, in the final pass, which uses a slower, sharper setting.
"""
from __future__ import annotations

_state = {"quality": "standard", "uhd": False}


def configure(plan) -> None:
    _state["quality"] = plan.quality
    _state["uhd"] = plan.resolution == "4k"


def high() -> bool:
    return _state["quality"] == "high"


def segment_args() -> list[str]:
    """For in-between clips that get re-encoded later."""
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "10" if high() else "20"]


def final_args() -> list[str]:
    if not high():
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]
    if _state["uhd"]:
        return ["-c:v", "libx264", "-preset", "medium", "-crf", "17", "-profile:v", "high", "-level", "5.2"]
    return ["-c:v", "libx264", "-preset", "slow", "-crf", "16", "-profile:v", "high"]


def audio_bitrate() -> str:
    return "256k" if high() else "160k"
