"""Knowledge base chunking, PDF/URL extraction, embeddings, and cosine similarity search."""

import hashlib
import html as html_lib
import io
import math
import re
from uuid import uuid4

import httpx
import numpy as np
from pypdf import PdfReader
from kora_providers.interfaces import EmbeddingClientProtocol
from kora_shared.models import KnowledgeChunk, KnowledgeDocument
from kora_storage.protocols import KnowledgeBaseRepository

CHUNK_SIZE = 800
CHUNK_OVERLAP = 150
MAX_CHUNKS_PER_DOCUMENT = 500


def chunk_text(text: str) -> list[str]:
    normalized = text.replace("\r\n", "\n").strip()
    if not normalized:
        return []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", normalized) if p.strip()]
    chunks: list[str] = []
    current = ""
    for para in paragraphs:
        candidate = f"{current}\n\n{para}" if current else para
        if len(candidate) <= CHUNK_SIZE:
            current = candidate
            continue
        if current:
            chunks.append(current)
            current = para if len(para) <= CHUNK_SIZE else ""
        if len(para) > CHUNK_SIZE:
            start = 0
            while start < len(para):
                end = min(start + CHUNK_SIZE, len(para))
                chunks.append(para[start:end])
                if end >= len(para):
                    break
                start = end - CHUNK_OVERLAP
            current = ""
    if current:
        chunks.append(current)
    return chunks[:MAX_CHUNKS_PER_DOCUMENT]


def extract_text_from_pdf(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    parts = [page.extract_text() or "" for page in reader.pages]
    return "\n\n".join(parts).strip()


async def extract_text_from_url(url: str) -> str:
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
        resp = await client.get(url, headers={"User-Agent": "koraKnowledgeBaseBot/1.0"})
        resp.raise_for_status()
        raw_html = resp.text
    stripped = re.sub(r"<script[\s\S]*?</script>", " ", raw_html, flags=re.I)
    stripped = re.sub(r"<style[\s\S]*?</style>", " ", stripped, flags=re.I)
    stripped = re.sub(r"<!--[\s\S]*?-->", " ", stripped)
    stripped = re.sub(r"<br\s*/?>", "\n", stripped, flags=re.I)
    stripped = re.sub(r"</(?:p|div|li|h[1-6]|tr)>", "\n", stripped, flags=re.I)
    stripped = re.sub(r"<[^>]+>", " ", stripped)
    stripped = html_lib.unescape(stripped)
    stripped = re.sub(r"[ \t]+", " ", stripped)
    stripped = re.sub(r"\n{3,}", "\n\n", stripped)
    return stripped.strip()


class MockEmbeddingClient:
    """Deterministic 64-d bag-of-tokens hash embeddings for zero-cost local RAG tests."""

    dims = 64

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dims
            tokens = re.findall(r"\w+", text.lower())
            for tok in tokens:
                digest = hashlib.sha256(tok.encode("utf-8")).digest()
                idx = digest[0] % self.dims
                sign = 1.0 if (digest[1] & 1) == 0 else -1.0
                vec[idx] += sign
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append([v / norm for v in vec])
        return vectors


class LiteLLMEmbeddingClient:
    def __init__(self, model: str) -> None:
        self._model = model

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        import litellm

        resp = await litellm.aembedding(model=self._model, input=texts)
        return [list(item["embedding"]) for item in resp.data]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    va = np.asarray(a, dtype=np.float32)
    vb = np.asarray(b, dtype=np.float32)
    denom = float(np.linalg.norm(va) * np.linalg.norm(vb))
    if denom == 0.0:
        return 0.0
    return float(np.dot(va, vb) / denom)


async def ingest_knowledge_document(
    *,
    repo: KnowledgeBaseRepository,
    embedder: EmbeddingClientProtocol,
    org_id: str,
    title: str,
    source_type: str,
    raw_text: str,
    source_url: str | None = None,
) -> KnowledgeDocument:
    doc = await repo.create_document(
        KnowledgeDocument(
            id=f"kbdoc_{uuid4().hex[:12]}",
            org_id=org_id,
            title=title,
            source_type=source_type,  # type: ignore[arg-type]
            source_url=source_url,
            status="processing",
        )
    )
    chunks_text = chunk_text(raw_text)
    if not chunks_text:
        updated = await repo.update_document(
            doc.id,
            {"status": "failed", "error_message": "No extractable text found in document."},
        )
        return updated or doc

    embeddings = await embedder.embed_texts(chunks_text)
    chunk_models = [
        KnowledgeChunk(
            id=f"kbchk_{uuid4().hex[:12]}",
            document_id=doc.id,
            org_id=org_id,
            chunk_text=txt,
            embedding=emb,
        )
        for txt, emb in zip(chunks_text, embeddings, strict=True)
    ]
    await repo.insert_chunks(chunk_models)
    updated = await repo.update_document(
        doc.id, {"status": "ready", "chunk_count": len(chunk_models)}
    )
    return updated or doc


async def search_knowledge_base(
    *,
    repo: KnowledgeBaseRepository,
    embedder: EmbeddingClientProtocol,
    org_id: str,
    query: str,
    top_k: int = 3,
) -> list[KnowledgeChunk]:
    chunks = await repo.list_org_chunks(org_id)
    if not chunks:
        return []
    query_vec = (await embedder.embed_texts([query]))[0]
    scored = sorted(
        chunks,
        key=lambda c: cosine_similarity(query_vec, c.embedding),
        reverse=True,
    )
    return scored[:top_k]

