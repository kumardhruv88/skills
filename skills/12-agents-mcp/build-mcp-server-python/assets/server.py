"""Minimal, safe MCP server over stdio, built with the official Python SDK (PyPI package `mcp`, 2.x).

Two read-only tools with typed, bounded parameters and structured output. No shell, no network, no
file access. Run it the way an MCP client does:

    python server.py                 # stdio: the client launches this process
    python ../scripts/mcp_smoke.py -- python server.py

Logs go to stderr only: on stdio, anything else written to stdout corrupts the JSON-RPC stream.
"""

from __future__ import annotations

import logging
import re
import sys
from collections import Counter
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("text-utils")

mcp = MCPServer(
    "text-utils",
    version="0.1.0",
    instructions="Offline text statistics and unit conversion. Tools are read-only and side-effect free.",
)

WORD_RE = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)?")  # letters with an optional apostrophe part
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)


class WordCount(BaseModel):
    word: str
    count: int


class TextStats(BaseModel):
    characters: int = Field(description="Characters in the input")
    words: int = Field(description="Word tokens (letters only, case-folded)")
    unique_words: int
    top_words: list[WordCount] = Field(description="Most frequent words, highest first")


@mcp.tool(annotations=READ_ONLY)
def word_stats(
    text: Annotated[str, Field(description="Plain text to analyse (max 100,000 characters)",
                               min_length=1, max_length=100_000)],
    top_n: Annotated[int, Field(description="How many of the most frequent words to return", ge=1, le=50)] = 10,
) -> TextStats:
    """Count characters, words and the most frequent words in a piece of text.

    Use when the user asks for word counts, vocabulary size or the most common words of a text they
    supplied. Not for files or URLs: pass the text itself.
    """
    words = [w.casefold() for w in WORD_RE.findall(text)]
    counts = Counter(words)
    log.info("word_stats: %d chars, %d words", len(text), len(words))  # sizes only, never the text
    return TextStats(
        characters=len(text),
        words=len(words),
        unique_words=len(counts),
        top_words=[WordCount(word=w, count=c) for w, c in counts.most_common(top_n)],
    )


Unit = Literal["m", "km", "mi", "ft", "kg", "lb", "g"]
FACTORS: dict[str, tuple[str, float]] = {  # unit -> (dimension, value in SI base unit)
    "m": ("length", 1.0), "km": ("length", 1000.0), "mi": ("length", 1609.344), "ft": ("length", 0.3048),
    "kg": ("mass", 1.0), "g": ("mass", 0.001), "lb": ("mass", 0.45359237),
}


class Conversion(BaseModel):
    value: float
    from_unit: str
    to_unit: str
    result: float


@mcp.tool(annotations=READ_ONLY)
def convert_units(
    value: Annotated[float, Field(description="The number to convert", ge=-1e12, le=1e12)],
    from_unit: Annotated[Unit, Field(description="Unit of `value`")],
    to_unit: Annotated[Unit, Field(description="Unit to convert to; must measure the same dimension")],
) -> Conversion:
    """Convert a length (m, km, mi, ft) or mass (kg, g, lb) between units.

    Use for exact unit arithmetic instead of estimating. Converting between a length and a mass fails
    with an explanation.
    """
    dim_from, f_from = FACTORS[from_unit]
    dim_to, f_to = FACTORS[to_unit]
    if dim_from != dim_to:
        # ToolError text reaches the model as an isError result, so make it actionable.
        raise ToolError(f"Cannot convert {dim_from} ({from_unit}) to {dim_to} ({to_unit}); "
                        f"pick a to_unit that measures {dim_from}.")
    return Conversion(value=value, from_unit=from_unit, to_unit=to_unit, result=round(value * f_from / f_to, 9))


if __name__ == "__main__":
    mcp.run(transport="stdio")
