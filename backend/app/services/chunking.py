import re
from dataclasses import dataclass

from app.config import settings


_SENTENCE_BOUNDARY = re.compile(r"(?<=[。！？!?；;])\s*|\n+")
_QUESTION_MARKER = re.compile(
    r"(?m)^\s*(?:问(?:题)?|Q(?:uestion)?)\s*[:：]\s*"
)
_HEADING = re.compile(
    r"^(?:#{1,6}\s+|第[一二三四五六七八九十百0-9]+[章节部分]\s*|"
    r"[0-9]+(?:\.[0-9]+){0,3}[、.]\s+)\S+"
)


@dataclass(frozen=True)
class _Unit:
    kind: str
    text: str


def _split_oversized(block: str, size: int) -> list[str]:
    if len(block) <= size:
        return [block]

    sentences = [
        part.strip()
        for part in _SENTENCE_BOUNDARY.split(block)
        if part.strip()
    ]
    pieces: list[str] = []
    current = ""
    for sentence in sentences:
        if len(sentence) > size:
            if current:
                pieces.append(current)
                current = ""
            pieces.extend(
                sentence[start : start + size]
                for start in range(0, len(sentence), size)
            )
            continue

        candidate = f"{current}{sentence}"
        if current and len(candidate) > size:
            pieces.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        pieces.append(current)
    return pieces


def _paragraphs(text: str) -> list[str]:
    return [
        paragraph.strip()
        for paragraph in re.split(r"\n\s*\n+", text)
        if paragraph.strip()
    ]


def _split_question_markers(block: str) -> list[str]:
    starts = [match.start() for match in _QUESTION_MARKER.finditer(block)]
    if len(starts) <= 1:
        return [block.strip()]
    return [
        block[
            start : starts[index + 1] if index + 1 < len(starts) else len(block)
        ].strip()
        for index, start in enumerate(starts)
    ]


def _looks_like_question(text: str) -> bool:
    first_line = text.splitlines()[0].strip() if text.strip() else ""
    return bool(_QUESTION_MARKER.match(text)) or (
        first_line.endswith(("?", "？")) and len(first_line) <= 300
    )


def _qa_units(text: str) -> list[_Unit]:
    paragraphs: list[str] = []
    for paragraph in _paragraphs(text):
        paragraphs.extend(_split_question_markers(paragraph))

    units: list[_Unit] = []
    index = 0
    while index < len(paragraphs):
        question = paragraphs[index]
        if _looks_like_question(question) and index + 1 < len(paragraphs):
            answer = paragraphs[index + 1]
            if not _looks_like_question(answer):
                units.append(_Unit("qa", f"{question}\n\n{answer}"))
                index += 2
                continue
        units.append(_Unit("text", question))
        index += 1
    return units


def _article_units(text: str) -> list[_Unit]:
    paragraphs = _paragraphs(text)
    units: list[_Unit] = []
    index = 0
    while index < len(paragraphs):
        paragraph = paragraphs[index]
        if _looks_like_question(paragraph) and index + 1 < len(paragraphs):
            next_paragraph = paragraphs[index + 1]
            if (
                not _looks_like_question(next_paragraph)
                and not _HEADING.match(next_paragraph)
            ):
                units.append(
                    _Unit("qa", f"{paragraph}\n\n{next_paragraph}")
                )
                index += 2
                continue
        if _HEADING.match(paragraph) and index + 1 < len(paragraphs):
            next_paragraph = paragraphs[index + 1]
            if not _HEADING.match(next_paragraph):
                units.append(
                    _Unit("section", f"{paragraph}\n\n{next_paragraph}")
                )
                index += 2
                continue
        if _HEADING.match(paragraph) and (
            index + 1 >= len(paragraphs)
            or _HEADING.match(paragraphs[index + 1])
        ):
            index += 1
            continue
        units.append(
            _Unit("heading" if _HEADING.match(paragraph) else "text", paragraph)
        )
        index += 1
    return units


def _split_qa_unit(unit: _Unit, size: int) -> list[str]:
    answer_match = re.search(
        r"(?m)^\s*(?:答(?:案)?|A(?:nswer)?)\s*[:：]\s*",
        unit.text,
    )
    if answer_match:
        prefix = unit.text[: answer_match.end()].strip()
        body = unit.text[answer_match.end() :].strip()
    else:
        parts = unit.text.split("\n\n", 1)
        if len(parts) != 2:
            return _split_oversized(unit.text, size)
        prefix, body = parts[0].strip(), parts[1].strip()

    if len(prefix) >= size:
        return _split_oversized(unit.text, size)
    available = max(1, size - len(prefix) - 2)
    return [
        f"{prefix}\n\n{piece}"
        for piece in _split_oversized(body, available)
    ]


def _split_section_unit(unit: _Unit, size: int) -> list[str]:
    parts = unit.text.split("\n\n", 1)
    if len(parts) != 2:
        return _split_oversized(unit.text, size)
    heading, body = parts[0].strip(), parts[1].strip()
    if len(heading) >= size:
        return _split_oversized(unit.text, size)
    available = max(1, size - len(heading) - 2)
    return [
        f"{heading}\n\n{piece}"
        for piece in _split_oversized(body, available)
    ]


def _pack_units(
    units: list[_Unit],
    size: int,
) -> list[str]:
    chunks: list[str] = []
    current = ""
    for unit in units:
        if unit.kind == "qa":
            pieces = _split_qa_unit(unit, size)
        elif unit.kind == "section":
            pieces = _split_section_unit(unit, size)
        else:
            pieces = _split_oversized(unit.text, size)

        for piece in pieces:
            candidate = f"{current}\n\n{piece}".strip()
            if current and len(candidate) > size:
                chunks.append(current)
                current = piece
            else:
                current = candidate

    if current:
        chunks.append(current)
    return chunks


def _has_body(chunk: str) -> bool:
    return any(
        line.strip() and not _HEADING.match(line.strip())
        for line in chunk.splitlines()
    )


def build_chunk_sample(text: str, limit: int) -> str:
    normalized = re.sub(r"\r\n?", "\n", text).strip()
    if len(normalized) <= limit:
        return normalized

    headings = [
        line.strip()
        for line in normalized.splitlines()
        if _HEADING.match(line.strip())
    ]
    heading_text = "\n".join(headings[:80])
    heading_block = f"\n\n文档标题线索：\n{heading_text}" if heading_text else ""
    prefix_size = max(500, limit - len(heading_block))
    return f"{normalized[:prefix_size]}{heading_block}"[:limit]


def split_text(text: str, strategy: str = "plain") -> list[str]:
    normalized = re.sub(r"\r\n?", "\n", text).strip()
    if not normalized:
        return []

    size = settings.CHUNK_SIZE
    if strategy == "qa":
        units = _qa_units(normalized)
    elif strategy == "heading_article":
        units = _article_units(normalized)
    else:
        units = _article_units(normalized)

    return [
        chunk
        for chunk in _pack_units(units, size)
        if chunk.strip() and _has_body(chunk)
    ]
