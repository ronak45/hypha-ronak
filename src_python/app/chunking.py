from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import List, Optional, Tuple


HEADING_RE = re.compile(r"^(#+)\s+(.+?)\s*$")
TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
TABLE_DIVIDER_RE = re.compile(r"^\s*\|?\s*:?[-]+:?\s*(\|\s*:?[-]+:?\s*)+\|?\s*$")

# Conservative defaults to avoid exceeding OpenAI embedding model limits
DEFAULT_TARGET_TOKENS = 400
DEFAULT_OVERLAP_TOKENS = 60


@dataclass
class Chunk:
    content: str
    section_path: Optional[str]
    is_table: bool
    section_seq: Optional[int]
    tokens: Optional[int]
    item: Optional[str]


def approximate_token_count(text: str) -> int:
    # Rough heuristic: 1 token ~ 4 characters in English; cap at >=1
    return max(1, int(len(text) / 4))


def parse_item_from_heading(heading_text: str) -> Optional[str]:
    m = re.match(r"(?i)\bitem\s+\d+[a-z]?\b", heading_text or "")
    return m.group(0).upper() if m else None


def split_markdown_into_sections(md_text: str) -> List[Tuple[str, List[str]]]:
    # Returns list of (heading_path, lines) where heading_path may be empty for preface
    lines = md_text.splitlines()
    sections: List[Tuple[str, List[str]]] = []
    stack: List[Tuple[int, str]] = []  # (level, heading)
    buffer: List[str] = []

    def current_path() -> str:
        return " > ".join([h for _, h in stack])

    for line in lines:
        m = HEADING_RE.match(line)
        if m:
            # flush previous buffer
            if buffer:
                sections.append((current_path(), buffer[:]))
                buffer.clear()
            level = len(m.group(1))
            heading = m.group(2).strip()
            # maintain stack to this level
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, heading))
        else:
            buffer.append(line)

    if buffer:
        sections.append((current_path(), buffer[:]))

    # Ensure at least one section
    if not sections:
        sections = [("", lines)]

    return sections


def extract_blocks_with_table_awareness(lines: List[str]) -> List[Tuple[str, bool]]:
    # Groups lines into blocks, marking table blocks as is_table=True.
    blocks: List[Tuple[str, bool]] = []
    i = 0
    n = len(lines)
    while i < n:
        # Skip leading empty lines
        while i < n and lines[i].strip() == "":
            i += 1
        if i >= n:
            break
        # Detect table block
        if TABLE_ROW_RE.match(lines[i]) or (i + 1 < n and TABLE_DIVIDER_RE.match(lines[i + 1])):
            start = i
            i += 1
            while i < n and (TABLE_ROW_RE.match(lines[i]) or lines[i].strip() == ""):
                i += 1
            block = "\n".join(lines[start:i]).strip()
            if block:
                blocks.append((block, True))
            continue
        # Otherwise, accumulate paragraph until blank line
        start = i
        i += 1
        while i < n and lines[i].strip() != "":
            i += 1
        block = "\n".join(lines[start:i]).strip()
        if block:
            blocks.append((block, False))
    return blocks


def chunk_text_by_tokens(text: str, target_tokens: int = DEFAULT_TARGET_TOKENS, overlap_tokens: int = DEFAULT_OVERLAP_TOKENS) -> List[str]:
    words = text.split()
    # Approximate: assume 1.3 words per token
    approx_tokens_per_word = 1.3
    window_words = max(50, int(target_tokens * approx_tokens_per_word))
    overlap_words = int(overlap_tokens * approx_tokens_per_word)
    step = max(1, window_words - overlap_words)
    chunks: List[str] = []
    for start in range(0, len(words), step):
        end = min(len(words), start + window_words)
        piece = " ".join(words[start:end]).strip()
        if piece:
            chunks.append(piece)
        if end >= len(words):
            break
    return chunks


def chunk_table_block_by_tokens(block: str, target_tokens: int = DEFAULT_TARGET_TOKENS) -> List[str]:
    """Split a markdown table block into smaller chunks by line while respecting a token budget.

    Tables can be very large; we accumulate rows until we approach the token target,
    then start a new chunk. No overlap for tables.
    """
    lines = [ln for ln in block.splitlines()]
    chunks: List[str] = []
    current: List[str] = []
    current_tokens = 0
    for ln in lines:
        ln_tokens = approximate_token_count(ln + "\n")
        if current and (current_tokens + ln_tokens) > target_tokens:
            chunks.append("\n".join(current).strip())
            current = []
            current_tokens = 0
        current.append(ln)
        current_tokens += ln_tokens
    if current:
        chunks.append("\n".join(current).strip())
    # Filter empty
    return [c for c in chunks if c]


def hierarchical_chunk(md_text: str) -> List[Chunk]:
    sections = split_markdown_into_sections(md_text)
    result: List[Chunk] = []
    for (heading_path, lines) in sections:
        blocks = extract_blocks_with_table_awareness(lines)
        section_seq = 0
        item = parse_item_from_heading(heading_path)
        for block, is_table in blocks:
            if is_table:
                for table_piece in chunk_table_block_by_tokens(block):
                    result.append(
                        Chunk(
                            content=table_piece,
                            section_path=heading_path or None,
                            is_table=True,
                            section_seq=section_seq,
                            tokens=approximate_token_count(table_piece),
                            item=item,
                        )
                    )
                    section_seq += 1
            else:
                for sub in chunk_text_by_tokens(block):
                    result.append(
                        Chunk(
                            content=sub,
                            section_path=heading_path or None,
                            is_table=False,
                            section_seq=section_seq,
                            tokens=approximate_token_count(sub),
                            item=item,
                        )
                    )
                    section_seq += 1
    # Assign global indices at the caller side
    return result


