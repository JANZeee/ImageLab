"""Offline localization of edited regions in two aligned RGB images."""

from collections.abc import Callable
from dataclasses import dataclass

from PIL import Image, ImageFilter

from .object_localizer import object_regions
from .pixel_regions import Box, component_boxes, max_channel_change


def envelope(before: Image.Image, after: Image.Image, params: dict) -> list[Box]:
    bounds = max_channel_change(before, after).getbbox()
    return [bounds] if bounds else []


def components(before: Image.Image, after: Image.Image, params: dict) -> list[Box]:
    difference = max_channel_change(before, after)
    threshold = params.get("low_threshold", params["channel_threshold"])
    binary = difference.point([255 * (n >= threshold) for n in range(256)])
    window = params["closing_window"]
    closed = binary.filter(ImageFilter.MaxFilter(window)).filter(ImageFilter.MinFilter(window))
    seeds = None
    if "low_threshold" in params:
        seeds = difference.point([255 * (n >= params["channel_threshold"]) for n in range(256)])
    return component_boxes(closed, params["min_area_px"], seeds)


@dataclass(frozen=True)
class GroundingStrategy:
    revision: str
    params: dict
    predict: Callable[[Image.Image, Image.Image, dict], list[Box]]


# Each predictor receives only the observed pair and its versioned parameters.
STRATEGIES = {
    "object-regions": GroundingStrategy("1", {"channel_threshold": 24, "low_threshold": 4,
        "closing_window": 5, "min_area_px": 12, "blur_radius": 3}, object_regions),
    "diff-envelope": GroundingStrategy("1", {}, envelope),
    "components": GroundingStrategy("1", {"channel_threshold": 16, "closing_window": 3,
                                         "min_area_px": 12}, components),
    "hysteresis-components": GroundingStrategy("1", {"channel_threshold": 24, "low_threshold": 4,
                                                     "closing_window": 5, "min_area_px": 48}, components),
}
