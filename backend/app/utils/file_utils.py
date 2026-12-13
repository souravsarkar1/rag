import hashlib
from pathlib import Path
from uuid import uuid4

from app.core.config import get_settings

settings = get_settings()


def validate_pdf_signature(file_path: Path) -> bool:
    try:
        with open(file_path, "rb") as f:
            header = f.read(5)
            return header == b"%PDF-"
    except Exception:
        return False


def generate_unique_filename(original_filename: str) -> str:
    ext = Path(original_filename).suffix.lower()
    if ext != ".pdf":
        ext = ".pdf"
    return f"{uuid4()}{ext}"


def get_upload_path(filename: str) -> Path:
    upload_dir = Path(settings.upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)
    return upload_dir / filename


def save_upload_file(file_content: bytes, filename: str) -> Path:
    file_path = get_upload_path(filename)
    with open(file_path, "wb") as f:
        f.write(file_content)
    return file_path


def delete_file(file_path: str | Path) -> bool:
    try:
        path = Path(file_path)
        if path.exists():
            path.unlink()
            return True
        return False
    except Exception:
        return False


def compute_content_hash(file_path: Path) -> str:
    sha256 = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256.update(chunk)
    return sha256.hexdigest()


def get_file_size(file_path: Path) -> int:
    return file_path.stat().st_size


def is_safe_path(base_path: Path, target_path: Path) -> bool:
    try:
        base_path.resolve()
        target_path.resolve()
        return target_path.is_relative_to(base_path)
    except Exception:
        return False


def cleanup_failed_upload(file_path: str | Path) -> None:
    delete_file(file_path)
