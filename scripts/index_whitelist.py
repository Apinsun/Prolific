#!/usr/bin/env python3
"""Indexe la whitelist danbooru (data/whitelist.txt) pour les suggestions check_tags.

Crée la collection ChromaDB `rag_whitelist` (embedding bge-m3). À relancer après
mise à jour de data/whitelist.txt. ~16 min pour 159k tags (noms de personnages exclus).

Usage : python scripts/index_whitelist.py
"""

from __future__ import annotations

import time
from pathlib import Path

from prolific.clients.ollama import OllamaClient
from prolific.config import load_config
from prolific.rag import RagIndex

WHITELIST_PATH = Path("data/whitelist.txt")


def main() -> None:
    cfg = load_config()
    rag = RagIndex(Path(cfg.rag.chroma_dir), OllamaClient(cfg.llm.base_url), cfg.rag.embed_model)
    if not WHITELIST_PATH.exists():
        print(f"whitelist absente : {WHITELIST_PATH}")
        return
    t0 = time.time()
    n = rag.index_whitelist(WHITELIST_PATH)
    print(f"whitelist indexée : {n} tags en {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
