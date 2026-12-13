"""Safe, format-agnostic file reading for the terminal auditor.

The auditor UI lets the user attach files that explain what a command is
supposed to do, and OPM automatically reads files that a command mentions.
Any regular file format is accepted: text is decoded, archives/Office/PDF are
rendered into readable text, and true binaries get a bounded hex/strings view.

This module is deliberately standalone: OPM launches ``auditor_cli.py`` as a
plain script, so it cannot rely on package-relative imports. It only uses the
standard library.
"""

from __future__ import annotations

import codecs
import gzip
import html
import io
import os
import re
import stat
import tarfile
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

MAX_CONTEXT_FILES = 6
MAX_CONTEXT_FILE_BYTES = 48 * 1024
MAX_CONTEXT_TOTAL_BYTES = 96 * 1024
MAX_CONTEXT_NOTE_CHARS = 8_000
MAX_CONTEXT_PATH_CHARS = 4_096
MAX_RENDERED_CHARS = 18_000
MAX_BINARY_PREVIEW_BYTES = 4 * 1024
MAX_MEMBER_BYTES = 16 * 1024
MAX_ARCHIVE_MEMBERS = 40
# Office/PDF/archive containers need their central directory or stream table,
# so read more raw bytes than the rendered-text budget. Rendering stays bounded.
MAX_RAW_FILE_BYTES = 4 * 1024 * 1024

# Files that commonly hold credentials. The auditor must never upload them,
# even when the user selects one by mistake or a command mentions it.
DENIED_EXACT_NAMES = frozenset(
    {
        ".env",
        ".git-credentials",
        ".netrc",
        ".npmrc",
        ".pypirc",
        "credentials",
        "credentials.json",
        "global.env.keys",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "id_rsa",
        "secrets.json",
    }
)
DENIED_SUFFIXES = frozenset(
    {".env", ".jks", ".kdbx", ".keystore", ".p12", ".pfx", ".ppk"}
)
PRIVATE_KEY_SUFFIXES = frozenset({".key", ".pem"})
_TEXT_MEMBER_SUFFIXES = frozenset(
    {
        ".bat",
        ".cfg",
        ".cmd",
        ".csv",
        ".htm",
        ".html",
        ".ini",
        ".js",
        ".json",
        ".log",
        ".md",
        ".ps1",
        ".rels",
        ".sh",
        ".toml",
        ".ts",
        ".txt",
        ".xml",
        ".yaml",
        ".yml",
    }
)
_FILE_ATTRIBUTE_REPARSE_POINT = getattr(
    stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400
)


class ContextFileError(ValueError):
    """A selected file cannot be attached safely."""


@dataclass(frozen=True)
class ContextFile:
    path: str
    content: str
    size_bytes: int
    content_bytes: int
    truncated: bool
    format: str
    binary: bool

    def to_payload(self) -> dict[str, object]:
        return {
            "path": self.path,
            "content": self.content,
            "size_bytes": self.size_bytes,
            "truncated": self.truncated,
            "format": self.format,
            "binary": self.binary,
        }


def is_sensitive_path(path: Path) -> bool:
    """True when a path is a known credential store the auditor must not read."""

    name = path.name.lower()
    if name in DENIED_EXACT_NAMES or name.startswith(".env"):
        return True
    if name.endswith(".env") or path.suffix.lower() in DENIED_SUFFIXES:
        return True
    return False


def _is_reparse_point(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except OSError:
        return False
    attributes = getattr(info, "st_file_attributes", 0)
    return bool(attributes & _FILE_ATTRIBUTE_REPARSE_POINT)


def _looks_binary(raw: bytes) -> bool:
    sample = raw[:4096]
    if not sample:
        return False
    if b"\x00" in sample:
        return True
    control = sum(1 for byte in sample if byte < 9 or 13 < byte < 32)
    return control / len(sample) > 0.3


def _decode_text(raw: bytes) -> tuple[str, str] | None:
    """Return (text, encoding) or None when the bytes are clearly binary."""

    if not raw:
        return ("", "empty")
    if raw.startswith(codecs.BOM_UTF8):
        return (raw[len(codecs.BOM_UTF8):].decode("utf-8", "replace"), "utf-8")
    if raw.startswith(codecs.BOM_UTF32_LE):
        body = raw[len(codecs.BOM_UTF32_LE):]
        return (body.decode("utf-32-le", "replace"), "utf-32-le")
    if raw.startswith(codecs.BOM_UTF32_BE):
        body = raw[len(codecs.BOM_UTF32_BE):]
        return (body.decode("utf-32-be", "replace"), "utf-32-be")
    if raw.startswith(codecs.BOM_UTF16_LE):
        body = raw[len(codecs.BOM_UTF16_LE):]
        return (body.decode("utf-16-le", "replace"), "utf-16-le")
    if raw.startswith(codecs.BOM_UTF16_BE):
        body = raw[len(codecs.BOM_UTF16_BE):]
        return (body.decode("utf-16-be", "replace"), "utf-16-be")

    sample = raw[:4096]
    odd_zero = sum(1 for index in range(1, len(sample), 2) if sample[index] == 0)
    even_zero = sum(1 for index in range(0, len(sample), 2) if sample[index] == 0)
    half = max(1, len(sample) // 2)
    if odd_zero > half * 0.6:
        try:
            return (raw.decode("utf-16-le"), "utf-16-le")
        except UnicodeDecodeError:
            pass
    if even_zero > half * 0.6:
        try:
            return (raw.decode("utf-16-be"), "utf-16-be")
        except UnicodeDecodeError:
            pass

    if _looks_binary(raw):
        return None
    for encoding in ("utf-8", "cp1251"):
        try:
            return (raw.decode(encoding), encoding)
        except UnicodeDecodeError:
            continue
    return (raw.decode("latin-1", "replace"), "latin-1")


def _strip_xml(value: str) -> str:
    text = re.sub(r"(?s)<[^>]+>", " ", value)
    text = html.unescape(text)
    return re.sub(r"[ \t\r\f\v]+", " ", text).strip()


def _render_zip(raw: bytes) -> tuple[str, str, bool] | None:
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except (OSError, zipfile.BadZipFile):
        return None
    with archive:
        infos = archive.infolist()[:MAX_ARCHIVE_MEMBERS]
        lines = [f"ZIP/Office-архив, записей: {len(archive.infolist())}"]
        for info in infos:
            lines.append(f"- {info.filename} ({info.file_size} байт)")
        extracted: list[str] = []
        budget = MAX_RENDERED_CHARS
        for info in infos:
            if budget <= 0:
                break
            if info.is_dir() or info.file_size > MAX_MEMBER_BYTES:
                continue
            if Path(info.filename).suffix.lower() not in _TEXT_MEMBER_SUFFIXES:
                continue
            try:
                with archive.open(info) as handle:
                    data = handle.read(MAX_MEMBER_BYTES)
            except (OSError, RuntimeError, zipfile.BadZipFile):
                continue
            decoded = _decode_text(data)
            if decoded is None:
                continue
            text = decoded[0]
            if info.filename.lower().endswith((".xml", ".rels")):
                text = _strip_xml(text)
            else:
                text = text.strip()
            if not text:
                continue
            chunk = f"\n--- {info.filename} ---\n{text}"
            if len(chunk) > budget:
                chunk = chunk[:budget] + "\n[обрезано]"
            extracted.append(chunk)
            budget -= len(chunk)
    return ("\n".join(lines) + "\n" + "".join(extracted), "zip", True)


def _render_tar(raw: bytes) -> tuple[str, str, bool] | None:
    try:
        archive = tarfile.open(fileobj=io.BytesIO(raw), mode="r:*")
    except (OSError, tarfile.TarError):
        return None
    with archive:
        try:
            members = archive.getmembers()[:MAX_ARCHIVE_MEMBERS]
        except (OSError, tarfile.TarError):
            return None
        lines = [f"Архив tar, записей: {len(archive.getmembers())}"]
        for member in members:
            lines.append(f"- {member.name} ({member.size} байт)")
        extracted: list[str] = []
        budget = MAX_RENDERED_CHARS
        for member in members:
            if budget <= 0 or not member.isfile():
                break
            if member.size > MAX_MEMBER_BYTES:
                continue
            if Path(member.name).suffix.lower() not in _TEXT_MEMBER_SUFFIXES:
                continue
            handle = archive.extractfile(member)
            if handle is None:
                continue
            data = handle.read(MAX_MEMBER_BYTES)
            decoded = _decode_text(data)
            if decoded is None:
                continue
            chunk = f"\n--- {member.name} ---\n{decoded[0].strip()}"
            if len(chunk) > budget:
                chunk = chunk[:budget] + "\n[обрезано]"
            extracted.append(chunk)
            budget -= len(chunk)
    return ("\n".join(lines) + "\n" + "".join(extracted), "tar", True)


def _render_pdf(raw: bytes) -> tuple[str, str, bool]:
    chunks: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        data = match.group(1)
        try:
            data = zlib.decompress(data)
        except zlib.error:
            continue
        for literal in re.findall(rb"\((?:\\.|[^\\)])*\)", data):
            value = re.sub(rb"\\([()\\])", rb"\1", literal[1:-1])
            chunk = value.decode("latin-1", "replace").strip()
            if chunk:
                chunks.append(chunk)
    text = " ".join(chunks)
    if text.strip():
        return (
            "PDF, извлечённый текст (может быть неполным):\n" + text,
            "pdf",
            True,
        )
    return _render_binary(raw, "pdf")


def _image_size(raw: bytes) -> tuple[str, str] | None:
    if raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) >= 24:
        width = int.from_bytes(raw[16:20], "big")
        height = int.from_bytes(raw[20:24], "big")
        return ("PNG", f"{width}x{height}")
    if raw[:6] in {b"GIF87a", b"GIF89a"} and len(raw) >= 10:
        width = int.from_bytes(raw[6:8], "little")
        height = int.from_bytes(raw[8:10], "little")
        return ("GIF", f"{width}x{height}")
    if raw.startswith(b"BM") and len(raw) >= 26:
        width = int.from_bytes(raw[18:22], "little", signed=True)
        height = int.from_bytes(raw[22:26], "little", signed=True)
        return ("BMP", f"{width}x{height}")
    if raw.startswith(b"\xff\xd8"):
        index = 2
        while index + 9 < len(raw):
            if raw[index] != 0xFF:
                index += 1
                continue
            marker = raw[index + 1]
            if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7}:
                height = int.from_bytes(raw[index + 5:index + 7], "big")
                width = int.from_bytes(raw[index + 7:index + 9], "big")
                return ("JPEG", f"{width}x{height}")
            length = int.from_bytes(raw[index + 2:index + 4], "big")
            if length <= 2:
                break
            index += 2 + length
        return ("JPEG", "размеры не определены")
    return None


def _render_image(raw: bytes) -> tuple[str, str, bool] | None:
    detected = _image_size(raw)
    if detected is None:
        return None
    kind, size = detected
    return (
        f"Изображение {kind} {size}. Текстовая модель не анализирует пиксели; "
        "переданы только метаданные.",
        "image",
        True,
    )


def _render_binary(raw: bytes, format_name: str = "binary") -> tuple[str, str, bool]:
    preview = raw[:MAX_BINARY_PREVIEW_BYTES]
    lines = [
        f"Бинарные данные ({format_name}). Первые байты: {preview[:16].hex(' ')}",
        "HEX:",
    ]
    for offset in range(0, len(preview), 16):
        chunk = preview[offset:offset + 16]
        hex_part = " ".join(f"{byte:02x}" for byte in chunk)
        ascii_part = "".join(
            chr(byte) if 32 <= byte < 127 else "." for byte in chunk
        )
        lines.append(f"{offset:08x}  {hex_part:<47}  {ascii_part}")
    strings = re.findall(rb"[\x20-\x7e]{4,}", preview)
    if strings:
        lines.append("Строки:")
        for value in strings[:80]:
            lines.append(value.decode("latin-1", "replace"))
    return ("\n".join(lines), format_name, True)


def _render_any(path: Path, raw: bytes) -> tuple[str, str, bool]:
    suffix = path.suffix.lower()
    if suffix in PRIVATE_KEY_SUFFIXES:
        decoded = _decode_text(raw)
        if decoded is None:
            return (
                "Бинарный файл ключа; содержимое скрыто.",
                "private-key",
                True,
            )
        if "PRIVATE KEY" in decoded[0]:
            return (
                "Файл содержит приватный ключ; содержимое скрыто.",
                "private-key",
                True,
            )
    if raw.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        rendered = _render_zip(raw)
        if rendered is not None:
            return rendered
    if raw.startswith(b"%PDF-"):
        return _render_pdf(raw)
    if raw.startswith(b"\x1f\x8b"):
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as archive:
                decompressed = archive.read(MAX_CONTEXT_FILE_BYTES)
        except OSError:
            pass
        else:
            return _render_any(path.with_suffix(""), decompressed)
    if suffix in {".tar", ".tgz", ".tbz2", ".txz"} or raw.startswith(b"ustar"):
        rendered = _render_tar(raw)
        if rendered is not None:
            return rendered
    image = _render_image(raw) if suffix in {
        ".bmp", ".gif", ".jpeg", ".jpg", ".png", ".webp"
    } else None
    if image is not None:
        return image
    decoded = _decode_text(raw)
    if decoded is not None:
        return (decoded[0], decoded[1], False)
    return _render_binary(raw)


def read_context_file(
    raw_path: str,
    *,
    base: Path | None = None,
    byte_limit: int = MAX_CONTEXT_FILE_BYTES,
) -> ContextFile:
    """Read and render one file of any format without touching credentials."""

    cleaned = raw_path.strip().strip('"').strip("'")
    if not cleaned:
        raise ContextFileError("Путь к файлу пуст.")
    expanded = os.path.expandvars(os.path.expanduser(cleaned))
    path = Path(expanded)
    if not path.is_absolute() and base is not None:
        path = base / path
    if is_sensitive_path(path):
        raise ContextFileError(
            "Этот файл похож на хранилище секретов; прикреплять его запрещено."
        )
    try:
        if path.is_symlink() or _is_reparse_point(path):
            raise ContextFileError(
                "Символические ссылки и reparse-точки не поддерживаются."
            )
        if not path.is_file():
            raise ContextFileError("Это не обычный файл.")
        size = path.stat().st_size
        with path.open("rb") as handle:
            raw = handle.read(MAX_RAW_FILE_BYTES + 1)
    except ContextFileError:
        raise
    except OSError as exc:
        raise ContextFileError(
            f"Не удалось прочитать файл ({type(exc).__name__})."
        ) from None

    truncated = size > byte_limit or len(raw) > byte_limit
    content, format_name, binary = _render_any(path, raw)
    char_limit = min(MAX_RENDERED_CHARS, max(1, byte_limit))
    if len(content) > char_limit:
        content = content[:char_limit] + "\n[содержимое обрезано]"
        truncated = True
    return ContextFile(
        path=str(path),
        content=content,
        size_bytes=size,
        content_bytes=len(content.encode("utf-8")),
        truncated=truncated,
        format=format_name,
        binary=binary,
    )


def fit_remaining_bytes(files: list[ContextFile]) -> int:
    """How many more bytes may be attached without exceeding the total limit."""

    used = sum(item.content_bytes for item in files)
    return max(0, MAX_CONTEXT_TOTAL_BYTES - used)


def sanitize_context(note: object, files: object) -> dict[str, object]:
    """Validate context received over the loopback bridge.

    The UI already applies the same limits, but the bridge must not trust the
    client. Returns memory-only data with recomputed sizes and truncation.
    """

    note_text = note if isinstance(note, str) else ""
    note_text = note_text[:MAX_CONTEXT_NOTE_CHARS]

    if not isinstance(files, list):
        files = []

    cleaned_files: list[dict[str, object]] = []
    total = 0
    for entry in files[:MAX_CONTEXT_FILES]:
        if not isinstance(entry, dict):
            continue
        raw_path = entry.get("path", "")
        content = entry.get("content", "")
        if not isinstance(raw_path, str) or not isinstance(content, str):
            continue
        path_text = raw_path.strip()[:MAX_CONTEXT_PATH_CHARS]
        if not path_text:
            continue
        if "\x00" in content:
            raise ValueError("context file looks binary")
        encoded = content.encode("utf-8", errors="replace")
        original_bytes = len(encoded)
        remaining = MAX_CONTEXT_TOTAL_BYTES - total
        if remaining <= 0:
            break
        truncated = original_bytes > remaining
        if truncated:
            content = encoded[:remaining].decode("utf-8", errors="ignore")
            encoded = content.encode("utf-8")
        total += len(encoded)
        format_name = entry.get("format", "text")
        if not isinstance(format_name, str) or not format_name:
            format_name = "text"
        raw_size = entry.get("size_bytes")
        size_bytes = original_bytes
        if isinstance(raw_size, (int, float)) and 0 <= raw_size <= 10**12:
            size_bytes = int(raw_size)
        cleaned_files.append(
            {
                "path": path_text,
                "content": content,
                "size_bytes": size_bytes,
                "truncated": truncated,
                "format": format_name[:40],
                "binary": bool(entry.get("binary")),
            }
        )
    return {"note": note_text, "files": cleaned_files}
