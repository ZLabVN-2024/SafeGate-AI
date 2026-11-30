"""Dòng lệnh: uv run checkin <lệnh> ..."""

import argparse
import json
import logging
import sys
from pathlib import Path


def _setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    for noisy in ("httpx", "httpcore", "ultralytics", "comtypes"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def cmd_init_db(args) -> None:
    from alembic import command
    from alembic.config import Config

    from checkin.backend import migrations

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(migrations.__file__).parent))
    if args.database_url:
        cfg.attributes["database_url"] = args.database_url
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")
    print("Đã cập nhật schema lên bản mới nhất")


def cmd_create_user(args) -> None:
    from sqlalchemy import select

    from checkin.backend.auth import hash_password
    from checkin.backend.db import get_sessionmaker
    from checkin.backend.models import User

    with get_sessionmaker()() as db:
        user = db.scalar(select(User).where(User.username == args.username))
        if user is None:
            user = User(username=args.username, role=args.role, password_hash="")
            db.add(user)
        user.password_hash = hash_password(args.password)
        user.role = args.role
        user.is_active = True
        db.commit()
    print(f"Đã lưu tài khoản {args.username} ({args.role})")


def cmd_seed_demo(args) -> None:
    from sqlalchemy import select

    from checkin.backend.db import get_sessionmaker
    from checkin.backend.models import Camera, SchoolClass

    with get_sessionmaker()() as db:
        if db.get(Camera, args.camera_id) is None:
            db.add(
                Camera(
                    camera_id=args.camera_id,
                    gate_name="Cổng chính",
                    source_uri=args.source,
                    config={"approach_ratio": 1.3, "approach_min_frames": 5},
                )
            )
        for name in ("10A1", "10A2", "11A1"):
            if not db.scalar(select(SchoolClass).where(SchoolClass.name == name)):
                db.add(SchoolClass(name=name, school_year="2026-2027"))
        db.commit()
    print(f"Đã tạo camera {args.camera_id} (nguồn {args.source}) và vài lớp mẫu")


def cmd_enroll_dir(args) -> None:
    """Đăng ký hàng loạt: <dir>/<mã>__<Họ tên>/*.jpg (thiếu thì tự tạo người)."""
    from sqlalchemy import select

    from checkin.backend.db import get_sessionmaker
    from checkin.backend.models import Person
    from checkin.backend.services.gallery import enroll_images
    from checkin.vision.face import get_face_analyzer

    analyzer = get_face_analyzer()
    with get_sessionmaker()() as db:
        for d in sorted(Path(args.directory).iterdir()):
            if not d.is_dir():
                continue
            code, _, name = d.name.partition("__")
            person = db.scalar(select(Person).where(Person.code == code))
            if person is None:
                person = Person(code=code, full_name=name or code, person_type=args.person_type)
                db.add(person)
                db.flush()
            files = [
                (f.name, f.read_bytes()) for f in sorted(d.iterdir()) if f.suffix.lower() in (".jpg", ".jpeg", ".png")
            ]
            results = enroll_images(db, analyzer, person, files)
            db.commit()
            ok = sum(r.accepted for r in results)
            print(f"{code} {person.full_name}: nhận {ok}/{len(results)} ảnh")
            for r in results:
                if not r.accepted:
                    print(f"   - {r.filename}: {'; '.join(r.issues)}")


def cmd_api(args) -> None:
    import uvicorn

    # Luồng camera (MJPEG) và SSE giữ kết nối lâu: không chờ chúng đóng quá 3 giây khi tắt / nạp lại code
    uvicorn.run(
        "checkin.backend.app:app", host=args.host, port=args.port, reload=args.reload, timeout_graceful_shutdown=3
    )


def cmd_worker(args) -> None:
    from checkin.backend.worker import run

    run(once=args.once)


def cmd_models(args) -> None:
    from checkin.config import get_settings
    from checkin.vision.models import download_face_pack, download_yolo

    s = get_settings()
    download_face_pack(s.models_dir, args.face_pack or s.face_model_pack)
    for name in dict.fromkeys((s.yolo_model, s.lane_yolo_model)):
        print("YOLO:", download_yolo(s.models_dir, name))


def cmd_gateway(args) -> None:
    from checkin.gateway.main import run_gateway

    run_gateway(
        camera_id=args.camera,
        source=args.source,
        show=args.show,
        realtime=not args.fast,
        max_seconds=args.max_seconds,
        output_jsonl=args.output,
        dry_run=args.dry_run,
        no_send=args.no_send,
        record=args.record,
        mode=args.mode,
        policy_override=json.loads(args.policy) if args.policy else None,
        serve=args.serve,
    )


def cmd_train_helmet(args) -> None:
    """Fine-tune YOLO phát hiện mũ bảo hiểm trên dataset công khai định dạng YOLO (data.yaml)."""
    import shutil

    import torch
    from ultralytics import YOLO

    from checkin.config import get_settings

    s = get_settings()
    model = YOLO(args.base)
    res = model.train(
        data=args.data,
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        device=0 if torch.cuda.is_available() else "cpu",
        project=str((s.models_dir / "runs").resolve()),
        name="helmet",
        exist_ok=True,
    )
    best = Path(res.save_dir) / "weights" / "best.pt"
    out = s.models_dir / "helmet.pt"
    shutil.copy(best, out)
    print(f"Đã lưu {out}. Đặt CHECKIN_HELMET_MODEL={out} trong .env để gateway dùng.")
    print("Lớp của model:", YOLO(str(out)).names)


def cmd_train_vehicle(args) -> None:
    """Huấn luyện phân loại dáng xe máy (Cub 50cc / xe thường) từ zip/thư mục Roboflow."""
    import json

    from checkin.config import get_settings
    from checkin.vision.vehicle_type import parse_mapping, train

    s = get_settings()
    mapping = parse_mapping(args.mapping)
    res = train(Path(args.data), s.models_dir, mapping, epochs=args.epochs, use_all=not args.holdout)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    print(f"Đã lưu {res['weights']}. Gateway tự dùng model này ở lần chạy sau.")


def cmd_crop_persons(args) -> None:
    """Cắt ảnh từng người từ ảnh chụp (làm dữ liệu đồng phục / thường phục)."""
    from checkin.config import get_settings
    from checkin.vision.uniform import crop_persons

    s = get_settings()
    weights = Path(args.weights) if args.weights else s.models_dir / s.yolo_model
    n = crop_persons(Path(args.src), Path(args.out), weights if weights.exists() else s.yolo_model, args.min_height)
    print(f"Đã cắt {n} ảnh người vào {args.out}")


def cmd_train_uniform(args) -> None:
    """Huấn luyện phân loại đồng phục: mỗi thư mục con của --data là một mẫu đồng phục."""
    import json

    from checkin.config import get_settings
    from checkin.vision.uniform import TORSO_FRAC, train

    s = get_settings()
    res = train(
        Path(args.data),
        Path(args.negatives),
        s.models_dir,
        epochs=args.epochs,
        top_frac=1.0 if args.full_body else TORSO_FRAC,
        extra=Path(args.gate_data) if args.gate_data else None,
        extra_repeat=args.gate_repeat,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    print(f"Đã lưu {res['weights']}. Bật luật bằng uniform_check_enabled trong Cấu hình sau khi kiểm tra ở cổng.")


def cmd_build_vehicle_crops(args) -> None:
    """Cắt ảnh xe từ tập YOLO (Roboflow "YOLOv11") theo bảng lớp -> nhóm xe."""
    from checkin.vision.vehicle_family import build_crops, parse_mapping

    counts = build_crops(Path(args.src), parse_mapping(args.map), Path(args.out), args.min_height)
    print(f"Đã cắt {sum(counts.values())} ảnh vào {args.out}: {dict(counts)}")


def cmd_train_vehicle_family(args) -> None:
    """Huấn luyện nhóm xe: xe_dap / xe_dien / xe_may (xăng)."""
    import json

    from checkin.config import get_settings
    from checkin.vision.vehicle_family import train

    res = train(
        Path(args.data),
        get_settings().models_dir,
        epochs=args.epochs,
        extra=Path(args.gate_data) if args.gate_data else None,
        extra_repeat=args.gate_repeat,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    print(f"Đã lưu {res['weights']}. Gateway (chế độ chốt) tự dùng model này ở lần chạy sau.")


def cmd_eval(args) -> None:
    from checkin.eval.evaluate import main as eval_main

    eval_main(args.ground_truth, args.results, args.report)


def cmd_eval_faces(args) -> None:
    from checkin.eval.faces import main as faces_main

    faces_main(
        args.dataset,
        args.report,
        cpu=args.cpu,
        min_images=args.min_images,
        enroll=args.enroll,
        max_probes=args.max_probes,
        strangers=args.strangers,
        threshold=args.threshold,
    )


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="checkin", description="Hệ thống điểm danh học sinh tại cổng trường")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init-db", help="Tạo/cập nhật schema (alembic upgrade head)")
    s.add_argument("--database-url")
    s.set_defaults(func=cmd_init_db)

    s = sub.add_parser("create-user", help="Tạo hoặc đặt lại mật khẩu tài khoản")
    s.add_argument("username")
    s.add_argument("--password", required=True)
    s.add_argument("--role", choices=["admin", "gate_staff", "viewer"], default="admin")
    s.set_defaults(func=cmd_create_user)

    s = sub.add_parser("seed-demo", help="Tạo camera và lớp mẫu")
    s.add_argument("--camera-id", default="cam-01")
    s.add_argument("--source", default="0", help="Chỉ số webcam, đường dẫn video hoặc URL RTSP")
    s.set_defaults(func=cmd_seed_demo)

    s = sub.add_parser("enroll-dir", help="Đăng ký khuôn mặt hàng loạt từ thư mục")
    s.add_argument("directory")
    s.add_argument("--person-type", choices=["student", "staff"], default="student")
    s.set_defaults(func=cmd_enroll_dir)

    s = sub.add_parser("api", help="Chạy backend + dashboard")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--reload", action="store_true")
    s.set_defaults(func=cmd_api)

    s = sub.add_parser("worker", help="Chạy worker nền (TTS, dọn dữ liệu)")
    s.add_argument("--once", action="store_true", help="Xử lý hết job đang chờ rồi thoát")
    s.set_defaults(func=cmd_worker)

    s = sub.add_parser("models", help="Tải model pretrained")
    s.add_argument("--face-pack", choices=["buffalo_l", "buffalo_s"])
    s.set_defaults(func=cmd_models)

    s = sub.add_parser("gateway", help="Chạy edge gateway trên webcam / video / RTSP")
    s.add_argument("--camera", default="cam-01", help="camera_id đã khai báo ở backend")
    s.add_argument("--source", help="Ghi đè nguồn video (mặc định lấy source_uri của camera)")
    s.add_argument("--show", action="store_true", help="Hiện cửa sổ xem trước có khung nhận diện")
    s.add_argument("--fast", action="store_true", help="Replay file video nhanh nhất có thể (không theo FPS gốc)")
    s.add_argument("--max-seconds", type=float, help="Dừng sau N giây")
    s.add_argument("--output", help="Ghi kết quả từng event ra file JSONL (dùng cho đánh giá)")
    s.add_argument("--dry-run", action="store_true", help="Chạy không cần backend (gallery rỗng, không gửi event)")
    s.add_argument("--no-send", action="store_true", help="Lấy gallery từ backend nhưng không gửi event (đánh giá)")
    s.add_argument("--record", help="Ghi video khung hình đã vẽ khung nhận diện (mp4)")
    s.add_argument(
        "--serve",
        action="store_true",
        help="Chạy liên tục như một trạm: nguồn video (webcam / RTSP / video tải lên) chọn trên web, "
        "đổi nguồn không cần khởi động lại; hết video thì chờ nguồn mới",
    )
    s.add_argument(
        "--mode",
        choices=["stream", "lane"],
        help="stream: quét dòng người đi vào; lane: chốt có thanh chắn, mỗi lượt một học sinh dừng lại "
        "(mặc định theo cấu hình camera 'mode', không có thì stream)",
    )
    s.add_argument(
        "--policy",
        help="Ghi đè cấu hình luật khi chạy thử (JSON), vd. '{\"uniform_check_enabled\": true}'; "
        "chỉ ảnh hưởng loa và màn hình chốt, backend vẫn dùng cấu hình của nó",
    )
    s.set_defaults(func=cmd_gateway)

    s = sub.add_parser("train-helmet", help="Huấn luyện model mũ bảo hiểm (dataset YOLO, ví dụ từ Roboflow/Kaggle)")
    s.add_argument(
        "--data", required=True, help="Đường dẫn data.yaml; lớp nên có tên kiểu helmet / no_helmet (hoặc head)"
    )
    s.add_argument("--base", default="yolo11n.pt")
    s.add_argument("--epochs", type=int, default=50)
    s.add_argument("--imgsz", type=int, default=640)
    s.add_argument("--batch", type=int, default=16)
    s.set_defaults(func=cmd_train_helmet)

    s = sub.add_parser("train-vehicle", help="Huấn luyện phân loại dáng xe máy: Cub 50cc / xe máy thường")
    s.add_argument("--data", required=True, help="File zip hoặc thư mục Roboflow dạng <split>/<lớp>/*.jpg")
    s.add_argument("--mapping", help="Gán nhãn, vd. 'dream super cub=cub_50cc,wave 110i=xe_thuong' (mặc định có sẵn)")
    s.add_argument("--epochs", type=int, default=40)
    s.add_argument("--holdout", action="store_true", help="Giữ riêng valid/test để đánh giá (mặc định học trên tất cả)")
    s.set_defaults(func=cmd_train_vehicle)

    s = sub.add_parser("crop-persons", help="Cắt ảnh từng người (đủ lớn, không bị che) từ một thư mục ảnh")
    s.add_argument("src", help="Thư mục ảnh (đọc đệ quy)")
    s.add_argument("out", help="Thư mục ghi ảnh cắt")
    s.add_argument("--min-height", type=int, default=160, help="Chiều cao tối thiểu của người (px)")
    s.add_argument("--weights", help="Weights YOLO phát hiện người (mặc định yolo_model)")
    s.set_defaults(func=cmd_crop_persons)

    s = sub.add_parser("train-uniform", help="Huấn luyện phân loại đồng phục / thường phục")
    s.add_argument("--data", required=True, help="Thư mục <mẫu đồng phục>/*.jpg (ảnh cắt người)")
    s.add_argument("--negatives", required=True, help="Thư mục ảnh cắt người mặc thường phục")
    s.add_argument("--full-body", action="store_true", help="Học trên cả người (mặc định: phần thân trên)")
    s.add_argument("--gate-data", help="Ảnh chụp tại chốt đã gán nhãn: <lớp>/*.jpg, gồm cả khong_dong_phuc")
    s.add_argument("--gate-repeat", type=int, default=5, help="Nhân bản ảnh chốt bao nhiêu lần khi học")
    s.add_argument("--epochs", type=int, default=30)
    s.set_defaults(func=cmd_train_uniform)

    s = sub.add_parser("build-vehicle-crops", help="Cắt ảnh xe từ tập YOLO thành thư mục <nhóm xe>/")
    s.add_argument("src", help="Zip hoặc thư mục tập YOLO (có data.yaml)")
    s.add_argument("out", help="Thư mục ghi ảnh cắt (dùng chung cho nhiều tập)")
    s.add_argument("--map", required=True, help="Lớp -> nhóm, vd. 'nguoi_di_xe_dien=xe_dien,nguoi_di_xe_may=xe_may'")
    s.add_argument("--min-height", type=int, default=80, help="Bỏ khung thấp hơn (px)")
    s.set_defaults(func=cmd_build_vehicle_crops)

    s = sub.add_parser("train-vehicle-family", help="Huấn luyện nhóm xe: xe đạp / xe điện / xe máy xăng")
    s.add_argument("--data", required=True, help="Thư mục xe_dap/, xe_dien/, xe_may/ (ảnh cắt người + xe)")
    s.add_argument("--epochs", type=int, default=20)
    s.add_argument("--gate-data", help="Ảnh xe chụp tại chốt đã gán nhãn: <nhóm>/*.jpg")
    s.add_argument("--gate-repeat", type=int, default=5, help="Nhân bản ảnh chốt bao nhiêu lần khi học")
    s.set_defaults(func=cmd_train_vehicle_family)

    s = sub.add_parser("eval", help="So kết quả replay với ground truth")
    s.add_argument("ground_truth", help="File nhãn JSON")
    s.add_argument("results", help="File JSONL do gateway --output sinh ra")
    s.add_argument("--report", help="Ghi báo cáo JSON")
    s.set_defaults(func=cmd_eval)

    s = sub.add_parser("eval-faces", help="Đánh giá nhận diện mặt trên tập ảnh <dataset>/<người>/*.jpg (vd. LFW)")
    s.add_argument("dataset")
    s.add_argument("--min-images", type=int, default=6, help="Số ảnh tối thiểu để một người vào gallery")
    s.add_argument("--enroll", type=int, default=3, help="Số ảnh đăng ký mỗi người")
    s.add_argument("--max-probes", type=int, default=10, help="Số ảnh kiểm tra tối đa mỗi người")
    s.add_argument("--strangers", type=int, default=1000, help="Số người lạ (không đăng ký) dùng để đo FAR")
    s.add_argument("--threshold", type=float, help="Ngưỡng (mặc định theo policy)")
    s.add_argument("--cpu", action="store_true", help="Chỉ dùng CPU (so sánh thời gian)")
    s.add_argument("--report")
    s.set_defaults(func=cmd_eval_faces)

    args = p.parse_args(argv)
    _setup_logging(args.verbose)
    args.func(args)


if __name__ == "__main__":
    main()
