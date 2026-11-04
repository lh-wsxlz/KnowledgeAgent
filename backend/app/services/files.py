from pathlib import Path

from starlette.concurrency import run_in_threadpool


SUPPORTED_SUFFIXES = {".pdf", ".docx", ".txt"}


def _read_pdf(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n\n".join(page.extract_text() or "" for page in reader.pages)


def _read_docx(path: Path) -> str:
    from docx import Document

    document = Document(str(path))
    return "\n".join(paragraph.text for paragraph in document.paragraphs)


def _read_txt(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("TXT 文件不是 UTF-8 或 GB18030 编码")


def extract_text_sync(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        text = _read_pdf(path)
    elif suffix == ".docx":
        text = _read_docx(path)
    elif suffix == ".txt":
        text = _read_txt(path)
    else:
        raise ValueError("仅支持 PDF、DOCX 和 TXT 文件")
    return text.strip()


async def extract_text(path: Path) -> str:
    return await run_in_threadpool(extract_text_sync, path)
