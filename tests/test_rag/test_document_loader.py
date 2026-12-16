"""Unit tests for .ipynb and .epub document loaders in app/rag/document_loader.py."""
import json
import sys
from types import SimpleNamespace
import zipfile
from pathlib import Path

import pytest

from app.rag.document_loader import SUPPORTED_LOCAL_FORMATS, load_document
from app.utils.exceptions import DocumentProcessingError


@pytest.fixture(autouse=True)
def _stub_privacy_guard(monkeypatch):
    """Avoid requiring pydantic_settings in isolated unit-test environments."""
    if "app.rag.privacy_guard" not in sys.modules:
        try:
            import app.rag.privacy_guard  # noqa: F401
        except Exception:
            monkeypatch.setitem(
                sys.modules,
                "app.rag.privacy_guard",
                SimpleNamespace(is_air_gapped=lambda: False),
            )


def test_supported_local_formats_include_ipynb_and_epub():
    assert ".ipynb" in SUPPORTED_LOCAL_FORMATS
    assert ".epub" in SUPPORTED_LOCAL_FORMATS


def test_load_ipynb_extracts_markdown_and_code_excluding_base64_images(tmp_path: Path):
    nb_path = tmp_path / "sample.ipynb"
    nb_data = {
        "cells": [
            {"cell_type": "markdown", "source": ["# Experiment\n", "Testing RAG ingestion."]},
            {
                "cell_type": "code",
                "source": ["import math\n", "print(math.sqrt(16))"],
                "outputs": [
                    {"output_type": "stream", "text": ["4.0\n"]},
                    {
                        "output_type": "display_data",
                        "data": {
                            "image/png": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk",
                            "text/plain": ["<Figure size 640x480 with 1 Axes>"],
                        },
                    },
                ],
            },
        ],
        "metadata": {},
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    nb_path.write_text(json.dumps(nb_data), encoding="utf-8")

    docs = load_document(nb_path, privacy_mode=True)
    assert len(docs) == 1
    content = docs[0].page_content
    assert "# Experiment" in content
    assert "import math" in content
    assert "4.0" in content
    assert "iVBORw0KGgo" not in content
    assert docs[0].metadata["format"] == ".ipynb"


def test_load_ipynb_invalid_json_raises(tmp_path: Path):
    bad_nb = tmp_path / "broken.ipynb"
    bad_nb.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(DocumentProcessingError):
        load_document(bad_nb, privacy_mode=True)


def test_load_epub_extracts_chapters_in_spine_order(tmp_path: Path):
    epub_path = tmp_path / "book.epub"
    container_xml = (
        '<?xml version="1.0"?>'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>'
        "</container>"
    )
    opf_xml = (
        '<?xml version="1.0"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
        "<manifest>"
        '<item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="ch2" href="ch2.xhtml" media-type="application/xhtml+xml"/>'
        "</manifest>"
        '<spine><itemref idref="ch1"/><itemref idref="ch2"/></spine>'
        "</package>"
    )
    ch1_html = "<html><body><h1>Chapter One</h1><p>First chapter content.</p><script>bad()</script></body></html>"
    ch2_html = "<html><body><h1>Chapter Two</h1><p>Second chapter content.</p></body></html>"

    with zipfile.ZipFile(epub_path, "w") as zf:
        zf.writestr("META-INF/container.xml", container_xml)
        zf.writestr("OEBPS/content.opf", opf_xml)
        zf.writestr("OEBPS/ch1.xhtml", ch1_html)
        zf.writestr("OEBPS/ch2.xhtml", ch2_html)

    docs = load_document(epub_path, privacy_mode=True)
    assert len(docs) == 2
    assert "Chapter One" in docs[0].page_content
    assert "bad()" not in docs[0].page_content
    assert "Chapter Two" in docs[1].page_content
    assert docs[0].metadata["format"] == ".epub"


def test_load_epub_invalid_archive_raises(tmp_path: Path):
    bad_epub = tmp_path / "corrupt.epub"
    bad_epub.write_bytes(b"not a zip file")
    with pytest.raises(DocumentProcessingError):
        load_document(bad_epub, privacy_mode=True)
