# SmartStock AI — camera stock verification

The computer vision half of M8: count what a camera can see at a storage
position and post it to `/stock-checks`, so the discrepancy alerting
built in M8 runs on a real observation rather than a hand-typed number.

## Why this is its own package and its own virtualenv

It needs a camera, and the camera belongs to the host OS — WSL has no
`/dev/video*` without USB passthrough. `backend/` and `ml/` run in the
Linux venv; this runs in a Windows one. Same repo, two interpreters.

`torch` is also hundreds of megabytes, and there is no reason for the
API image or the forecasting job to carry it.

## What this honestly is

**Real detection, on a real frame, from a real camera.** YOLOv8
pretrained on COCO, which knows 80 everyday categories — `bottle`,
`cup`, `banana`, `apple` and so on.

**Not a model trained on your products.** It can count bottles; it
cannot tell a Cola 330 from a Water 500, because nothing has ever shown
it one. So a product is configured with the COCO class that stands in
for it, and the count is a count of that class. Closing that gap needs a
labelled dataset of your own stock — a data-collection job, not a coding
one.

## Setup

```powershell
python -m venv vision\.venv
vision\.venv\Scripts\python.exe -m pip install -r vision\requirements.txt
```

The model weights (~6MB) download themselves on first use.

## Use

```powershell
# Which cameras actually open? Laptops enumerate infra-red sensors too.
vision\.venv\Scripts\python.exe -m vision --list-cameras

# Look and report. Touches no API — run this while pointing at a shelf.
vision\.venv\Scripts\python.exe -m vision detect --coco-class bottle --save frame.jpg

# Count and post it, letting the server compare and alert.
vision\.venv\Scripts\python.exe -m vision check `
    --email <simulator login> --position SHELF-A --product COLA-330
```

`--save` writes the frame with boxes drawn on it, which is the quickest
way to see whether the model saw what you think it saw.

## Details worth knowing

- **The first frames are discarded.** A webcam's exposure takes a moment
  to settle, and the first frame is usually dark — which a detector
  reads as "nothing there", producing a discrepancy alert about a
  perfectly full shelf.
- **The confidence floor is deliberately strict** (0.45). Lower it and
  the detector finds bottles in wallpaper; each of those is a false
  "more units than expected" alert.
- **Confidence is reported to the API.** Three certain bottles and three
  doubtful ones both count three — the confidence is what tells them
  apart afterwards.
- **The camera is always released**, even when detection raises, or the
  device stays locked against every other program until the process
  exits.
- Nothing leaves the machine. Frames are held in memory, and only a
  count and a confidence are sent to the API.
