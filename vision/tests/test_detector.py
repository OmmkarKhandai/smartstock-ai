"""Tests for the detection result handling.

These test the counting and reporting around the model, not the model
itself — YOLOv8's accuracy is Ultralytics' problem, and asserting it
here would be testing someone else's weights. What is worth testing is
the logic this project added: which detections are kept, how they become
a count, and what confidence is reported alongside it.
"""

import pytest

from vision.detector import DEFAULT_CONFIDENCE, Detection, DetectionResult


def det(label: str, confidence: float = 0.9) -> Detection:
    return Detection(label=label, confidence=confidence, box=(0.0, 0.0, 10.0, 10.0))


def test_counting_a_class():
    result = DetectionResult([det("bottle"), det("bottle"), det("cup")])

    assert result.count_of("bottle") == 2
    assert result.count_of("cup") == 1


def test_counting_a_class_that_was_not_seen():
    """An empty shelf is a real answer, not a missing one."""
    result = DetectionResult([det("cup")])

    assert result.count_of("bottle") == 0


def test_counts_are_ordered_most_common_first():
    result = DetectionResult([det("cup"), det("bottle"), det("bottle")])

    assert list(result.counts()) == ["bottle", "cup"]


def test_mean_confidence_of_nothing_is_zero():
    """Not an error and not None — nothing was seen, with no certainty."""
    assert DetectionResult([]).mean_confidence == 0.0


def test_mean_confidence_averages_the_kept_detections():
    result = DetectionResult([det("bottle", 0.9), det("bottle", 0.7)])

    assert result.mean_confidence == pytest.approx(0.8)


def test_a_count_from_marginal_detections_reports_lower_confidence():
    """Three certain bottles and three doubtful ones both count three;
    the confidence is what tells them apart."""
    certain = DetectionResult([det("bottle", 0.95) for _ in range(3)])
    doubtful = DetectionResult([det("bottle", 0.46) for _ in range(3)])

    assert certain.count_of("bottle") == doubtful.count_of("bottle") == 3
    assert certain.mean_confidence > doubtful.mean_confidence


def test_the_default_confidence_floor_is_strict():
    """A false positive here becomes a false discrepancy alert about a
    shelf nobody touched, so the default leans towards missing one."""
    assert DEFAULT_CONFIDENCE >= 0.4
