"""Central configuration for the RAG pipeline. Values can be overridden with environment variables."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
CORPUS_DIR = Path(os.getenv("CORPUS_DIR", ROOT / "corpus"))
CHROMA_DIR = Path(os.getenv("CHROMA_DIR", ROOT / "chroma_db"))
COLLECTION = "hr_policies"

# Embeddings: small, fast, runs locally on CPU through ONNX (no PyTorch needed).
EMBED_MODEL = os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5")

# Chunking (measured in words)
MIN_CHUNK_WORDS = int(os.getenv("MIN_CHUNK_WORDS", "60"))
MAX_CHUNK_WORDS = int(os.getenv("MAX_CHUNK_WORDS", "350"))
OVERLAP_WORDS = int(os.getenv("OVERLAP_WORDS", "40"))

# Retrieval
TOP_K = int(os.getenv("TOP_K", "5"))
# Below this cosine similarity for the best chunk, the question is treated as out of corpus.
MIN_SCORE = float(os.getenv("MIN_SCORE", "0.55"))

# LLM (OpenAI-compatible endpoint such as OpenRouter)
LLM_API_KEY = os.getenv("LLM_API_KEY")
LLM_MODEL = os.getenv("LLM_MODEL")
LLM_BASE_URL = os.getenv("LLM_BASE_URL")
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0"))
LLM_SEED = int(os.getenv("LLM_SEED", "42"))

SEED = 42
