from __future__ import annotations

import io
import zipfile
import zlib
from pathlib import Path

import pytest

from opencode_manager import auditor_context


def test_reads_utf8_text(tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("Привет, мир", encoding="utf-8")

    item = auditor_context.read_context_file(str(path))

    assert item.content == "Привет, мир"
    assert item.format == "utf-8"
    assert item.binary is False
    assert item.truncated is False


def test_reads_utf16_without_extension_guessing(tmp_path: Path) -> None:
    path = tmp_path / "notes.bin"
    path.write_bytes("Привет".encode("utf-16"))

    item = auditor_context.read_context_file(str(path))

    assert "Привет" in item.content
    assert item.binary is False


def test_reads_cp1251_text(tmp_path: Path) -> None:
    path = tmp_path / "old.txt"
    path.write_bytes("Привет".encode("cp1251"))

    item = auditor_context.read_context_file(str(path))

    assert item.content == "Привет"
    assert item.format == "cp1251"


def test_binary_file_gets_hex_and_strings(tmp_path: Path) -> None:
    path = tmp_path / "blob.dat"
    path.write_bytes(b"\x00\x01\x02hello world\x00\xff")

    item = auditor_context.read_context_file(str(path))

    assert item.binary is True
    assert "HEX:" in item.content
    assert "hello world" in item.content


def test_zip_and_office_members_are_rendered(tmp_path: Path) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", "<w:t>Привет</w:t>")
        archive.writestr("notes.txt", "plain text")
    path = tmp_path / "report.docx"
    path.write_bytes(buffer.getvalue())

    item = auditor_context.read_context_file(str(path))

    assert item.format == "zip"
    assert item.binary is True
    assert "Привет" in item.content
    assert "plain text" in item.content


def test_pdf_text_stream_is_extracted(tmp_path: Path) -> None:
    stream = zlib.compress(b"BT (Hello PDF) Tj ET")
    path = tmp_path / "doc.pdf"
    path.write_bytes(b"%PDF-1.4\n" + b"stream\n" + stream + b"\nendstream\n%%EOF")

    item = auditor_context.read_context_file(str(path))

    assert item.format == "pdf"
    assert "Hello PDF" in item.content


def test_image_metadata_is_returned(tmp_path: Path) -> None:
    header = (
        b"\x89PNG\r\n\x1a\n"
        + b"\x00\x00\x00\rIHDR"
        + (100).to_bytes(4, "big")
        + (50).to_bytes(4, "big")
    )
    path = tmp_path / "picture.png"
    path.write_bytes(header)

    item = auditor_context.read_context_file(str(path))

    assert item.format == "image"
    assert "100x50" in item.content
    assert item.binary is True


@pytest.mark.parametrize(
    "name",
    [".env", ".env.local", "prod.env", "id_rsa", "store.p12"],
)
def test_sensitive_paths_are_never_read(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    path.write_text("secret", encoding="utf-8")

    with pytest.raises(auditor_context.ContextFileError):
        auditor_context.read_context_file(str(path))


def test_private_key_content_is_hidden(tmp_path: Path) -> None:
    path = tmp_path / "server.pem"
    path.write_text(
        "-----BEGIN PRIVATE KEY-----\nABC123\n-----END PRIVATE KEY-----",
        encoding="utf-8",
    )

    item = auditor_context.read_context_file(str(path))

    assert item.format == "private-key"
    assert "ABC123" not in item.content
    assert "скрыто" in item.content


def test_relative_path_is_resolved_against_base(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    path = tmp_path / "docs" / "spec.md"
    path.write_text("# spec", encoding="utf-8")

    item = auditor_context.read_context_file("docs/spec.md", base=tmp_path)

    assert Path(item.path) == path
    assert item.content == "# spec"


def test_large_file_is_truncated(tmp_path: Path) -> None:
    path = tmp_path / "big.txt"
    path.write_text("x" * 5000, encoding="utf-8")

    item = auditor_context.read_context_file(str(path), byte_limit=100)

    assert item.truncated is True
    assert item.content.startswith("x" * 100)


def test_sanitize_context_caps_note_files_and_size() -> None:
    note = "n" * (auditor_context.MAX_CONTEXT_NOTE_CHARS + 10)
    files = [
        {
            "path": f"file-{index}.txt",
            "content": "x" * 1000,
            "size_bytes": 1000,
            "format": "utf-8",
            "binary": False,
        }
        for index in range(auditor_context.MAX_CONTEXT_FILES + 3)
    ]

    cleaned = auditor_context.sanitize_context(note, files)

    assert len(str(cleaned["note"])) == auditor_context.MAX_CONTEXT_NOTE_CHARS
    assert len(cleaned["files"]) == auditor_context.MAX_CONTEXT_FILES
    total = sum(len(str(item["content"]).encode("utf-8")) for item in cleaned["files"])
    assert total <= auditor_context.MAX_CONTEXT_TOTAL_BYTES


def test_sanitize_context_rejects_nul_bytes() -> None:
    with pytest.raises(ValueError):
        auditor_context.sanitize_context(
            "", [{"path": "a.txt", "content": "a\x00b"}]
        )


def test_fit_remaining_bytes_counts_rendered_content(tmp_path: Path) -> None:
    path = tmp_path / "small.txt"
    path.write_text("abc", encoding="utf-8")
    item = auditor_context.read_context_file(str(path))

    assert auditor_context.fit_remaining_bytes([item]) == (
        auditor_context.MAX_CONTEXT_TOTAL_BYTES - 3
    )
