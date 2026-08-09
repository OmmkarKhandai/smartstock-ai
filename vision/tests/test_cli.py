"""Tests for the command line surface.

No camera and no API — argument handling only, so these run in CI on a
machine with neither.
"""

import pytest

from vision.__main__ import build_parser
from vision.detector import DEFAULT_CONFIDENCE, DEFAULT_MODEL


def test_detect_needs_no_credentials():
    """Pointing a camera at a shelf to see what it makes of it should
    not require an account."""
    args = build_parser().parse_args(["detect"])

    assert args.command == "detect"
    assert args.coco_class == "bottle"


def test_check_requires_the_things_it_posts_against():
    parser = build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args(["check"])  # no --email, --position, --product


def test_check_accepts_a_full_invocation():
    args = build_parser().parse_args(
        [
            "check",
            "--email", "sim@example.com",
            "--position", "SHELF-A",
            "--product", "COLA-330",
        ]
    )

    assert args.position == "SHELF-A"
    assert args.product == "COLA-330"


def test_defaults_match_the_detector_module():
    args = build_parser().parse_args(["detect"])

    assert args.model == DEFAULT_MODEL
    assert args.confidence == DEFAULT_CONFIDENCE


def test_the_confidence_floor_can_be_lowered_deliberately():
    # Options come *after* the subcommand, which is how a CLI is
    # expected to read. They live on a shared parent parser to make that
    # work; argparse would otherwise demand them before it.
    args = build_parser().parse_args(["detect", "--confidence", "0.2"])

    assert args.confidence == 0.2


def test_camera_options_work_on_both_subcommands():
    detect = build_parser().parse_args(["detect", "--camera", "2"])
    check = build_parser().parse_args(
        [
            "check",
            "--camera", "2",
            "--email", "a@example.com",
            "--position", "P",
            "--product", "S",
        ]
    )

    assert detect.camera == check.camera == 2


def test_listing_cameras_needs_no_subcommand():
    args = build_parser().parse_args(["--list-cameras"])

    assert args.list_cameras is True
    assert args.command is None
