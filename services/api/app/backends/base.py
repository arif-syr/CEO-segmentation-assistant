from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:  # only for type hints; numpy is a runtime dep anyway
    import numpy as np

    from ..repository import ImageRecord


@dataclass
class InstanceResult:
    """One predicted instance.

    `geometry` is GeoJSON (Polygon/MultiPolygon) in the image's CRS when the
    image is georeferenced, otherwise in pixel coordinates. The backend is
    responsible for mask→polygon conversion because it owns access to the
    source raster's affine transform; callers never see raw pixel masks.
    """

    geometry: dict[str, Any]
    score: float | None = None
    logits: "np.ndarray | None" = None  # C×256×256 low-res logits (interactive path only)
    extra: dict[str, Any] = field(default_factory=dict)


class Backend(ABC):
    """Synchronous model interface; the API serializes calls onto a worker
    thread (single consumer GPU, single loaded model)."""

    @abstractmethod
    def load(self) -> None:
        """Load model weights. Called once, off the event loop; may download
        gated checkpoints (requires HF_TOKEN) on first run."""

    @property
    @abstractmethod
    def loaded(self) -> bool: ...

    @abstractmethod
    def predict_interactive(
        self,
        image: "ImageRecord",
        points: list[tuple[float, float]] | None,
        point_labels: list[int] | None,
        box: list[float] | None,
        mask_input: "np.ndarray | None",
        coord_space: str,  # "pixel" | "lonlat"
        multimask_output: bool = True,
    ) -> InstanceResult:
        """Point/box (optionally + prior-mask logits) → single best instance."""

    @abstractmethod
    def predict_concept(self, image: "ImageRecord", text: str) -> list[InstanceResult]:
        """Text prompt → every matching instance (PCS head).

        Visual-exemplar prompting is intentionally absent: samgeo's SamGeo3
        wrapper only accepts a text prompt (verified against samgeo3.py), and
        no lower-level exemplar API in vendor/sam3 has been confirmed yet.
        The route returns a clear "not supported" error instead of silently
        ignoring exemplars.
        """

    @abstractmethod
    def run_tiled(
        self,
        image: "ImageRecord",
        text: str,
        tile_size: int,
        overlap: int,
        output_dir: str,
    ) -> dict[str, Any]:
        """Full-scene sliding-window sweep; returns output artifact URIs.
        Long-running — only ever called from the async job runner."""
