"""End-to-end smoke test against a running app.py server."""

import json
import time
import urllib.error
import urllib.request
from pathlib import Path

from pypdf import PdfReader, PdfWriter

BASE = "http://127.0.0.1:5000"


def call(path, data=None, headers=None):
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers = {**(headers or {}), "Content-Type": "application/json"}
    request = urllib.request.Request(BASE + path, data=body, headers=headers or {})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.status, response.read()


def upload(path, name=None):
    boundary = "----pdfunlocktest"
    filename = name or path.name
    raw = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: application/pdf\r\n\r\n"
    ).encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    request = urllib.request.Request(
        BASE + "/api/upload",
        data=raw,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        print("Upload error:", error.read().decode())
        raise


def wait_for(job_id, timeout=90):
    deadline = time.time() + timeout
    while time.time() < deadline:
        _, payload = call(f"/api/status/{job_id}")
        state = json.loads(payload)
        if state["status"] in ("found", "not_found", "error", "cancelled", "not_protected"):
            return state
        time.sleep(0.3)
    raise AssertionError("Job timed out")


def main():
    status, html = call("/")
    assert status == 200 and b"PDF Password Unlock" in html
    print("UI: ok")

    info = upload(Path("test_locked.pdf"))
    assert info["encrypted"] is True, info
    print("Upload:", info)

    _, result = call(
        "/api/start",
        {
            "file_id": info["file_id"],
            "name": info["name"],
            "start": 10000,
            "end": 110000,
            "workers": 4,
        },
    )
    job = json.loads(result)
    print("Job:", job)

    state = wait_for(job["job_id"])
    print("Final:", state)
    assert state["status"] == "found", state
    assert state["password"] == "010101", state

    with urllib.request.urlopen(BASE + f"/api/download/{job['job_id']}", timeout=30) as response:
        unlocked = response.read()
    Path("test_unlocked.pdf").write_bytes(unlocked)
    reader = PdfReader("test_unlocked.pdf")
    assert not reader.is_encrypted and len(reader.pages) == 1
    print("Download + verify: ok")

    # Wrong range -> clean "not found" result.
    info = upload(Path("test_locked.pdf"))
    _, result = call(
        "/api/start",
        {"file_id": info["file_id"], "start": 0, "end": 5, "workers": 2},
    )
    missing = wait_for(json.loads(result)["job_id"])
    assert missing["status"] == "not_found", missing
    print("Wrong range: ok")

    # Unencrypted PDF -> reported immediately, no cracking needed.
    plain = PdfWriter()
    plain.add_blank_page(width=200, height=200)
    plain.write("test_plain.pdf")
    info = upload(Path("test_plain.pdf"))
    assert info["encrypted"] is False, info
    _, result = call(
        "/api/start", {"file_id": info["file_id"], "start": 0, "end": 100, "workers": 2}
    )
    open_job = wait_for(json.loads(result)["job_id"])
    assert open_job["status"] == "not_protected", open_job
    print("Unencrypted PDF: ok")

    # Cancel works.
    info = upload(Path("test_locked.pdf"))
    _, result = call(
        "/api/start", {"file_id": info["file_id"], "start": 0, "end": 999999, "workers": 2}
    )
    job_id = json.loads(result)["job_id"]
    call(f"/api/cancel/{job_id}", {})
    cancelled = wait_for(job_id)
    assert cancelled["status"] == "cancelled", cancelled
    print("Cancel: ok")


if __name__ == "__main__":
    main()
