from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Tuple

CHANNEL_ORDERS: Tuple[str, ...] = ("RGB", "GRB", "BRG", "RBG", "GBR", "BGR")


def remap_rgb(r: int, g: int, b: int, order: str = "RGB") -> Tuple[int, int, int]:
    """Remap logical (R, G, B) components according to hardware channel byte order."""
    r_c = max(0, min(255, int(r)))
    g_c = max(0, min(255, int(g)))
    b_c = max(0, min(255, int(b)))
    channels = {"R": r_c, "G": g_c, "B": b_c}
    ord_norm = str(order or "RGB").upper()
    if ord_norm not in CHANNEL_ORDERS:
        ord_norm = "RGB"
    return (channels[ord_norm[0]], channels[ord_norm[1]], channels[ord_norm[2]])


@dataclass
class RGBDevice:
    id: str
    name: str
    vendor: str
    device_type: str
    backend: str
    led_count: int = 0
    zones: List[str] = field(default_factory=list)
    available_modes: List[str] = field(default_factory=lambda: ["Auto"])
    default_split_group: str = "A"
    connected: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class RGBBackend(ABC):
    """Abstract base class for ChromaCore lighting hardware adapters."""

    name: str = "base"

    @abstractmethod
    def is_connected(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def connect(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def rescan(self) -> List[RGBDevice]:
        raise NotImplementedError

    @abstractmethod
    def get_devices(self) -> List[RGBDevice]:
        raise NotImplementedError

    @abstractmethod
    def apply_device_color(
        self,
        device_id: str,
        rgb: Tuple[int, int, int],
        openrgb_mode: str = "auto",
    ) -> bool:
        """Send an RGB tuple to a device. Must be non-fatal and leave LEDs lit on shutdown."""
        raise NotImplementedError

    @abstractmethod
    def shutdown(self) -> None:
        """Stop background workers/sockets cleanly WITHOUT turning off hardware LEDs."""
        raise NotImplementedError

    def update_config(self, cfg: Dict[str, Any]) -> None:
        """Optional hook for hot-reloading backend configuration."""
        return None
