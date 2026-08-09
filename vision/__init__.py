"""Camera-based stock verification (the computer vision half of M8).

Counts what a camera can actually see at a storage position and posts it
to `/stock-checks`, so the discrepancy alerting built in M8 runs on a
real observation instead of a hand-typed number.

**Why this is a separate package rather than part of `ml/`.** It needs a
camera, and the camera is on the host OS — WSL has no `/dev/video*`
without USB passthrough. `ml/` runs in the Linux venv against the
database; this runs in a Windows venv against a webcam. Same repo, two
interpreters, and pretending otherwise would produce a package that
cannot run anywhere.

**What this honestly is.** YOLOv8 pretrained on COCO, which knows 80
everyday categories — `bottle`, `cup`, `banana`, `apple` and so on. It
is real object detection on a real frame, not a stub. What it is *not*
is a model trained on your own products: it can count bottles, but it
cannot tell a Cola 330 from a Water 500, because nothing has ever shown
it one. Closing that gap needs a labelled dataset of your own stock,
which is a data-collection job rather than a coding one.

So a product is configured with the COCO class that stands for it, and
the count is honest about being a count of that class.
"""
