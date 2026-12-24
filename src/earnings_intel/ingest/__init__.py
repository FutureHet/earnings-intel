"""Filing HTML extraction, chunking, embedding, and idempotent ingestion pipeline."""

from earnings_intel.ingest.chunking import ChunkRecord, chunk_section_blocks, estimate_tokens
from earnings_intel.ingest.embed import Embedder, HashStubEmbedder, build_embedder
from earnings_intel.ingest.sections import ExtractedSection, extract_sections

__all__ = [
    "ChunkRecord",
    "Embedder",
    "ExtractedSection",
    "HashStubEmbedder",
    "build_embedder",
    "chunk_section_blocks",
    "estimate_tokens",
    "extract_sections",
]
