# SafeGate AI — Source-Verified Architecture

This document describes the runtime architecture implemented in this repository. It was derived from the application source, deployment files, model artifacts, and frontend API calls—not from the README alone.

## System architecture

```mermaid
flowchart LR
    User["School staff<br/>Web browser"]
    Source["Webcam / RTSP / uploaded video"]
    Speaker["Gate speaker"]

    subgraph Browser["Frontend — served by the API container"]
        Vue["Vue 3 SPA<br/>static/index.html + static/app.js"]
        Charts["Chart.js dashboards"]
    end

    subgraph Edge["Edge station / gateway — GPU-capable"]
        Video["VideoSource<br/>capture + frame sampling"]
        Lane["LanePipeline / Pipeline<br/>tracking, aggregation, deduplication"]
        Gallery["In-memory face gallery<br/>cosine top-k matching"]
        Evidence["EvidenceEncoder<br/>JPEG / optional MP4"]
        Sender["EventSender + PreviewSender<br/>bounded in-memory queues + retry"]
        Sync["GallerySync<br/>2-second heartbeat"]

        subgraph AI["AI models and local inference"]
            Object["Ultralytics YOLO + ByteTrack<br/>person / bicycle / motorcycle"]
            FaceDet["SCRFD det_10g.onnx<br/>face detection + landmarks"]
            FaceRec["ArcFace w600k_r50.onnx<br/>512-D face embeddings"]
            Helmet["helmet.pt<br/>helmet detection"]
            Uniform["uniform_cls.pt<br/>uniform classification"]
            VehicleFamily["vehicle_family_cls.pt<br/>bicycle / electric / motorcycle"]
            VehicleType["vehicle_cls.pt<br/>Cub 50 cc / standard motorcycle"]
            Quality["Face quality<br/>pose / sharpness / brightness"]
        end
    end

    subgraph Server["Backend — FastAPI"]
        App["Application + static file host"]
        Auth["Auth router<br/>JWT cookie / bearer + RBAC"]
        Manage["Management router<br/>people, classes, faces, vehicles,<br/>cameras, policy, gallery"]
        Events["Events router<br/>events, evidence, corrections,<br/>attendance, stats, SSE"]
        GatewayAPI["Gateway router<br/>X-Gateway-Key authentication"]
        EventSvc["Event service<br/>idempotent ingest"]
        Rules["Policy + rules engine<br/>uniform / vehicle / helmet"]
        Stats["Statistics service"]
        FaceEnroll["Enrollment service<br/>backend CPU face inference"]
        Live["In-process Broker + PreviewStore<br/>SSE events and latest JPEG"]
    end

    subgraph Persistence["Persistence"]
        PG[("PostgreSQL 16<br/>SQLAlchemy + Alembic")]
        Files[("Shared data volume<br/>evidence / enrollment / vehicles / videos")]
        Models[("Read-only models volume")]
    end

    subgraph Background["Background worker"]
        Worker["Database job poller"]
        TTS["pyttsx3 TTS"]
        Cleanup["Evidence retention cleanup"]
    end

    subgraph Offline["Offline model lifecycle and verification"]
        Datasets["Labeled images / videos<br/>public data + gate captures"]
        Training["CLI + tools/finetune<br/>crop, augment, train"]
        Evaluation["Replay + face evaluation<br/>accuracy, FAR/FRR, latency"]
    end

    User --> Vue
    Vue --> Charts
    Vue -- "GET / and /static/*" --> App
    Vue -- "REST /api/*<br/>JWT cookie" --> App
    App --> Auth
    App --> Manage
    App --> Events
    Live -- "SSE /api/stream<br/>MJPEG /api/cameras/{id}/mjpeg" --> Vue

    Source --> Video
    Video --> Lane
    Object --> Lane
    FaceDet --> Lane
    Quality --> Lane
    FaceRec --> Lane
    Helmet --> Lane
    Uniform --> Lane
    VehicleFamily --> Lane
    VehicleType --> Lane
    Models --> Object
    Models --> FaceDet
    Models --> FaceRec
    Models --> Helmet
    Models --> Uniform
    Models --> VehicleFamily
    Models --> VehicleType
    Gallery --> Lane
    Lane --> Evidence
    Evidence --> Sender
    Lane --> Speaker

    Sender -- "POST /api/gateway/events<br/>multipart metadata + evidence" --> GatewayAPI
    Sender -- "POST /api/gateway/preview/{camera_id}" --> GatewayAPI
    Sync -- "POST /api/gateway/heartbeat" --> GatewayAPI
    GatewayAPI -- "policy + camera/source config<br/>gallery version / force-sync" --> Sync
    Sync -- "GET /api/gateway/gallery<br/>GET /api/gateway/persons" --> GatewayAPI
    Sync --> Gallery

    GatewayAPI --> EventSvc
    GatewayAPI --> Live
    EventSvc --> Rules
    EventSvc --> PG
    EventSvc --> Files
    Rules --> PG
    Auth --> PG
    Manage --> PG
    Manage --> Files
    Manage --> FaceEnroll
    FaceEnroll --> Models
    Events --> PG
    Events --> Files
    Events --> Stats
    Stats --> PG
    EventSvc --> Live

    Worker -- "poll/claim jobs" --> PG
    Worker --> TTS
    Worker --> Cleanup
    Cleanup --> Files
    TTS --> Speaker

    Datasets --> Training
    Training --> Models
    Models --> Evaluation
    Datasets --> Evaluation
```

## Runtime components

| Area | Implemented component | Responsibility | Source evidence |
|---|---|---|---|
| Frontend | Static Vue 3 single-page application with Chart.js | Authentication, live monitoring, events, attendance, statistics, FaceID enrollment, people/classes/cameras/policy/user administration | `src/checkin/backend/static/index.html`, `src/checkin/backend/static/app.js` |
| API application | FastAPI application | Registers all routers, serves the SPA and static assets, exposes health check | `src/checkin/backend/app.py` |
| Authentication | JWT + PBKDF2 password hashing + roles | Browser cookie/bearer authentication; `admin`, `gate_staff`, and `viewer` authorization; shared gateway key | `src/checkin/backend/auth.py`, `src/checkin/backend/routers/auth.py` |
| Management | FastAPI management router and gallery service | CRUD for classes, persons, faces, vehicles, cameras, policies and gallery synchronization; uploads video and enrollment assets | `src/checkin/backend/routers/manage.py`, `src/checkin/backend/services/gallery.py` |
| Events | Event, attendance, statistics and correction APIs | Search and correct events, serve evidence, maintain attendance, aggregate dashboards, stream updates | `src/checkin/backend/routers/events.py`, `src/checkin/backend/services/events.py`, `src/checkin/backend/services/stats.py` |
| Gateway API | Gateway-key-protected FastAPI router | Accept events, evidence and previews; process heartbeat; export face gallery and names | `src/checkin/backend/routers/gateway.py` |
| Edge station | Gateway runner and lane/general pipelines | Opens source, runs models, tracks subjects, aggregates observations, matches faces, deduplicates visits and emits decisions | `src/checkin/gateway/main.py`, `src/checkin/gateway/lane.py`, `src/checkin/gateway/pipeline.py` |
| Edge transport | Backend client, event sender and preview sender | Sends heartbeats, previews and multipart events; retries event delivery in memory | `src/checkin/gateway/client.py` |
| Rules | Deterministic policy engine | Converts raw AI observations and registered vehicle data into uniform, vehicle and helmet results | `src/checkin/rules.py`, `src/checkin/backend/services/policy.py` |
| Persistence | SQLAlchemy ORM, PostgreSQL and Alembic | Stores identities, embeddings, configuration, events, violations, attendance, corrections, audit logs and jobs | `src/checkin/backend/db.py`, `src/checkin/backend/models.py`, `src/checkin/backend/migrations/` |
| Files | Shared `data` volume | Stores event evidence, enrollment images, vehicle images and uploaded videos | `src/checkin/config.py`, `docker-compose.yml` |
| Background work | Database-polled worker | Claims TTS/cleanup jobs, retries failures, removes expired evidence while retaining event records | `src/checkin/backend/worker.py` |
| CLI | `checkin` command dispatcher | Database setup, users/demo data, enrollment, API/worker/gateway processes, model download, training and evaluation | `src/checkin/cli.py` |
| Evaluation | Replay and open-set face evaluators | Measures entry recall, duplicates, identity FAR/FRR, vehicle/helmet accuracy and latency; evaluates rank-1/rank-5 face recognition | `src/checkin/eval/evaluate.py`, `src/checkin/eval/faces.py` |
| Fine-tuning tools | Gate-video dataset and training scripts | Extracts crops, builds helmet/vehicle/uniform data, augments difficult cases, fine-tunes models and scores lane replays | `tools/finetune/` |
| Deployment | Docker Compose | Runs `postgres`, `api`, `worker`, and GPU `station` services with shared model/data mounts | `docker-compose.yml`, `Dockerfile`, `Dockerfile.gateway` |

The frontend is not a separately deployed service. FastAPI serves the Vue/Chart.js assets directly, and the browser calls the same origin under `/api`.

## AI model inventory

| Model/service | Runtime | Input → output | Artifact/configuration |
|---|---|---|---|
| Object detection and tracking | Ultralytics YOLO with persistent ByteTrack | Frames → tracked `person`, `bicycle`, `motorcycle` boxes | Lane default `models/yolo11m.pt`; general-mode default `models/yolo11n.pt`; `gateway/detectors.py` |
| Face detection | SCRFD through ONNX Runtime | Frame → face boxes and five landmarks | `models/buffalo_l/det_10g.onnx`; `vision/face.py` |
| Face recognition | ArcFace through ONNX Runtime | Aligned 112×112 face → normalized 512-D embedding | `models/buffalo_l/w600k_r50.onnx`; `vision/face.py` |
| Face quality | OpenCV/NumPy heuristics | Face and landmarks → quality score and rejection reasons | `vision/quality.py` |
| Helmet detection | Ultralytics YOLO | Full frame/head crop → helmet on/off/unknown | `models/helmet.pt`; `gateway/detectors.py` |
| Uniform classification | Ultralytics YOLO classifier | Upper-body crops → pass/fail/unknown | `models/uniform_cls.pt`; `vision/uniform.py` |
| Vehicle family | Ultralytics YOLO classifier | Combined rider/vehicle crops → bicycle/electric/motorcycle probabilities | `models/vehicle_family_cls.pt`; `vision/vehicle_family.py` |
| Motorcycle subtype | Ultralytics YOLO classifier | Motorcycle crop → Cub 50 cc or standard motorcycle | `models/vehicle_cls.pt`; `vision/vehicle_type.py` |
| Face matching | NumPy cosine similarity | Aggregated embedding + in-memory gallery → top-k candidate or unknown | `gateway/gallery.py` |
| Speech | `pyttsx3` | Policy-selected text → local speech | `tts.py`, `backend/worker.py`, `gateway/lane.py` |

The station prefers CUDA when available. The backend image explicitly uses CPU ONNX Runtime for face enrollment/recomputation, while the gateway image installs CUDA PyTorch and ONNX Runtime GPU.

## Offline model lifecycle

The deployed services do not train models. Training and evaluation are separate operator-driven paths:

1. The `checkin` CLI can download pretrained face/YOLO assets, prepare person and vehicle crops, train helmet/uniform/vehicle classifiers, replay gateway output, and evaluate face recognition.
2. `tools/finetune/` contains the project-specific loop for labeled gate videos: crop extraction, helmet/vehicle/uniform dataset construction, difficult-blue-shirt augmentation, GPU fine-tuning, replay and scoring.
3. Training writes the runtime artifacts and adjacent JSON metadata into `models/`; prior versions are retained under `models/backup/`.
4. `checkin eval` compares gateway JSONL output with time-segment ground truth and reports event recall, duplicates, direction errors, identity errors, vehicle/helmet accuracy and latency percentiles.
5. `checkin eval-faces` builds an open-set gallery from an image dataset and reports rank-1/rank-5 accuracy, known-person false rejection, stranger false acceptance, threshold sweeps and timing.

This lifecycle is deliberately outside Docker Compose's production services; only the produced model files are mounted into the station and backend images.

## Data flows

### 1. Live recognition and event ingestion

1. `VideoSource` opens the configured webcam, RTSP stream, or uploaded video and samples frames at the gateway rate.
2. The object detector tracks people and vehicles. The lane pipeline associates riders and vehicles, collects high-quality faces, runs the optional helmet/uniform/vehicle classifiers, and aggregates results across frames.
3. ArcFace embeddings are matched locally against an atomically replaced in-memory gallery. Matching requires both a configured similarity threshold and a margin over the second candidate.
4. The pipeline deduplicates known people by person ID and unknown people by embedding similarity within the configured time window.
5. `EvidenceEncoder` encodes a face crop, annotated frame and optional clip on background threads. `EventSender` posts metadata and files to `POST /api/gateway/events`.
6. The backend writes evidence under `data/evidence/<school-date>/`, inserts the event idempotently by `event_id`, applies rules, recomputes first attendance, and optionally creates a TTS job.
7. The backend publishes the new event through its in-process broker. The browser receives it over `/api/stream` and reloads relevant dashboard data/evidence.

### 2. Live preview and station control

1. `PreviewSender` posts the latest annotated JPEG and lane state to `/api/gateway/preview/{camera_id}`.
2. `PreviewStore` retains only the newest JPEG per camera in API-process memory.
3. The browser consumes an MJPEG stream at `/api/cameras/{camera_id}/mjpeg` and receives lane-state/gateway events over SSE.
4. When an operator changes a camera source in the UI, the backend stores the source URI/configuration. The station receives it in its next heartbeat response and restarts capture without restarting the container.

### 3. Face enrollment and gallery synchronization

1. The browser uploads enrollment images through the management APIs.
2. The backend runs the same SCRFD/ArcFace stack, checks image quality, stores normalized embeddings in PostgreSQL and source images under `data/enrollment`.
3. Enrollment changes bump the gallery version.
4. Every two seconds, the station heartbeat reports its current version. A mismatch or explicit sync request makes it download `/api/gateway/gallery`.
5. The station filters embeddings by exact face `model_version`, constructs a normalized NumPy matrix, and atomically replaces the active gallery snapshot.

### 4. Rules, attendance and background jobs

1. Raw model outputs are preserved in `gate_events.observations`.
2. The rules engine combines those observations with policy and registered vehicle records to replace the event's uniform, vehicle and helmet `violations`.
3. The earliest valid identified student event becomes `daily_attendance.first_in_event_id` for that school day.
4. Non-lane TTS and cleanup work is inserted into `jobs`; the worker claims jobs using `FOR UPDATE SKIP LOCKED` on PostgreSQL.
5. Cleanup deletes expired evidence directories and marks old event evidence as purged without deleting the event record.

## API surface by consumer

### Browser-facing APIs

- Authentication and users: `/api/auth/*`, `/api/users*`
- Master data and enrollment: `/api/classes*`, `/api/persons*`, `/api/faces*`, `/api/vehicles*`
- Events and evidence: `/api/events*`, `/api/violations/*`, `/api/attendance`
- Reporting: `/api/stats`, `/api/stats/dashboard`
- Monitoring and sources: `/api/cameras*`, `/api/videos*`
- Configuration and synchronization: `/api/policy`, `/api/gallery/*`
- Real time: `/api/stream` (SSE), `/api/cameras/{camera_id}/mjpeg`

These APIs use the JWT stored in the `checkin_token` HTTP-only cookie or an Authorization bearer token. Individual routes apply role checks.

### Station-facing APIs

- `POST /api/gateway/events`
- `POST /api/gateway/heartbeat`
- `POST /api/gateway/preview/{camera_id}`
- `GET /api/gateway/gallery`
- `GET /api/gateway/persons`

All station routes require the shared `X-Gateway-Key` header.

## Database map

| Domain | Tables | Key relationships/use |
|---|---|---|
| Identity | `classes`, `persons`, `face_embeddings`, `student_vehicles` | Person optionally belongs to a class; embeddings and vehicles belong to a person |
| Capture | `cameras`, `gateways` | Camera configuration/source; station heartbeat and gallery version state |
| Events | `gate_events`, `violations`, `daily_attendance` | Event belongs to a camera and optionally a person; violations belong to an event; attendance points to the first valid event |
| Governance | `manual_corrections`, `audit_logs`, `users` | Corrections and administrative actions retain actor/history |
| Runtime configuration | `policy_config` | Policy values and rule/gallery version counters |
| Background work | `jobs` | Durable pending/running/done/failed TTS and cleanup jobs |

## Verified architectural constraints

- **Single-process live state:** SSE subscriptions and preview frames are stored in process memory. The code explicitly describes this as a POC for one API process; multiple API workers would need shared pub/sub and preview storage.
- **Edge delivery is not durable:** event and preview queues live in gateway memory. Events retry with exponential backoff but are dropped after the attempt limit or if the bounded queue is full.
- **Database jobs are durable:** backend TTS and cleanup jobs are stored in PostgreSQL and retried by the worker.
- **Shared filesystem is part of the contract:** API and worker share `./data`; the station also mounts it. Evidence database rows store relative paths into that volume.
- **Gallery compatibility is strict:** the station discards embeddings whose stored `model_version` differs from the running face model version.
- **Event ingest is idempotent:** the database insert uses `ON CONFLICT DO NOTHING` on `event_id`; evidence file paths are also deterministic for the event.
- **Two speech paths exist:** lane mode announces locally at the station; the backend deliberately avoids enqueuing duplicate TTS for lane cameras.

## Source verification index

- Application composition and static frontend: `src/checkin/backend/app.py`, `src/checkin/backend/static/app.js`
- API route definitions: `src/checkin/backend/routers/auth.py`, `events.py`, `gateway.py`, `manage.py`
- Ingest, policy, gallery, statistics and live-state services: `src/checkin/backend/services/`
- ORM schema and database creation: `src/checkin/backend/models.py`, `db.py`, `migrations/`
- Edge orchestration and transport: `src/checkin/gateway/main.py`, `client.py`, `source.py`
- Recognition pipelines: `src/checkin/gateway/lane.py`, `pipeline.py`, `tracks.py`, `gallery.py`
- Model implementations: `src/checkin/vision/`, `src/checkin/gateway/detectors.py`
- Model training and runtime command wiring: `src/checkin/cli.py`, `tools/finetune/`
- Replay and face evaluation: `src/checkin/eval/evaluate.py`, `src/checkin/eval/faces.py`
- Policy evaluation: `src/checkin/rules.py`
- Background processing: `src/checkin/backend/worker.py`, `src/checkin/tts.py`
- Runtime topology: `docker-compose.yml`, `Dockerfile`, `Dockerfile.gateway`
- Dependency declarations and CLI entry point: `pyproject.toml`, `src/checkin/cli.py`

