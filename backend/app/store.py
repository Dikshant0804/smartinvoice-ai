"""Persistence layer.

MongoDB is used when MONGO_URI is set (e.g. a free MongoDB Atlas cluster). Without it the app
falls back to a local JSON file so the process always runs - useful for laptops and live demos.
Both stores expose the same small interface.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from . import config

log = logging.getLogger("store")


class BaseStore:
    kind = "base"

    # runs
    def insert_run(self, run: dict) -> None: ...
    def save_run(self, run: dict) -> None: ...
    def get_run(self, run_id: str) -> dict | None: ...
    def list_runs(self, limit: int = 500) -> list[dict]: ...
    def find_runs(self, **eq: Any) -> list[dict]: ...
    # purchase orders
    def get_po(self, po_number: str) -> dict | None: ...
    def list_pos(self) -> list[dict]: ...
    def save_po(self, po: dict) -> None: ...
    def replace_pos(self, pos: list[dict]) -> None: ...
    def clear_runs(self) -> None: ...
    # original invoice files (the local store keeps them on disk only)
    def put_file(self, run_id: str, data: bytes) -> None: ...
    def get_file(self, run_id: str) -> bytes | None: ...


class MongoStore(BaseStore):
    kind = "mongodb"

    def __init__(self, uri: str, db_name: str, client=None):
        if client is None:
            from pymongo import MongoClient

            client = MongoClient(uri, serverSelectionTimeoutMS=5000)
            client.admin.command("ping")
        self.db = client[db_name]
        self.runs = self.db["runs"]
        self.pos = self.db["purchase_orders"]
        self.runs.create_index([("vendor_id", 1), ("invoice_number_norm", 1)])
        self.runs.create_index("file_hash")
        self.runs.create_index("created_at")

    @staticmethod
    def _clean(doc):
        if doc is not None:
            doc.pop("_id", None)
        return doc

    def insert_run(self, run):
        self.runs.insert_one({"_id": run["id"], **run})

    def save_run(self, run):
        self.runs.replace_one({"_id": run["id"]}, {"_id": run["id"], **run}, upsert=True)

    def get_run(self, run_id):
        return self._clean(self.runs.find_one({"_id": run_id}))

    def list_runs(self, limit=500):
        cur = self.runs.find({}, {"raw_text": 0}).sort("created_at", -1).limit(limit)
        return [self._clean(d) for d in cur]

    def find_runs(self, **eq):
        return [self._clean(d) for d in self.runs.find(eq, {"raw_text": 0})]

    def get_po(self, po_number):
        return self._clean(self.pos.find_one({"_id": po_number}))

    def list_pos(self):
        return [self._clean(d) for d in self.pos.find({}).sort("po_number", 1)]

    def save_po(self, po):
        self.pos.replace_one({"_id": po["po_number"]}, {"_id": po["po_number"], **po}, upsert=True)

    def replace_pos(self, pos):
        self.pos.delete_many({})
        for po in pos:
            self.save_po(po)

    def clear_runs(self):
        self.runs.delete_many({})
        self.db["files"].delete_many({})

    def put_file(self, run_id, data):
        # Cloud containers have ephemeral disks, so keep the original invoice in the DB as well.
        if len(data) < 15 * 1024 * 1024:
            self.db["files"].replace_one({"_id": run_id}, {"_id": run_id, "data": data}, upsert=True)

    def get_file(self, run_id):
        doc = self.db["files"].find_one({"_id": run_id})
        return bytes(doc["data"]) if doc else None


class JsonStore(BaseStore):
    kind = "local-json"

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.RLock()
        self.data = {"runs": {}, "pos": {}}
        if path.exists():
            try:
                self.data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:  # corrupted file -> start clean rather than crash the demo
                log.exception("store file unreadable, starting fresh")

    def _flush(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, default=str), encoding="utf-8")
        os.replace(tmp, self.path)

    def insert_run(self, run):
        self.save_run(run)

    def save_run(self, run):
        with self.lock:
            self.data["runs"][run["id"]] = copy.deepcopy(run)
            self._flush()

    def get_run(self, run_id):
        with self.lock:
            r = self.data["runs"].get(run_id)
            return copy.deepcopy(r) if r else None

    def list_runs(self, limit=500):
        with self.lock:
            runs = sorted(self.data["runs"].values(), key=lambda r: r.get("created_at", ""), reverse=True)
            out = []
            for r in runs[:limit]:
                r = copy.deepcopy(r)
                r.pop("raw_text", None)
                out.append(r)
            return out

    def find_runs(self, **eq):
        with self.lock:
            return [copy.deepcopy(r) for r in self.data["runs"].values()
                    if all(r.get(k) == v for k, v in eq.items())]

    def get_po(self, po_number):
        with self.lock:
            p = self.data["pos"].get(po_number)
            return copy.deepcopy(p) if p else None

    def list_pos(self):
        with self.lock:
            return [copy.deepcopy(p) for _, p in sorted(self.data["pos"].items())]

    def save_po(self, po):
        with self.lock:
            self.data["pos"][po["po_number"]] = copy.deepcopy(po)
            self._flush()

    def replace_pos(self, pos):
        with self.lock:
            self.data["pos"] = {p["po_number"]: copy.deepcopy(p) for p in pos}
            self._flush()

    def clear_runs(self):
        with self.lock:
            self.data["runs"] = {}
            self._flush()

    def put_file(self, run_id, data):
        pass  # already written to the uploads folder by the pipeline

    def get_file(self, run_id):
        return None


def make_store() -> BaseStore:
    if config.MONGO_URI:
        try:
            s = MongoStore(config.MONGO_URI, config.MONGO_DB)
            log.info("Using MongoDB store")
            return s
        except Exception as e:  # never let a DB outage stop the process from running
            log.warning("MongoDB unavailable (%s) - falling back to local JSON store", e)
    return JsonStore(config.DATA_DIR / "store.json")
