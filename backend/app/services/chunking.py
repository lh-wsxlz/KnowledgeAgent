import re

from app.config import settings


_SENTENCE_BOUNDARY = re.compile(r"(?<=[。！？!?；;])\s*|\n+")


def _split_oversized(block: str, size: int) -> list[str]:
    if len(block) <= size:
        return [block]

    units = [
        part.strip()
        for part in _SENTENCE_BOUNDARY.split(block)
        if part.strip()
    ]
    result: list[str] = []
    for unit in units:
        # 单个句子仍然过长时，才退回字符切分。
        result.extend(
            unit[start : start + size]
            for start in range(0, len(unit), size)
        )
    return result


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
    chunks: list[str] = []
    current = ""

    for paragraph in paragraphs:
        for unit in _split_oversized(paragraph, size):
            candidate = f"{current}\n\n{unit}".strip()
            if current and len(candidate) > size:
                chunks.append(current)
                current = unit
            else:
                current = candidate

    if current:
        chunks.append(current)

    return [chunk for chunk in chunks if chunk.strip()]
