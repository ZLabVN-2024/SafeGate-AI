"""Chạy edge gateway: uv run checkin gateway --camera cam-01 [--source video.mp4] [--show] [--mode lane]

Mỗi chốt (lane) chạy một tiến trình gateway riêng với camera của chốt đó; các chốt độc lập với nhau.
"""

import json
import logging
import threading
import time
from collections import deque
from datetime import UTC, datetime, timedelta

import cv2
import httpx

from checkin.config import get_settings
from checkin.gateway.barrier import BarrierController
from checkin.gateway.client import BackendClient, EventSender, PreviewSender
from checkin.gateway.detectors import HelmetDetector, ObjectDetector, UniformClassifier
from checkin.gateway.gallery import Gallery, GallerySnapshot
from checkin.gateway.lane import LaneAnnouncer, LaneConfig, LanePipeline
from checkin.gateway.overlay import (
    draw_live,
    draw_panel,
    draw_tags,
    result_tag,
    rider_line,
    summarize,
    vehicle_line,
    verdict,
)
from checkin.gateway.pipeline import Decision, EvidenceEncoder, Pipeline, PipelineConfig
from checkin.gateway.source import Frame, VideoSource, list_webcams
from checkin.rules import DEFAULT_POLICY, is_exempt
from checkin.vision.face import FaceAnalyzer
from checkin.vision.vehicle_family import VehicleFamilyClassifier
from checkin.vision.vehicle_type import VehicleTypeClassifier

log = logging.getLogger("checkin.gateway")

HEARTBEAT_S = 2.0  # nhẹ; gallery chỉ tải lại khi version đổi; ngắn để đổi nguồn video trên web có hiệu lực nhanh


class GallerySync(threading.Thread):
    """Heartbeat định kỳ: báo gallery_version đang dùng, nhận policy/cấu hình camera, tải lại gallery khi cần."""

    def __init__(self, client: BackendClient, gallery: Gallery, model_version: str, camera_id: str, pipeline_ref):
        super().__init__(daemon=True, name="gallery-sync")
        self.client = client
        self.gallery = gallery
        self.model_version = model_version
        self.camera_id = camera_id
        self.pipeline_ref = pipeline_ref
        self.names: dict[int, str] = {}
        self.policy: dict = {}
        self.cameras: dict = {}  # cấu hình camera mới nhất từ backend (nguồn video ở chế độ --serve)
        self.station: dict = {}  # trạng thái nguồn đang chạy, báo lên web qua heartbeat
        self.barrier: BarrierController | None = None  # barrier của chốt: nhận cấu hình / lệnh tay qua heartbeat
        self.on_policy = None  # callback(policy) sau mỗi heartbeat (loa chốt dùng nội dung loa mới nhất)
        self._stop = threading.Event()
        self._webcam_list: list[dict] | None = None
        self._webcam_t = 0.0

    def sync_once(self) -> dict:
        p = self.pipeline_ref()
        station = {**self.station, "webcams": self._webcams()}
        if self.barrier is not None:
            station["barrier"] = self.barrier.status()
        stats = {**(dict(p.stats) if p else {}), "station": station}
        hb = self.client.heartbeat(get_settings().gateway_id, self.gallery.version, [self.camera_id], stats)
        if hb["force_sync"] or hb["gallery_version"] != self.gallery.version:
            payload = self.client.gallery()
            snap = GallerySnapshot.from_payload(payload, self.model_version)
            skipped = len(payload["items"]) - snap.matrix.shape[0]
            self.gallery.replace(snap)
            self.names = self.client.person_names()
            log.info(
                "Đã tải gallery v%s: %d embedding%s",
                snap.version,
                snap.matrix.shape[0],
                f" (bỏ {skipped} embedding khác model)" if skipped else "",
            )
            # Báo ngay version mới cho backend
            self.client.heartbeat(get_settings().gateway_id, self.gallery.version, [self.camera_id], stats)
        self.policy = hb["policy"]
        self.cameras = hb["cameras"]
        if self.barrier is not None:
            self.barrier.configure(((hb["cameras"].get(self.camera_id) or {}).get("config") or {}).get("barrier"))
            for action in (hb.get("barrier_cmds") or {}).get(self.camera_id, []):
                self.barrier.manual_command(action)
        if self.on_policy:
            self.on_policy(hb["policy"])
        if p:
            cam = hb["cameras"].get(self.camera_id, {})
            p.cfg.update(hb["policy"], cam.get("config") or {})
        return hb

    def _webcams(self) -> list[dict]:
        """Danh sách webcam cắm vào trạm (quét lại mỗi 10 giây để nhận webcam vừa cắm / rút)."""
        now = time.monotonic()
        if now - self._webcam_t > 10.0 or self._webcam_list is None:
            try:
                self._webcam_list = list_webcams()
            except Exception:
                log.exception("Lỗi quét webcam")
                self._webcam_list = []
            self._webcam_t = now
        return self._webcam_list

    def run(self) -> None:
        while not self._stop.wait(HEARTBEAT_S):
            try:
                self.sync_once()
            except httpx.HTTPError as e:
                log.warning("Heartbeat lỗi: %s", e)
            except Exception:
                log.exception("Lỗi đồng bộ gallery")

    def stop(self) -> None:
        self._stop.set()


TAG_SHOW_S = 3.0  # nhãn kết quả vẽ trên hình bao lâu sau khi có kết quả (chi tiết vẫn ở cột kết quả trên web)
LANE_STATE = {"idle": "Chờ", "present": "Có người", "capture": "Đang chụp", "leaving": "Xong - chờ đi khỏi"}


def _draw_lane(img, pipeline: LanePipeline, panel: dict, with_panel: bool = True):
    """with_panel=False: chỉ vẽ khung nhận diện (ảnh gửi lên trang giám sát, kết quả hiện bằng popup trên web)."""
    out = img.copy()
    H, W = out.shape[:2]
    rx1, ry1, rx2, ry2 = pipeline.cfg.roi
    if (rx1, ry1, rx2, ry2) != (0.0, 0.0, 1.0, 1.0):  # chỉ vẽ vùng chốt khi đã giới hạn
        cv2.rectangle(out, (int(rx1 * W), int(ry1 * H)), (int(rx2 * W) - 1, int(ry2 * H) - 1), (0, 255, 255), 1)
    v = pipeline.visit
    if with_panel and v is not None and pipeline.state in ("present", "capture"):
        x1, y1, x2, y2 = v.box.astype(int)
        cv2.rectangle(out, (x1, y1), (x2, y2), (0, 200, 0) if pipeline.state == "capture" else (200, 200, 200), 3)
        if v.vehicle_box is not None:
            bx = v.vehicle_box.astype(int)
            cv2.rectangle(out, tuple(bx[:2]), tuple(bx[2:]), (255, 120, 0), 3)
    if not with_panel:
        # Ảnh cho trang giám sát: đang kiểm tra -> khung người/xe/mũ; có kết quả -> nhãn kết quả cạnh từng người
        if v is not None and pipeline.state in ("present", "capture"):
            riders = [r.box for r in v.riders] or [v.box]
            helm = pipeline.helmet._last_dets if pipeline.helmet.available and pipeline.helmet._last_img is img else []
            return draw_live(img, riders, v.vehicle_box, helm)
        now = time.monotonic()
        tags = [
            t
            for t in (panel.get("tags") or {}).values()
            if t.get("visit") == pipeline.visits and now - t.get("shown_at", now) <= TAG_SHOW_S
        ]
        if tags and pipeline.state == "leaving":
            return draw_tags(img, tags)
        return img.copy()
    title = f"{pipeline.cfg.camera_id}  |  {LANE_STATE.get(pipeline.state, pipeline.state)}  |  lượt {pipeline.visits}"
    if pipeline.state in ("present", "capture"):  # học sinh mới vào chốt: không hiện kết quả của lượt trước
        lines = [("Đang kiểm tra...", (240, 240, 240))]
    else:
        lines = panel.get("lines") or []
    return draw_panel(out, title, lines)


def _draw(img, pipeline: Pipeline, names: dict[int, str]):
    out = img.copy()
    for d in pipeline.last_dets:
        x1, y1, x2, y2 = d.box.astype(int)
        if d.cls == "person" and d.track_id is not None:
            tr = pipeline.tracks.get(d.track_id)
            label = f"T{d.track_id}"
            color = (200, 200, 200)
            if tr is not None:
                if tr.decided:
                    color = (0, 200, 0) if tr.label.startswith("#") else (0, 0, 255)
                    lbl = tr.label
                    if lbl.startswith("#"):
                        pid = int(lbl[1:].split()[0])
                        lbl = names.get(pid, lbl) + lbl[len(str(pid)) + 1 :]
                    label += f" {lbl}"
                else:
                    label += f" faces={len(tr.samples)}" + (" IN" if tr.approach_ts is not None else "")
            cv2.rectangle(out, (x1, y1), (x2, y2), color, 2)
            cv2.putText(out, label, (x1, max(15, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2)
        else:
            cv2.rectangle(out, (x1, y1), (x2, y2), (255, 120, 0), 2)
            cv2.putText(out, d.cls, (x1, y2 + 15), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 120, 0), 1)
    s = pipeline.stats
    cv2.putText(
        out,
        f"gallery v{pipeline.gallery.version} | events {s['events']} | infer {s['infer_ms']:.0f}ms",
        (10, 25),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (0, 255, 255),
        2,
    )
    return out


def run_gateway(
    camera_id: str,
    source: str | None = None,
    show: bool = False,
    realtime: bool = True,
    max_seconds: float | None = None,
    output_jsonl: str | None = None,
    dry_run: bool = False,
    no_send: bool = False,
    record: str | None = None,
    mode: str | None = None,
    policy_override: dict | None = None,
    serve: bool = False,
) -> dict:
    """serve=True: chạy liên tục, nguồn video lấy theo cấu hình camera trên web (đổi nguồn không cần khởi động lại);
    hết video thì chờ nguồn mới (hoặc phát lại nếu camera bật "loop")."""
    s = get_settings()
    providers = s.onnx_providers.split(",")
    faces = FaceAnalyzer(s.models_dir / s.face_model_pack, providers)
    helmet_path = s.helmet_model or str(s.models_dir / "helmet.pt")
    helmet = HelmetDetector(helmet_path)
    log.info("Mũ bảo hiểm: %s", helmet_path if helmet.available else "chưa có model (bỏ qua)")
    vtype_path = s.vehicle_cls_model or str(s.models_dir / "vehicle_cls.pt")
    vehicle_type = VehicleTypeClassifier(vtype_path)
    log.info("Phân loại dáng xe máy: %s", vtype_path if vehicle_type.available else "chưa có model (bỏ qua)")
    family_path = s.vehicle_family_model or str(s.models_dir / "vehicle_family_cls.pt")
    vehicle_family = VehicleFamilyClassifier(family_path)
    log.info("Nhóm xe (xe đạp/xe điện/xe máy): %s", family_path if vehicle_family.available else "chưa có model")
    uniform_path = s.uniform_cls_model or str(s.models_dir / "uniform_cls.pt")
    uniform = UniformClassifier(uniform_path)
    log.info("Phân loại đồng phục: %s", uniform_path if uniform.available else "chưa có model (bỏ qua)")
    gallery = Gallery()
    policy: dict = dict(DEFAULT_POLICY)
    cam_config: dict = {}

    client = None if dry_run else BackendClient(s.api_url, s.gateway_api_key)
    pipeline_holder: dict[str, Pipeline | LanePipeline] = {}
    sync = None
    if client is not None:
        sync = GallerySync(client, gallery, faces.model_version, camera_id, lambda: pipeline_holder.get("p"))
        hb = sync.sync_once()
        cam = hb["cameras"].get(camera_id)
        if cam is None:
            raise SystemExit(f"Camera {camera_id} chưa được khai báo ở backend (uv run checkin seed-demo)")
        policy, cam_config = hb["policy"], cam.get("config") or {}
        source = source or cam["source_uri"]
    if serve and sync is None:
        raise SystemExit("--serve cần backend (không dùng cùng --dry-run)")
    if source is None and not serve:
        raise SystemExit("Cần --source khi chạy --dry-run")
    policy = {**policy, **(policy_override or {})}
    mode = mode or cam_config.get("mode") or "stream"
    cfg = LaneConfig(camera_id=camera_id) if mode == "lane" else PipelineConfig(camera_id=camera_id)
    yolo_name = s.lane_yolo_model if mode == "lane" else s.yolo_model
    yolo_path = s.models_dir / yolo_name
    detector = ObjectDetector(yolo_path if yolo_path.exists() else yolo_name)
    log.info("Phát hiện người/xe: %s", yolo_name)
    cfg.update(policy, cam_config)

    announcer = None
    if mode == "lane":
        from checkin.tts import BackgroundSpeaker

        from checkin.audio import CuePlayer

        speaker = BackgroundSpeaker(int(policy.get("tts_voice_rate") or 170)) if policy.get("tts_enabled") else None
        # Trình phát luôn sẵn sàng; bật / tắt bằng policy audio_enabled (đổi trên web, trạm nhận ở lần đồng bộ kế tiếp)
        announcer = LaneAnnouncer(speaker, policy, play=CuePlayer())
        if sync:
            sync.on_policy = lambda pol: setattr(announcer, "policy", {**pol, **(policy_override or {})})
    # Barrier qua USB serial (ESP32): chỉ ở chế độ chốt
    barrier = BarrierController(cam_config.get("barrier")) if mode == "lane" else None
    if sync:
        sync.barrier = barrier
    # Bảng kết quả lượt gần nhất trên màn hình chốt; xe chở nhiều người: mỗi người một khối (theo event_id)
    panel: dict = {"visit": None, "head": [], "blocks": {}, "lines": [], "tags": {}}

    def render_panel() -> None:
        panel["lines"] = panel["head"] + [x for b in panel["blocks"].values() for x in b]

    def on_result(meta: dict, res: dict) -> None:
        ev = res.get("event") or {}
        if barrier is not None and ev:
            barrier.on_result(meta["event_id"], ev)  # kể cả bản trùng: backend vẫn trả kết luận của lượt đó
        if announcer is None or not res.get("created"):
            return
        spoken = announcer.result(ev)
        tag = panel["tags"].get(meta["event_id"])
        if tag is not None:
            # Kết luận chính thức của backend (có xét xe đã đăng ký) thay cho bản dự kiến. Người chưa nhận diện
            # thì backend không tạo vi phạm: giữ bản đánh giá tại trạm, chỉ cập nhật tên.
            p = ev.get("person") or {}
            who = p.get("full_name") and (p["full_name"] + (f" · {p['class_name']}" if p.get("class_name") else ""))
            if ev.get("exempt"):
                # Backend xác nhận thầy cô / nhân viên: luôn hợp lệ (thay bản dự kiến nếu trạm chưa biết loại người)
                panel["tags"][meta["event_id"]] = {
                    **result_tag(meta, who, [], exempt=True),
                    "visit": tag["visit"],
                    "shown_at": tag.get("shown_at", time.monotonic()),
                }
            elif ev.get("violations"):
                panel["tags"][meta["event_id"]] = {
                    **result_tag(meta, who, ev["violations"]),
                    "visit": tag["visit"],
                    "shown_at": tag.get("shown_at", time.monotonic()),
                }
            elif who:
                tag["who"] = who
        line = verdict(ev.get("violations") or [], ev.get("person"), preview=False)
        block = panel["blocks"].get(meta["event_id"])
        if block is not None:
            keep = [x for x in block if not x[0].startswith(("Đạt", "VI PHẠM", "Chưa nhận", "Hợp lệ"))]
            panel["blocks"][meta["event_id"]] = keep + [line]
            render_panel()
        log.info("Chốt %s: %s | loa: %s", camera_id, line[0], spoken)

    # no_send: vẫn lấy gallery/cấu hình từ backend nhưng không ghi event (dùng khi đánh giá replay)
    sender = EventSender(None if no_send else client, on_result=on_result)
    out_file = open(output_jsonl, "w", encoding="utf-8") if output_jsonl else None  # noqa: SIM115
    encoder = EvidenceEncoder(sender.submit)

    cur: dict = {"src": None, "base": datetime.now(UTC), "source": source}

    def clock(f: Frame) -> datetime:
        # File: thời gian = lúc bắt đầu phát + vị trí trong video (lặp lại được); live: giờ thực
        src = cur["src"]
        if src is not None and src.is_file:
            return cur["base"] + timedelta(seconds=f.ts)
        return datetime.fromtimestamp(f.wall, UTC)

    def on_decision(d: Decision) -> None:
        names = sync.names if sync else {}
        pid = d.meta["person_id"]
        who = names.get(pid, "unknown") if pid else "unknown"
        # Loại người theo gallery đang dùng: thầy cô / nhân viên -> luôn đi luồng hợp lệ (không xét mũ/xe/đồng phục)
        ptype = gallery.snapshot.person_types.get(pid) if pid else None
        exempt = is_exempt(ptype)
        log.info(
            "Lượt vào: track %s -> %s%s (score %.2f, %s)",
            d.track_id,
            who,
            " [thầy cô - hợp lệ]" if exempt else "",
            d.meta["face_confidence"],
            d.meta["observations"]["vehicle"].get("class") or "walking",
        )
        if out_file:
            rec = {**d.meta, "video_ts": d.meta["metrics"]["decision_ts"], "source": cur["source"]}
            out_file.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
            out_file.flush()
        if announcer is not None:
            lane = d.meta["observations"].get("lane") or {}
            if lane.get("visit") != panel["visit"]:
                panel.update(visit=lane.get("visit"), head=[], blocks={}, tags={})
            from checkin.rules import evaluate as _evaluate

            viol0 = (
                []
                if exempt
                else [
                    {"violation_type": r.violation_type, "result": r.result, "detail": r.detail}
                    for r in _evaluate(d.meta["observations"], [], announcer.policy)
                ]
            )
            if barrier is not None:
                local = {
                    "person": {"full_name": names.get(pid, f"#{pid}"), "person_type": ptype} if pid else None,
                    "exempt": exempt,
                    "violations": viol0,
                }
                barrier.on_decision(d.meta["event_id"], lane.get("visit"), local)
                if client is None or no_send:  # không có backend: kết luận tại trạm là kết luận cuối
                    barrier.on_result(d.meta["event_id"], local)
            panel["tags"][d.meta["event_id"]] = {
                **result_tag(d.meta, None if who == "unknown" else who, viol0, exempt=exempt),
                "visit": lane.get("visit"),
                "shown_at": time.monotonic(),
            }
            if (lane.get("riders") or 1) > 1:
                if not panel["head"]:
                    vl = vehicle_line(d.meta)
                    panel["head"] = [vl] if vl else []
                panel["blocks"][d.meta["event_id"]] = [rider_line(d.meta, who, lane.get("rider", 0), exempt)]
            else:
                panel["blocks"] = {d.meta["event_id"]: summarize(d.meta, who, exempt)}
            render_panel()
        if announcer is not None and (client is None or no_send):
            # Không gửi backend: tự áp luật (coi như học sinh chưa đăng ký xe) để xem trước, đánh dấu "dự kiến"
            from checkin.rules import evaluate

            res = [] if exempt else evaluate(d.meta["observations"], [], announcer.policy)
            viol = [{"violation_type": r.violation_type, "result": r.result, "detail": r.detail} for r in res]
            person = {"full_name": names.get(pid, f"#{pid}"), "person_type": ptype} if pid else None
            panel["blocks"][d.meta["event_id"]].append(verdict(viol, person if exempt else None, preview=True))
            render_panel()
            spoken = announcer.result({"person": person, "violations": viol, "exempt": exempt}, visit=lane.get("visit"))
            log.info("Chốt %s: %s | loa: %s", camera_id, panel["blocks"][d.meta["event_id"]][-1][0], spoken)
        encoder(d)

    if mode == "lane":
        pipeline = LanePipeline(
            cfg,
            detector,
            faces,
            gallery,
            helmet,
            uniform,
            on_decision,
            clock,
            vehicle_type,
            on_prompt=announcer.prompt,
            vehicle_family=vehicle_family,
        )
    else:
        pipeline = Pipeline(cfg, detector, faces, gallery, helmet, uniform, on_decision, clock, vehicle_type)
    pipeline_holder["p"] = pipeline
    pipeline.warmup()
    start_wall = time.time()
    station = {"source": None, "state": "idle", "error": None}
    if sync:
        sync.station = station
        sync.start()

    # Hình có khung nhận diện cho camera trực tiếp trên web
    preview = (
        PreviewSender(client, camera_id, s.preview_interval_s, s.preview_width)
        if client and s.preview_interval_s > 0
        else None
    )
    ticks: deque[float] = deque(maxlen=30)  # đo số khung xử lý mỗi giây
    writer = None  # ghi lại khung hình có khung nhận diện (--record)

    def run_source(uri: str, should_stop=lambda: False) -> str:
        """Chạy một nguồn tới khi hết video ("ended"), có yêu cầu đổi nguồn ("changed"), lỗi ("error") hoặc thoát."""
        nonlocal writer
        # Video file mới (kể cả phát lại cùng file) quay timestamp về 0. Không để cache
        # chống trùng và ByteTrack của nguồn trước làm mất lượt ở lần phát này.
        pipeline.reset_for_source()
        station.update(source=uri, state="starting", error=None)
        try:
            src = VideoSource(uri, target_fps=s.gateway_fps, realtime=realtime).start()
        except (FileNotFoundError, RuntimeError) as e:
            msg = f"Không tìm thấy video: {uri}" if isinstance(e, FileNotFoundError) else str(e)
            log.error("%s", msg)
            station.update(state="error", error=msg)
            return "error"
        cur.update(src=src, base=datetime.now(UTC), source=uri)
        station["state"] = "playing"
        log.info("Gateway chạy: camera=%s chế độ=%s nguồn=%s gallery=v%s", camera_id, mode, uri, gallery.version)
        last: Frame | None = None
        reason = "ended"
        try:
            for frame in src.frames():
                last = frame
                pipeline.process(frame)
                if barrier is not None:
                    barrier.lane_state = pipeline.state
                ticks.append(time.monotonic())
                send_preview = preview is not None and preview.due()
                if show or record or send_preview:
                    names = sync.names if sync else {}
                    if mode == "lane":
                        view = _draw_lane(frame.image, pipeline, panel) if show or record else None
                        web_view = _draw_lane(frame.image, pipeline, panel, with_panel=False) if send_preview else None
                    else:
                        view = web_view = _draw(frame.image, pipeline, names)
                if record:
                    if writer is None:
                        h, w = view.shape[:2]
                        writer = cv2.VideoWriter(record, cv2.VideoWriter_fourcc(*"mp4v"), src.target_fps, (w, h))
                    writer.write(view)
                if send_preview:
                    span = ticks[-1] - ticks[0] if len(ticks) > 1 else 0
                    fps = (len(ticks) - 1) / span if span > 0 else None
                    extra = {"state": pipeline.state, "visit": pipeline.visits} if mode == "lane" else None
                    preview.offer(web_view, fps, extra)
                if show:
                    cv2.imshow(f"checkin {camera_id}", view)
                    if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                        reason = "quit"
                        break
                if max_seconds and time.time() - start_wall > max_seconds:
                    reason = "quit"
                    break
                if should_stop():
                    reason = "changed"
                    break
            pipeline.flush(last)
        finally:
            src.stop()
            cur["src"] = None
            if barrier is not None:
                barrier.lane_state = None
                barrier.reset("dừng / đổi nguồn video")
        station["state"] = "ended" if reason == "ended" else station["state"]
        return reason

    def wanted() -> tuple[str | None, int, bool]:
        """Nguồn camera đang được chọn trên web: (source_uri, source_rev, loop)."""
        cam = (sync.cameras.get(camera_id) if sync else None) or {}
        c = cam.get("config") or {}
        return cam.get("source_uri") or None, int(c.get("source_rev") or 0), bool(c.get("loop"))

    try:
        if not serve:
            run_source(source)
        else:
            log.info("Trạm chạy chế độ phục vụ: camera=%s, chọn nguồn video trên web", camera_id)
            done: tuple | None = None  # nguồn vừa phát xong / lỗi: chờ người dùng chọn lại hoặc phát lại
            while True:
                uri, rev, loop = wanted()
                if not uri:
                    station.update(source=None, state="idle", error=None)
                    time.sleep(0.5)
                    continue
                if done == (uri, rev):
                    time.sleep(0.5)
                    continue
                key = (uri, rev)
                reason = run_source(uri, lambda k=key: wanted()[:2] != k)
                if reason == "quit":
                    break
                if reason in ("ended", "error") and not (reason == "ended" and loop and wanted()[:2] == key):
                    done = key
                else:
                    done = None
    except KeyboardInterrupt:
        log.info("Dừng gateway")
    finally:
        if sync:
            sync.stop()
        if barrier is not None:
            barrier.close()
        encoder.close()
        sender.close()
        if preview is not None:
            preview.close()
        if out_file:
            out_file.close()
        if writer is not None:
            writer.release()
        if show:
            cv2.destroyAllWindows()
    stats = {**pipeline.stats, "sent": sender.sent, "send_failed": sender.failed}
    log.info("Thống kê: %s", stats)
    return stats
