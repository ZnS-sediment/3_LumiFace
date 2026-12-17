#!/usr/bin/env python3
"""Exercise the real models and both controls on synthetic, same-source inputs.

This is a wiring check, NOT independent accuracy evidence. In particular, planar
warps cannot simulate real 3-D head rotation or reveal a hidden part of a face.
"""

import json
import os
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient
from skimage import data

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))


def perturbations(image):
    mask = image.copy()
    cv2.fillConvexPoly(
        mask,
        np.int32([[178, 116], [224, 109], [270, 118], [251, 161], [219, 173], [191, 153]]),
        (205, 197, 164),
    )
    yield "mask", mask
    glasses = image.copy()
    for cx in (203, 246):
        cv2.ellipse(glasses, (cx, 102), (18, 12), 2, 0, 360, (30, 30, 30), 3)
    cv2.line(glasses, (221, 102), (228, 102), (30, 30, 30), 3)
    yield "glasses", glasses
    h, w = image.shape[:2]
    for scene, dx, dy in [("profile", 100, 0), ("looking_down", 0, 90), ("looking_up", 0, -90)]:
        src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
        dst = np.float32([[dy, dx], [w - dy, 0], [w + dy, h], [-dy, h - dx]])
        yield scene, cv2.warpPerspective(image, cv2.getPerspectiveTransform(src, dst), (w, h))
    y, x = np.mgrid[:h, :w]
    face = ((x - 224) / 64) ** 2 + ((y - 110) / 80) ** 2 < 1
    yield "backlight", np.where(face[..., None], image * 0.33, image * 0.3 + 175).astype(np.uint8)
    yield "uneven", (image * np.clip((x - 160) / 120, 0.18, 1)[..., None]).astype(np.uint8)
    yield "low_light", (image * 0.16).astype(np.uint8)
    yield "overexposed", np.clip(image * 1.12 + 32, 0, 255).astype(np.uint8)
    yield "colored_light", (image * [0.23, 0.45, 1]).astype(np.uint8)


def main():
    with tempfile.TemporaryDirectory() as folder:
        os.environ["LUMIFACE_DATA"] = folder
        from app.main import app
        from app.services.images import png

        image = cv2.cvtColor(data.astronaut(), cv2.COLOR_RGB2BGR)
        with TestClient(app) as client:

            def post(path, **kwargs):
                reply = client.post("/api/" + path, **kwargs)
                reply.raise_for_status()
                return reply.json()["data"]

            person = post(
                "person/register",
                data={"name": "Smoke A", "capture_id": "ref"},
                files={"files": ("ref.png", png(image), "image/png")},
            )
            items, files = [], []
            for scene, query in perturbations(image):
                name = scene + ".png"
                items.append({"filename": name, "person_id": person["id"], "scene": scene})
                files.append(("files", (name, png(query), "image/png")))
            run = post(
                "experiment/images", data={"labels": json.dumps({"items": items})}, files=files
            )
            result = client.get(f"/api/experiment/{run['id']}").json()["data"]
            assert result["status"] == "completed", result["error"]
            print(
                "Synthetic same-source smoke only:",
                result["config"]["environment"]["model"]["recognition_backbone"],
            )
            for key, summary in {**result["summary"], **result["comparison"]}.items():
                assert summary["overall"]["images"] == len(items)
                print(key, {s: v["correct"] for s, v in summary["scenes"].items() if v["images"]})
            assert set(result["comparison"]) == {"arcface", "he_arcface"}


if __name__ == "__main__":
    main()
