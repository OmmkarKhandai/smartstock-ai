"""Command line entry point: `python -m vision`.

    python -m vision --list-cameras
    python -m vision detect --coco-class bottle
    python -m vision check  --email <login> --position SHELF-A \
                            --product COLA-330 --coco-class bottle

`detect` looks and reports; it touches no API and is the right thing to
run while pointing the camera at a shelf. `check` does the same and
posts the count as a stock check, letting the server compare it with
what it believes and raise a discrepancy if the two disagree.

Must run on the host OS, not WSL — a camera needs to exist.
"""

import argparse
import sys

from vision.camera import CameraError, available_cameras, capture_frame
from vision.client import ApiError, DEFAULT_BASE_URL, VisionClient
from vision.detector import DEFAULT_CONFIDENCE, DEFAULT_MODEL, detect

SIMULATOR_PASSWORD = "simulated-hardware-1"


def build_parser() -> argparse.ArgumentParser:
    # Camera options live on a shared parent rather than the top-level
    # parser, so they can be written *after* the subcommand. Argparse
    # otherwise demands `-m vision --coco-class bottle detect`, which is
    # the opposite of how anyone expects a CLI to read.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--camera", type=int, default=0)
    common.add_argument("--model", default=DEFAULT_MODEL)
    common.add_argument(
        "--confidence", type=float, default=DEFAULT_CONFIDENCE,
        help="Floor for keeping a detection. Lower finds more, including "
             "things that are not there.",
    )
    common.add_argument(
        "--coco-class", default="bottle",
        help="The COCO class standing in for the product. YOLOv8 is "
             "pretrained on everyday categories, so it counts bottles — "
             "it has never been shown your SKUs.",
    )
    common.add_argument("--save", default=None, help="Write the annotated frame here.")

    parser = argparse.ArgumentParser(
        prog="python -m vision",
        description="Count stock with a camera and report it to SmartStock.",
    )
    parser.add_argument(
        "--list-cameras", action="store_true",
        help="Probe for cameras that actually open, then exit.",
    )

    sub = parser.add_subparsers(dest="command", required=False)

    sub.add_parser(
        "detect", parents=[common], help="Look and report. Touches no API."
    )

    check = sub.add_parser(
        "check", parents=[common], help="Count and post a stock check."
    )
    check.add_argument("--base-url", default=DEFAULT_BASE_URL)
    check.add_argument("--email", required=True)
    check.add_argument("--password", default=SIMULATOR_PASSWORD)
    check.add_argument("--tenant-id", default=None)
    check.add_argument(
        "--position", required=True, help="Storage position code, e.g. SHELF-A."
    )
    check.add_argument("--product", required=True, help="Product SKU.")
    return parser


def _capture_and_count(args) -> tuple[int, float, object]:
    frame = capture_frame(args.camera)
    result = detect(
        frame.image,
        model_name=args.model,
        confidence=args.confidence,
        only={args.coco_class},
    )
    count = result.count_of(args.coco_class)

    print(f"camera            {frame.camera_index} ({frame.width}x{frame.height})")
    print(f"model             {args.model} (COCO-pretrained)")
    print(f"confidence floor  {args.confidence}")
    print(f"counting          {args.coco_class}")
    print(f"found             {count}")
    if result.detections:
        print(f"mean confidence   {result.mean_confidence:.2f}")

    if args.save:
        _save_annotated(frame.image, result, args.save)
        print(f"annotated frame   {args.save}")

    return count, result.mean_confidence, frame


def _save_annotated(image, result, path: str) -> None:
    """Draw the boxes so a human can check what the model actually saw."""
    import cv2

    annotated = image.copy()
    for detection in result.detections:
        x1, y1, x2, y2 = (int(v) for v in detection.box)
        cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 200, 0), 2)
        cv2.putText(
            annotated,
            f"{detection.label} {detection.confidence:.2f}",
            (x1, max(0, y1 - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (0, 200, 0),
            1,
        )
    cv2.imwrite(path, annotated)


def run_detect(args) -> int:
    _capture_and_count(args)
    return 0


def run_check(args) -> int:
    with VisionClient(base_url=args.base_url) as client:
        if not client.health():
            print(f"Backend not reachable at {args.base_url}.", file=sys.stderr)
            return 1
        client.login(args.email, args.password, args.tenant_id)

        position = next(
            (p for p in client.positions() if p["code"] == args.position), None
        )
        if position is None:
            print(f"No storage position with code {args.position!r}.", file=sys.stderr)
            return 1
        product = next(
            (p for p in client.products() if p["sku"] == args.product), None
        )
        if product is None:
            print(f"No product with SKU {args.product!r}.", file=sys.stderr)
            return 1

        count, confidence, _frame = _capture_and_count(args)

        check = client.post_stock_check(
            machine_id=position["machine_id"],
            storage_position_id=position["id"],
            product_id=product["id"],
            counted_units=count,
            confidence=round(confidence, 4) if count else None,
        )

        print()
        print(f"position          {args.position}")
        print(f"product           {args.product}")
        print(f"counted           {check['counted_units']}")
        print(f"system expected   {check['expected_units']}")
        print(f"discrepancy       {check['discrepancy']:+d}")

        raised = [
            a
            for a in client.open_discrepancies()
            if a["machine_id"] == position["machine_id"]
        ]
        if raised:
            print(f"alert             [{raised[0]['severity']}] {raised[0]['message']}")
        else:
            print("alert             none — the difference was within tolerance")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.list_cameras:
        found = available_cameras()
        print(f"cameras that open: {found or 'none'}")
        return 0 if found else 1

    if args.command is None:
        build_parser().print_help()
        return 1

    try:
        if args.command == "check":
            return run_check(args)
        return run_detect(args)
    except CameraError as error:
        print(f"Camera problem: {error}", file=sys.stderr)
        return 1
    except ApiError as error:
        print(f"API problem: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
