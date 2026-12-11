from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from app.knowledge.extractors import _extract_epub


def test_epub_extractor_rejects_entity_expansion(tmp_path):
    path = tmp_path / "unsafe.epub"
    malicious = """<?xml version="1.0"?>
<!DOCTYPE x [<!ENTITY secret "expanded">]>
<html xmlns="http://www.w3.org/1999/xhtml"><body>&secret;</body></html>
"""
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("OEBPS/chapter.xhtml", malicious)

    with pytest.raises(ValueError, match="unsafe XML"):
        _extract_epub(path)


def test_epub_extractor_accepts_normal_xhtml(tmp_path):
    path = tmp_path / "normal.epub"
    content = """<?xml version="1.0"?>
<html xmlns="http://www.w3.org/1999/xhtml"><body><p>Safe content</p></body></html>
"""
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("OEBPS/chapter.xhtml", content)

    segments = _extract_epub(path)
    assert len(segments) == 1
    assert segments[0].content == "Safe content"
