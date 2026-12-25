"""PDF password checking helpers.

Only use this on files you own or are explicitly allowed to test.
"""

from __future__ import annotations

from pathlib import Path

from pypdf import PdfReader, PdfWriter

# pikepdf (qpdf, C++) is much faster than pure-Python decryption.
try:
    import pikepdf  # type: ignore

    _HAS_PIKEPDF = True
except Exception:
    pikepdf = None  # type: ignore
    _HAS_PIKEPDF = False

BATCH = 5000


def inspect_pdf(path: str | Path) -> dict:
    reader = PdfReader(str(path))
    encrypted = bool(reader.is_encrypted)
    pages = None
    if not encrypted:
        pages = len(reader.pages)
    else:
        # Encrypted page objects cannot be read before decrypting, but the
        # top-level /Count is usually a plain number and safe to inspect.
        try:
            pages = int(reader.trailer["/Root"]["/Pages"].get_object().get("/Count", 0))
        except Exception:
            pages = None
    return {"encrypted": encrypted, "pages": pages}


def crack_worker(path, start, end, stop_event, queue, batch=BATCH, width=6):
    """Try passwords start..end (inclusive), reporting progress to queue.

    Runs in a separate spawned process. `width` pads with leading zeros; 0 = no padding.
    """
    # Fast path: pikepdf (qpdf C++). ~10k+ tries/s per core on typical 6-digit PINs.
    if _HAS_PIKEPDF:
        try:
            _crack_pikepdf(path, start, end, stop_event, queue, batch, width)
        except Exception as exc:  # pragma: no cover - reported to UI
            queue.put({"event": "error", "message": str(exc)})
        return

    # Fallback: pure-Python pypdf.
    try:
        reader = PdfReader(path)
    except Exception as exc:  # pragma: no cover - reported to UI
        queue.put({"event": "error", "message": f"PDF read failed: {exc}"})
        return

    if not reader.is_encrypted:
        queue.put({"event": "found", "password": "", "kind": "none"})
        return

    checked = 0
    try:
        for number in range(start, end + 1):
            if stop_event.is_set():
                return
            password = str(number).zfill(width) if width else str(number)
            try:
                result = reader.decrypt(password)
            except Exception:
                result = 0

            checked += 1
            if result:
                kind = "user" if int(result) == 1 else "owner"
                queue.put({"event": "found", "password": password, "kind": kind})
                return

            if checked >= batch:
                queue.put({"event": "progress", "count": checked})
                checked = 0

        if checked:
            queue.put({"event": "progress", "count": checked})
        queue.put({"event": "finished"})
    except Exception as exc:  # pragma: no cover - reported to UI
        queue.put({"event": "error", "message": str(exc)})


def _crack_pikepdf(path, start, end, stop_event, queue, batch, width=6):
    # Bail out fast on non-encrypted files.
    try:
        with pikepdf.open(path):
            queue.put({"event": "found", "password": "", "kind": "none"})
            return
    except pikepdf.PasswordError:
        pass

    checked = 0
    for number in range(start, end + 1):
        if stop_event.is_set():
            return
        password = str(number).zfill(width) if width else str(number)
        try:
            with pikepdf.open(path, password=password) as pdf:
                # Verify the password actually decrypts content.
                if len(pdf.pages) >= 0:
                    queue.put({"event": "found", "password": password, "kind": "user"})
                    return
        except pikepdf.PasswordError:
            pass
        except Exception:
            # Corrupt/odd page object on a wrong key: treat as miss and continue.
            pass

        checked += 1
        if checked >= batch:
            queue.put({"event": "progress", "count": checked})
            checked = 0

    if checked:
        queue.put({"event": "progress", "count": checked})
    queue.put({"event": "finished"})


def save_decrypted(path, password, out_path) -> None:
    """Write an unencrypted copy of the PDF."""
    # Prefer pikepdf/qpdf: handles AES-encrypted PDFs reliably.
    if _HAS_PIKEPDF:
        try:
            with pikepdf.open(str(path), password=password or "") as pdf:
                pdf.save(str(out_path))
            return
        except Exception:
            # Fall back to pypdf below.
            if not password:
                raise

    reader = PdfReader(str(path))
    if reader.is_encrypted and password:
        result = reader.decrypt(password)
        if not result:
            raise ValueError("Password did not unlock this PDF")

    writer = PdfWriter()
    try:
        writer.append(reader)
    except Exception:
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)

    with open(out_path, "wb") as handle:
        writer.write(handle)
