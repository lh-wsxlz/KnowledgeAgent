import re

from app.config import settings


def _windows(text: str, size: int, overlap: int) -> list[str]:
    step = max(1, size - overlap)
    return [text[start : start + size] for start in range(0, len(text), step)]


def split_text(text: str) -> list[str]:
    normalized = re.sub(r"\r\n?", "\n", text).strip()
    if not normalized:
        return []

    paragraphs = [
        paragraph.strip()
        for paragraph in re.split(r"\n\s*\n+", normalized)
        if paragraph.strip()
    ]
    size = settings.CHUNK_SIZE
    overlap = min(settings.CHUNK_OVERLAP, size // 3)
    chunks: list[str] = []
    current = ""

    for paragraph in paragraphs:
        candidate = f"{current}\n\n{paragraph}".strip()
        if current and len(candidate) > size:
            chunks.append(current)
            current = f"{current[-overlap:]}\n\n{paragraph}".strip()
        else:
            current = candidate

        if len(current) > size:
            windows = _windows(current, size, overlap)
            chunks.extend(windows[:-1])
            current = windows[-1]

    if current:
        chunks.append(current)

    return [chunk for chunk in chunks if chunk.strip()]
