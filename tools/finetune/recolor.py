"""Đổi màu áo trong ảnh cắt thân người -> mẫu "áo cộc màu na ná áo đoàn" (thường phục xanh) để học phân biệt.
Chỉ đổi điểm ảnh thuộc áo: vùng sáng ít màu (áo trắng/xám/kẻ) hoặc vùng cùng màu chủ đạo ở giữa thân; không đổi da."""
import cv2, numpy as np

BLUES = [(108, 200, 0.80), (104, 160, 0.95), (112, 230, 0.60), (100, 120, 1.0), (116, 180, 0.45), (95, 150, 0.9),
         (114, 150, 0.32), (110, 90, 0.45), (118, 120, 0.25)]  # (H, S, hệ số V); 3 tông cuối: xanh than / xanh xám (áo phông tối màu)


def shirt_mask(img: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0].astype(int), hsv[..., 1].astype(int), hsv[..., 2].astype(int)
    H, W = img.shape[:2]
    skin = ((h <= 20) | (h >= 170)) & (s >= 40) & (s <= 170) & (v >= 70)
    # màu chủ đạo ở giữa thân (25-75% ngang, 30-70% dọc)
    core = hsv[int(H * .3):int(H * .7), int(W * .3):int(W * .7)].reshape(-1, 3).astype(int)
    light = (s < 55) & (v > 130)
    if np.mean((core[:, 1] < 55) & (core[:, 2] > 130)) > 0.35:
        m = light
    else:
        hc = int(np.median(core[:, 0])); sc = int(np.median(core[:, 1]))
        dh = np.minimum(np.abs(h - hc), 180 - np.abs(h - hc))
        m = (dh < 12) & (np.abs(s - sc) < 70) & (v > 50)
    m &= ~skin
    m = m.astype(np.uint8) * 255
    # giữ vùng liền với thân giữa (bỏ tường/xe phía sau)
    n, lab, st, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)))
    cy, cx = H // 2, W // 2
    keep = np.zeros_like(m)
    for i in range(1, n):
        x, y, w, hh, a = st[i]
        if a > 0.02 * H * W and x <= cx + W * .25 and x + w >= cx - W * .25 and y <= cy + H * .25:
            keep[lab == i] = 255
    return cv2.GaussianBlur(keep, (5, 5), 0)


def torso_masks(seg, imgs: list[np.ndarray]) -> list[np.ndarray | None]:
    """Vùng áo = mặt nạ người (YOLO-seg) của người lớn nhất gần giữa ảnh, bỏ phần đầu và da."""
    out = []
    for img, r in zip(imgs, seg.predict(imgs, imgsz=320, conf=0.3, classes=[0], retina_masks=True, verbose=False)):
        H, W = img.shape[:2]
        if r.masks is None or not len(r.masks):
            out.append(None); continue
        xy = r.boxes.xyxy.cpu().numpy()
        score = [(b[2] - b[0]) * (b[3] - b[1]) - abs((b[0] + b[2]) / 2 - W / 2) * H for b in xy]
        i = int(np.argmax(score)); b = xy[i]
        m = (r.masks.data[i].cpu().numpy() > 0.5)
        if m.shape != (H, W):
            m = cv2.resize(m.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST) > 0
        top = int(b[1] + 0.27 * (b[3] - b[1]))  # bỏ đầu/cổ
        m[:top] = False
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        h, s_, v = hsv[..., 0].astype(int), hsv[..., 1].astype(int), hsv[..., 2].astype(int)
        skin = ((h <= 20) | (h >= 170)) & (s_ >= 35) & (s_ <= 175) & (v >= 70)
        m &= ~skin
        m = cv2.morphologyEx(m.astype(np.uint8) * 255, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        out.append(cv2.GaussianBlur(m, (5, 5), 0))
    return out


def recolor(img: np.ndarray, k: int, mask: np.ndarray | None = None) -> np.ndarray | None:
    m = shirt_mask(img) if mask is None else mask
    if m.mean() < 255 * 0.08:
        return None
    H_, S_, vf = BLUES[k % len(BLUES)]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV).astype(np.float32)
    new = hsv.copy()
    new[..., 0] = H_; new[..., 1] = np.clip(S_ * (0.6 + 0.4 * hsv[..., 2] / 255), 0, 255)
    new[..., 2] = np.clip(hsv[..., 2] * vf, 0, 255)
    out = cv2.cvtColor(new.astype(np.uint8), cv2.COLOR_HSV2BGR).astype(np.float32)
    a = (m.astype(np.float32) / 255)[..., None]
    return (out * a + img.astype(np.float32) * (1 - a)).astype(np.uint8)
