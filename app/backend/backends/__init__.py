"""ChromaCore RGB hardware backend plugins."""

from app.backend.backends.base import CHANNEL_ORDERS, RGBBackend, RGBDevice, remap_rgb
from app.backend.backends.mock_backend import MockBackend
from app.backend.backends.openrgb_backend import OpenRGBBackend
from app.backend.backends.steelseries_backend import SteelSeriesBackend

__all__ = [
    "CHANNEL_ORDERS",
    "RGBBackend",
    "RGBDevice",
    "remap_rgb",
    "OpenRGBBackend",
    "SteelSeriesBackend",
    "MockBackend",
]
