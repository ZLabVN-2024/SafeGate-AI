"""Run the project's lane gateway on a test video without PostgreSQL/backend.

A fake BackendClient serves the face gallery, person names and policy parsed from data/checkin_db.sql,
so the real run_gateway() code path runs unchanged (no events are sent: no_send=True).

usage: python run_lane_test.py <project_dir> <video> <out_dir> [policy_override_json]
"""

import base64
import functools
import json
import logging
import os
import sys
from pathlib import Path

project, video, out_dir = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
override = json.loads(sys.argv[4]) if len(sys.argv) > 4 else {}
out_dir.mkdir(parents=True, exist_ok=True)
os.chdir(project)  # settings use relative models/ and data/
os.environ.setdefault("CHECKIN_PREVIEW_INTERVAL_S", "0")
sys.path.insert(0, str(project / "src"))

from checkin.gateway import main as gw  # noqa: E402
from checkin.gateway.pipeline import EvidenceEncoder  # noqa: E402
from checkin.rules import DEFAULT_POLICY  # noqa: E402

CAMERA = "lane-test"


def read_copy(sql: str, table: str) -> list[list[str]]:
    start = sql.index(f"COPY public.{table} ")
    body = sql[sql.index("\n", start) + 1 : sql.index("\n\\.", start)]
    return [line.split("\t") for line in body.splitlines() if line]


sql = (project / "data" / "checkin_db.sql").read_text(encoding="utf-8")
persons = {int(r[0]): {"type": r[1], "code": r[2], "name": r[3]} for r in read_copy(sql, "persons")}
items = []
for r in read_copy(sql, "face_embeddings"):
    if r[6] != "t":
        continue
    raw = bytes.fromhex(r[2].replace("\\\\x", "").replace("\\x", ""))
    pid = int(r[1])
    items.append(
        {
            "person_id": pid,
            "person_type": persons.get(pid, {}).get("type", "student"),
            "model_version": r[3],
            "embedding": base64.b64encode(raw).decode(),
        }
    )
policy = {**DEFAULT_POLICY, "gallery_version": 1}


class FakeBackend:
    def heartbeat(self, *a, **k):
        return {
            "force_sync": False,
            "gallery_version": 1,
            "policy": policy,
            "cameras": {CAMERA: {"source_uri": str(video), "config": {"mode": "lane", **json.loads(os.environ.get("LANE_CFG", "{}"))}}},
        }

    def gallery(self):
        return {"gallery_version": 1, "items": items}

    def person_names(self):
        return {pid: p["name"] for pid, p in persons.items()}


gw.BackendClient = lambda *a, **k: FakeBackend()
gw.EvidenceEncoder = functools.partial(EvidenceEncoder, local_dir=out_dir / "evidence")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[logging.FileHandler(out_dir / "gateway.log", "w", "utf-8"), logging.StreamHandler()],
)
logging.getLogger("ultralytics").setLevel(logging.WARNING)
print(f"gallery: {len(items)} embeddings, persons: {len(persons)}, policy override: {override}", flush=True)
stats = gw.run_gateway(
    CAMERA,
    source=str(video),
    realtime=False,
    output_jsonl=str(out_dir / "events.jsonl"),
    no_send=True,
    record=None if os.environ.get("NO_RECORD") else str(out_dir / "annotated.mp4"),
    mode="lane",
    policy_override=override,
)
(out_dir / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
print("STATS", json.dumps(stats, ensure_ascii=False, default=str))
