"""Đánh giá nhận diện khuôn mặt trên tập ảnh công khai dạng <dataset>/<người>/*.jpg (ví dụ LFW).

Kịch bản tập mở giống tại cổng trường:
- Gallery: người có >= min_images ảnh, đăng ký `enroll` ảnh đầu tiên đạt kiểm tra chất lượng (như dashboard).
- Probe "đã đăng ký": các ảnh còn lại của những người đó (tối đa max_probes ảnh/người).
- Probe "người lạ": 1 ảnh của mỗi người không có trong gallery -> phải ra unknown.
Đo: độ chính xác rank-1/rank-5, tỷ lệ đúng / gán nhầm / unknown theo ngưỡng của policy, quét ngưỡng, thời gian.
"""

import base64
import json
import random
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from checkin.backend.services.gallery import check_image
from checkin.gateway.gallery import Gallery, GallerySnapshot
from checkin.rules import DEFAULT_POLICY
from checkin.vision.face import FaceAnalyzer


@dataclass
class Timer:
    values: list[float]

    def add(self, seconds: float) -> None:
        self.values.append(seconds * 1000)

    def summary(self) -> dict[str, float | None]:
        if not self.values:
            return {"n": 0, "mean": None, "p50": None, "p95": None}
        v = np.array(self.values)
        return {
            "n": len(v),
            "mean": round(float(v.mean()), 2),
            "p50": round(float(np.percentile(v, 50)), 2),
            "p95": round(float(np.percentile(v, 95)), 2),
        }


def _largest_central_face(faces, shape):
    """Ảnh LFW có thể có người phía sau: lấy mặt lớn và gần tâm nhất."""
    h, w = shape[:2]

    def score(f):
        cx, cy = (f.bbox[0] + f.bbox[2]) / 2, (f.bbox[1] + f.bbox[3]) / 2
        dist = np.hypot(cx - w / 2, cy - h / 2) / max(h, w)
        return f.width * f.height * (1 - dist)

    return max(faces, key=score) if faces else None


def run(
    analyzer: FaceAnalyzer,
    dataset: Path,
    min_images: int = 6,
    enroll: int = 3,
    max_probes: int = 10,
    strangers: int = 1000,
    threshold: float | None = None,
    margin: float | None = None,
    seed: int = 0,
) -> dict[str, Any]:
    threshold = DEFAULT_POLICY["face_match_threshold"] if threshold is None else threshold
    margin = DEFAULT_POLICY["face_match_margin"] if margin is None else margin
    rng = random.Random(seed)
    people = sorted(p for p in dataset.iterdir() if p.is_dir())
    images = {p.name: sorted(p.glob("*.jpg")) + sorted(p.glob("*.png")) for p in people}
    known_ids = [n for n, imgs in images.items() if len(imgs) >= min_images]
    others = [n for n in images if n not in set(known_ids)]
    stranger_ids = rng.sample(others, min(strangers, len(others)))

    t_read, t_det, t_embed, t_quality, t_match = (Timer([]) for _ in range(5))

    def load(path: Path) -> np.ndarray | None:
        t0 = time.perf_counter()
        img = cv2.imread(str(path))
        t_read.add(time.perf_counter() - t0)
        return img

    # ---- Đăng ký
    items, enrolled, enroll_rejected = [], {}, 0
    reject_reasons: dict[str, int] = {}
    t_enroll_start = time.perf_counter()
    for pid, name in enumerate(known_ids):
        used = []
        for path in images[name]:
            if len(used) >= enroll:
                break
            img = load(path)
            if img is None:
                continue
            t0 = time.perf_counter()
            face, report, issues = check_image(analyzer, img)
            t_quality.add(time.perf_counter() - t0)
            if issues:
                enroll_rejected += 1
                for i in issues:
                    key = i.split("(")[0].strip()
                    reject_reasons[key] = reject_reasons.get(key, 0) + 1
                continue
            t0 = time.perf_counter()
            analyzer.embed_faces(img, [face])
            t_embed.add(time.perf_counter() - t0)
            used.append(path)
            items.append((pid, face.embedding))
        if used:
            enrolled[name] = (pid, set(used))
    enroll_seconds = time.perf_counter() - t_enroll_start

    gallery = Gallery()
    payload = {
        "gallery_version": 1,
        "items": [
            {
                "embedding_id": i,
                "person_id": pid,
                "person_type": "student",
                "model_version": "x",
                "embedding": base64.b64encode(e.astype(np.float32).tobytes()).decode(),
            }
            for i, (pid, e) in enumerate(items)
        ],
    }
    gallery.replace(GallerySnapshot.from_payload(payload))

    # ---- Probe
    probes: list[tuple[int | None, Path]] = []
    for name, (pid, used) in enrolled.items():
        rest = [p for p in images[name] if p not in used]
        rng.shuffle(rest)
        probes += [(pid, p) for p in rest[:max_probes]]
    probes += [(None, rng.choice(images[n])) for n in stranger_ids]

    results = []  # (gt, top1_pid, top1_score, top2_score, rank)
    no_face = 0
    for gt, path in probes:
        img = load(path)
        if img is None:
            continue
        t0 = time.perf_counter()
        faces = analyzer.detect(img, 0.5)
        t_det.add(time.perf_counter() - t0)
        face = _largest_central_face(faces, img.shape)
        if face is None:
            no_face += 1
            results.append((gt, None, 0.0, 0.0, None))
            continue
        t0 = time.perf_counter()
        analyzer.embed_faces(img, [face])
        t_embed.add(time.perf_counter() - t0)
        t0 = time.perf_counter()
        m = gallery.match(face.embedding, threshold=-1.0, margin=-1.0, top_k=5)
        t_match.add(time.perf_counter() - t0)
        cands = m.candidates
        top1 = cands[0] if cands else {"person_id": None, "score": 0.0}
        top2 = cands[1]["score"] if len(cands) > 1 else -1.0
        rank = next((i + 1 for i, c in enumerate(cands) if c["person_id"] == gt), None) if gt is not None else None
        results.append((gt, top1["person_id"], top1["score"], top2, rank))

    def decide(t: float, mg: float) -> dict[str, Any]:
        kc = kw = ku = sa = su = 0
        for gt, pid, s1, s2, _ in results:
            accepted = pid is not None and s1 >= t and s1 - s2 >= mg
            if gt is None:
                sa += accepted
                su += not accepted
            elif not accepted:
                ku += 1
            elif pid == gt:
                kc += 1
            else:
                kw += 1
        nk, ns = kc + kw + ku, sa + su
        return {
            "threshold": t,
            "margin": mg,
            "known_correct": round(kc / nk, 4) if nk else None,
            "known_wrong_person": round(kw / nk, 4) if nk else None,
            "known_unknown_frr": round(ku / nk, 4) if nk else None,
            "stranger_accepted_far": round(sa / ns, 4) if ns else None,
        }

    known = [r for r in results if r[0] is not None]
    rank1 = sum(1 for r in known if r[4] == 1) / len(known) if known else None
    rank5 = sum(1 for r in known if r[4] is not None) / len(known) if known else None
    return {
        "dataset": str(dataset),
        "model_version": analyzer.model_version,
        "gallery_people": len(enrolled),
        "gallery_embeddings": len(items),
        "enroll_images_rejected_by_quality": enroll_rejected,
        "enroll_reject_reasons": reject_reasons,
        "probes_known": len(known),
        "probes_strangers": len(results) - len(known),
        "probes_no_face": no_face,
        "rank1_accuracy": round(rank1, 4) if rank1 is not None else None,
        "rank5_accuracy": round(rank5, 4) if rank5 is not None else None,
        "at_policy_threshold": decide(threshold, margin),
        "threshold_sweep": [decide(t, margin) for t in (0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60)],
        "timing_ms": {
            "read_image": t_read.summary(),
            "detect_face": t_det.summary(),
            "embed_face": t_embed.summary(),
            "enroll_quality_check": t_quality.summary(),
            "match_gallery": t_match.summary(),
        },
        "enroll_total_s": round(enroll_seconds, 2),
    }


def main(dataset: str, report: str | None, cpu: bool = False, **kw) -> dict[str, Any]:
    from checkin.config import get_settings

    s = get_settings()
    providers = ["CPUExecutionProvider"] if cpu else s.onnx_providers.split(",")
    analyzer = FaceAnalyzer(s.models_dir / s.face_model_pack, providers)
    # Khởi động model trước khi đo thời gian
    dummy = np.zeros((480, 640, 3), np.uint8)
    analyzer.detect(dummy)
    analyzer.recognizer.embed([np.zeros((112, 112, 3), np.uint8)])
    res = run(analyzer, Path(dataset), **kw)
    res["providers"] = analyzer.recognizer.session.get_providers()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if report:
        Path(report).write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return res
