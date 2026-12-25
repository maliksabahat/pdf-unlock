"""Local web UI for recovering a forgotten 6-digit PDF password.

Usage: python app.py  ->  http://127.0.0.1:5000
Only use on PDFs you own or have permission to test.
"""

from __future__ import annotations

import math
import multiprocessing as mp
import os
import queue
import threading
import time
import uuid
import webbrowser
from pathlib import Path

from flask import (
    Flask,
    abort,
    jsonify,
    render_template,
    request,
    send_file,
)
from werkzeug.utils import secure_filename

from cracker import BATCH as BATCH_DEFAULT, crack_worker, inspect_pdf, save_decrypted

BASE = Path(__file__).resolve().parent
UPLOADS = BASE / "uploads"
OUTPUTS = BASE / "outputs"
UPLOADS.mkdir(exist_ok=True)
OUTPUTS.mkdir(exist_ok=True)

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_WORKERS = 16
TTL_SECONDS = 2 * 60 * 60

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES

ctx = mp.get_context("spawn")
jobs: dict[str, dict] = {}
jobs_lock = threading.Lock()


def _job(identifier):
    with jobs_lock:
        return jobs.get(identifier)


def _parse_range_value(value, name):
    # Accept int or digit-string; allow very large values (big ints).
    if isinstance(value, int):
        if value < 0:
            raise ValueError(f"{name} invalid hai.")
        return value
    if isinstance(value, str):
        s = value.strip()
        if not s or not s.isdigit():
            raise ValueError(f"{name} sirf digits hona chahiye.")
        if len(s) > 1000:
            raise ValueError(f"{name} bohot bara hai (max 1000 digits).")
        return int(s)
    raise ValueError(f"{name} sirf digits hona chahiye.")


def _monitor(identifier):
    job = _job(identifier)
    if job is None:
        return
    procs = job["procs"]
    q = job["queue"]
    stopped = False

    def handle(msg):
        nonlocal stopped
        event = msg.get("event")
        if event == "progress":
            if job["status"] == "running":
                now = time.monotonic()
                delta = now - job["last_ts"]
                if delta >= 0.25:
                    speed = (job["checked"] - job["last_checked"]) / delta
                    job["speed"] = (
                        speed if job["speed"] == 0 else job["speed"] * 0.6 + speed * 0.4
                    )
                    job["last_checked"] = job["checked"]
                    job["last_ts"] = now
                job["checked"] = min(job["total"], job["checked"] + msg["count"])
        elif event == "found":
            if job["status"] == "running":
                job["password"] = msg["password"]
                job["kind"] = msg["kind"]
                job["status"] = "found" if msg["password"] else "not_protected"
            stopped = True
        elif event == "error":
            if job["status"] == "running":
                job["error"] = msg["message"]
                job["status"] = "error"
            stopped = True

    while not stopped and any(p.is_alive() for p in procs):
        try:
            handle(q.get(timeout=0.2))
        except queue.Empty:
            pass

    if stopped:
        job["stop"].set()
        for p in procs:
            if p.is_alive():
                p.terminate()

    for p in procs:
        p.join(timeout=2)

    while not stopped:
        try:
            handle(q.get_nowait())
        except queue.Empty:
            break

    q.close()

    if job["status"] == "running":
        job["status"] = "not_found"

    if job["status"] == "found":
        try:
            out = OUTPUTS / f"{identifier}.pdf"
            save_decrypted(job["file_path"], job["password"], out)
            job["output"] = str(out)
        except Exception as exc:
            job["error"] = f"Could not save unlocked PDF: {exc}"
            job["status"] = "error"

    job["finished_at"] = time.time()


def _cleanup_old():
    now = time.time()
    with jobs_lock:
        stale = [k for k, v in jobs.items() if now - v["started_at"] > TTL_SECONDS]
        for key in stale:
            jobs.pop(key, None)
    for folder in (UPLOADS, OUTPUTS):
        for path in folder.iterdir():
            try:
                if now - path.stat().st_mtime > TTL_SECONDS:
                    path.unlink()
            except OSError:
                pass


def _cleanup_loop():
    while True:
        time.sleep(300)
        try:
            _cleanup_old()
        except Exception:
            pass


threading.Thread(target=_cleanup_loop, daemon=True).start()


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/upload")
def upload():
    file = request.files.get("file")
    if file is None or not file.filename:
        return jsonify(error="Pehle ek PDF select karein."), 400
    if not file.filename.lower().endswith(".pdf"):
        return jsonify(error="Sirf .pdf file allowed hai."), 400

    head = file.stream.read(5)
    file.stream.seek(0)
    if not head.startswith(b"%PDF-"):
        return jsonify(error="Ye valid PDF nahi lagta."), 400

    file_id = uuid.uuid4().hex
    path = UPLOADS / f"{file_id}.pdf"
    file.save(path)

    try:
        info = inspect_pdf(path)
    except Exception as exc:
        path.unlink(missing_ok=True)
        return jsonify(error=f"PDF parhne mein masla: {exc}"), 400

    return jsonify(
        {
            "file_id": file_id,
            "name": secure_filename(file.filename),
            "size": path.stat().st_size,
            "encrypted": info["encrypted"],
            "pages": info["pages"],
        }
    )


@app.post("/api/start")
def start_job():
    data = request.get_json(silent=True) or {}
    try:
        start = _parse_range_value(data.get("start", "0"), "Start")
        end = _parse_range_value(data.get("end", "999999"), "End")
    except ValueError as exc:
        return jsonify(error=str(exc)), 400

    if start > end:
        return jsonify(error="Start end se bara nahi ho sakta."), 400

    cpu = os.cpu_count() or 4
    # More than a few workers often hurts for PDF crypto (per-process overhead).
    default_workers = min(cpu, 4)
    try:
        workers = int(data.get("workers", default_workers))
    except (TypeError, ValueError):
        workers = default_workers
    workers = max(1, min(workers, MAX_WORKERS))

    file_id = str(data.get("file_id", ""))
    if not file_id or any(c not in "0123456789abcdef" for c in file_id):
        return jsonify(error="Invalid file id."), 400
    path = UPLOADS / f"{file_id}.pdf"
    if not path.is_file():
        return jsonify(error="Uploaded file expire ho gaya. Dobara upload karein."), 400

    total = end - start + 1
    # Cap to something sane for enumeration; exact single-value is fine.
    max_total = 10_000_000_000  # 10B max (still huge, but prevents accidental nonsense)
    if total > max_total:
        return jsonify(error="Range bohot bari hai. Chhoti range dein (max 10,000,000,000 passwords)."), 400

    # Determine formatting width: preserve leading zeros when both bounds same length.
    start_s = str(data.get("start", "0")).strip()
    end_s = str(data.get("end", "0")).strip()
    width = len(start_s) if len(start_s) == len(end_s) else 0

    workers = min(workers, max(1, total))
    chunk = (total + workers - 1) // workers
    job_id = uuid.uuid4().hex[:12]

    stop = ctx.Event()
    q = ctx.Queue()
    procs = []
    for index in range(workers):
        s = start + index * chunk
        e = min(s + chunk - 1, end)
        if s > e:
            break
        p = ctx.Process(
            target=crack_worker,
            args=(str(path), s, e, stop, q, BATCH_DEFAULT, width),
            daemon=True,
        )
        p.start()
        procs.append(p)

    job = {
        "id": job_id,
        "status": "running",
        "file_id": file_id,
        "file_path": str(path),
        "name": data.get("name", "document.pdf"),
        "start": start,
        "end": end,
        "width": width,
        "total": total,
        "checked": 0,
        "speed": 0.0,
        "password": None,
        "kind": None,
        "error": None,
        "output": None,
        "stop": stop,
        "queue": q,
        "procs": procs,
        "started_at": time.time(),
        "finished_at": None,
        "last_ts": time.monotonic(),
        "last_checked": 0,
    }
    with jobs_lock:
        jobs[job_id] = job

    threading.Thread(target=_monitor, args=(job_id,), daemon=True).start()
    # Send total as string-safe value for JS.
    total_out = total if total <= 9_007_199_254_740_991 else str(total)
    return jsonify(job_id=job_id, total=total_out, workers=len(procs))


@app.get("/api/status/<identifier>")
def status(identifier):
    job = _job(identifier)
    if job is None:
        abort(404)
    speed = job["speed"]
    remaining = max(0, job["total"] - job["checked"])
    eta = remaining / speed if speed > 0 else None
    return jsonify(
        {
            "status": job["status"],
            "checked": job["checked"],
            "total": job["total"],
            "speed": round(speed, 1),
            "eta": round(eta, 1) if eta is not None else None,
            "password": job["password"],
            "kind": job["kind"],
            "error": job["error"],
            "ready": bool(job["output"] and os.path.isfile(job["output"])),
        }
    )


@app.post("/api/cancel/<identifier>")
def cancel(identifier):
    job = _job(identifier)
    if job is None:
        abort(404)
    if job["status"] == "running":
        job["status"] = "cancelled"
        job["stop"].set()
        for p in job["procs"]:
            if p.is_alive():
                p.terminate()
    return jsonify(ok=True)


@app.get("/api/download/<identifier>")
def download(identifier):
    job = _job(identifier)
    if job is None or job["status"] not in ("found", "not_protected") or not job["output"]:
        abort(404)
    name = secure_filename(job["name"] or "document.pdf")
    return send_file(job["output"], as_attachment=True, download_name=f"unlocked_{name}")


@app.errorhandler(413)
def too_large(_error):
    return jsonify(error="File 50 MB se bada hai."), 413


if __name__ == "__main__":
    mp.freeze_support()
    if os.environ.get("NO_BROWSER") != "1":
        webbrowser.open("http://127.0.0.1:5000/")
    app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False, threaded=True)
