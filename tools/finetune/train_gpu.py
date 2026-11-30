"""Tinh chỉnh model phân loại YOLO-cls hoàn toàn trên GPU (ít tốn CPU/RAM).

Ảnh được giải mã đúng một lần và để sẵn trên GPU (uint8); tăng cường dữ liệu (cắt ngẫu nhiên, lật, đổi sáng/tương phản)
chạy trên GPU. Lưu checkpoint đúng định dạng Ultralytics để YOLO(path) dùng như model thường.
"""

import copy
import datetime
import random
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

PRE = 248  # cạnh ảnh lưu trên GPU; cắt ngẫu nhiên 224 khi học
SIZE = 224


def _load(f: Path) -> np.ndarray | None:
    img = cv2.imread(str(f))
    if img is None:
        return None
    h, w = img.shape[:2]
    s = PRE / min(h, w)
    img = cv2.resize(img, (max(PRE, round(w * s)), max(PRE, round(h * s))), interpolation=cv2.INTER_AREA)
    h, w = img.shape[:2]
    y, x = (h - PRE) // 2, (w - PRE) // 2
    return cv2.cvtColor(img[y : y + PRE, x : x + PRE], cv2.COLOR_BGR2RGB)


def _augment(x: torch.Tensor) -> torch.Tensor:
    """x: B x 3 x PRE x PRE uint8 trên GPU -> B x 3 x SIZE x SIZE float [0, 1]."""
    B = x.shape[0]
    x = x.float() / 255.0
    out = torch.empty(B, 3, SIZE, SIZE, device=x.device)
    for i in range(B):
        s = random.randint(int(PRE * 0.75), PRE)  # phóng to/thu nhỏ nhẹ
        y0, x0 = random.randint(0, PRE - s), random.randint(0, PRE - s)
        crop = x[i : i + 1, :, y0 : y0 + s, x0 : x0 + s]
        out[i] = F.interpolate(crop, size=(SIZE, SIZE), mode="bilinear", align_corners=False)[0]
    flip = torch.rand(B, device=x.device) < 0.5
    out[flip] = out[flip].flip(-1)
    bright = 1 + (torch.rand(B, 1, 1, 1, device=x.device) - 0.5) * 0.4
    contrast = 1 + (torch.rand(B, 1, 1, 1, device=x.device) - 0.5) * 0.4
    mean = out.mean(dim=(1, 2, 3), keepdim=True)
    out = ((out - mean) * contrast + mean) * bright
    # xóa ngẫu nhiên một mảng nhỏ (giống erasing của Ultralytics)
    for i in range(B):
        if random.random() < 0.2:
            eh, ew = random.randint(20, 70), random.randint(20, 70)
            ey, ex = random.randint(0, SIZE - eh), random.randint(0, SIZE - ew)
            out[i, :, ey : ey + eh, ex : ex + ew] = random.random()
    return out.clamp(0, 1)


def fit_gpu(ds: Path, base: Path, out: Path, epochs: int = 15, lr: float = 1e-3, freeze_backbone: bool = False,
            batch: int = 64, seed: int = 0, balance: float = 0.5, smoothing: float = 0.0) -> dict:
    """ds/train/<lớp>/*.jpg -> out (.pt Ultralytics). Giữ thứ tự lớp của model gốc nếu trùng tên, lớp mới thêm cuối."""
    from ultralytics import YOLO

    random.seed(seed)
    torch.manual_seed(seed)
    dev = torch.device("cuda")
    base_yolo = YOLO(str(base))
    model = base_yolo.model
    old_names = [model.names[i] for i in range(len(model.names))]
    classes = sorted(d.name for d in (ds / "train").iterdir() if d.is_dir())
    names = [n for n in old_names if n in classes] + [n for n in classes if n not in old_names]
    head = model.model[-1]
    if names != old_names:  # đổi số lớp: tạo lại tầng cuối, giữ trọng số các lớp cũ
        lin = head.linear
        new = nn.Linear(lin.in_features, len(names))
        with torch.no_grad():
            for j, n in enumerate(names):
                if n in old_names:
                    k = old_names.index(n)
                    new.weight[j] = lin.weight[k]
                    new.bias[j] = lin.bias[k]
        head.linear = new
    model.names = dict(enumerate(names))
    model.nc = len(names)
    if hasattr(model, "yaml"):
        model.yaml["nc"] = len(names)

    xs, ys = [], []
    for j, n in enumerate(names):
        for f in sorted((ds / "train" / n).glob("*.jpg")):
            img = _load(f)
            if img is not None:
                xs.append(torch.from_numpy(img).permute(2, 0, 1).to(dev))
                ys.append(j)
    X = torch.stack(xs)
    Y = torch.tensor(ys, device=dev)
    del xs
    counts = torch.bincount(Y, minlength=len(names)).float()
    # cân bằng lớp mức vừa (balance=0.5: căn bậc hai): cân bằng hoàn toàn làm lớp đông nhất (thường phục) bị xem nhẹ
    weights = ((counts.sum() / (len(names) * counts.clamp(min=1))) ** balance).to(dev)

    model = model.float().to(dev)
    for p in model.parameters():
        p.requires_grad = True
    if freeze_backbone:
        for p in model.parameters():
            p.requires_grad = False
        for p in head.parameters():
            p.requires_grad = True
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=lr, weight_decay=5e-4)
    steps = epochs * ((len(Y) + batch - 1) // batch)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=lr, total_steps=steps, pct_start=0.1)
    scaler = torch.amp.GradScaler("cuda")
    loss_fn = nn.CrossEntropyLoss(weight=weights, label_smoothing=smoothing)
    for ep in range(epochs):
        model.train()
        if freeze_backbone:  # giữ BatchNorm của phần bị khóa ở chế độ suy luận
            for m in model.modules():
                if isinstance(m, nn.BatchNorm2d) and not any(q.requires_grad for q in m.parameters()):
                    m.eval()
        perm = torch.randperm(len(Y), device=dev)
        tot, correct, seen = 0.0, 0, 0
        for b in range(0, len(Y), batch):
            idx = perm[b : b + batch]
            xb, yb = _augment(X[idx]), Y[idx]
            with torch.autocast("cuda", dtype=torch.float16):
                logits = model(xb)
                logits = logits[0] if isinstance(logits, (list, tuple)) else logits
                loss = loss_fn(logits.float(), yb)
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            sched.step()
            tot += float(loss) * len(yb)
            correct += int((logits.argmax(1) == yb).sum())
            seen += len(yb)
        print(f"epoch {ep + 1}/{epochs} loss {tot / seen:.4f} acc {correct / seen:.3f}", flush=True)
    model.eval()
    del X
    torch.cuda.empty_cache()
    ckpt = {
        "model": copy.deepcopy(model).half(),
        "date": datetime.datetime.now().isoformat(),
        "train_args": {"task": "classify", "imgsz": SIZE},
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    torch.save(ckpt, out)
    return {"names": names, "counts": {n: int(c) for n, c in zip(names, counts.tolist())}}
