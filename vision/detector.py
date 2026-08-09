"""Counting objects in a frame with YOLOv8.

The model is pretrained on COCO and downloaded on first use (~6MB for
the nano weights). Nothing is trained here — training a detector on real
stock needs a labelled dataset of that stock, which is a data-collection
job, not a coding one.

**Confidence is a floor, not a decoration.** A detector reports a score
with every box, and at a low threshold it will happily find bottles in
wallpaper. Counting those inflates the observed stock, which produces a
"more units than expected" discrepancy about a shelf nobody touched. The
default is deliberately strict.

**The count returned is a count of a COCO class**, not of a SKU. The
caller says which class stands for which product, and the honesty about
that lives in the CLI output and the alert message rather than being
quietly dropped.
"""

from dataclasses import dataclass, field
from functools import lru_cache

# Nano: smallest and fastest of the YOLOv8 family. On a laptop CPU it is
# the difference between a second and most of a minute per frame, and a
# stock count does not need the accuracy of the larger weights.
DEFAULT_MODEL = "yolov8n.pt"

# Below this a detection is treated as noise. 0.45 is high for a demo and
# about right for counting: a false positive here becomes a false alert.
DEFAULT_CONFIDENCE = 0.45


@dataclass
class Detection:
    label: str
    confidence: float
    box: tuple[float, float, float, float]  # x1, y1, x2, y2


@dataclass
class DetectionResult:
    detections: list[Detection] = field(default_factory=list)
    model: str = DEFAULT_MODEL
    confidence_floor: float = DEFAULT_CONFIDENCE

    def count_of(self, label: str) -> int:
        return sum(1 for d in self.detections if d.label == label)

    def counts(self) -> dict[str, int]:
        tally: dict[str, int] = {}
        for detection in self.detections:
            tally[detection.label] = tally.get(detection.label, 0) + 1
        return dict(sorted(tally.items(), key=lambda item: -item[1]))

    @property
    def mean_confidence(self) -> float:
        """Averaged over kept detections; 0.0 when nothing was found.

        Reported to the API as the check's confidence, so a count made
        from three marginal boxes is visibly weaker than one made from
        three certain ones.
        """
        if not self.detections:
            return 0.0
        return sum(d.confidence for d in self.detections) / len(self.detections)


@lru_cache(maxsize=2)
def _load(model_name: str):
    """Load the weights once per process.

    Cached because construction reads the file and builds the graph —
    doing that per frame would dominate the runtime of a watch loop.
    """
    from ultralytics import YOLO

    return YOLO(model_name)


def detect(
    image,
    *,
    model_name: str = DEFAULT_MODEL,
    confidence: float = DEFAULT_CONFIDENCE,
    only: set[str] | None = None,
) -> DetectionResult:
    """Run the detector over one frame.

    `only` restricts the result to the classes the caller cares about; a
    kitchen behind the shelf is full of things COCO recognises, and none
    of them are stock.
    """
    model = _load(model_name)
    # verbose=False: ultralytics otherwise prints a line per frame to
    # stdout, which is noise in a CLI and nonsense in a log.
    raw = model.predict(image, conf=confidence, verbose=False)

    detections: list[Detection] = []
    for result in raw:
        names = result.names
        for box in result.boxes:
            label = names[int(box.cls[0])]
            if only is not None and label not in only:
                continue
            x1, y1, x2, y2 = (float(v) for v in box.xyxy[0])
            detections.append(
                Detection(
                    label=label,
                    confidence=float(box.conf[0]),
                    box=(x1, y1, x2, y2),
                )
            )

    return DetectionResult(
        detections=detections,
        model=model_name,
        confidence_floor=confidence,
    )
