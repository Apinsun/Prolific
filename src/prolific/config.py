"""Configuration de Prolific (config.yaml), typée via pydantic."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field

DEFAULT_CONFIG_PATH = Path("config.yaml")


class LLMConfig(BaseModel):
    provider: str = "ollama"
    base_url: str = "http://localhost:11434"
    model: str = ""
    max_tokens: int = 6144      # num_predict (anti-boucle : plafond de tokens par réponse)
    timeout_seconds: float = 180.0  # timeout HTTP par requête LLM
    num_ctx: int = 32768        # fenêtre de contexte (tools + history + glossaire)
    repeat_penalty: float | None = None  # pénalité de répétition (1.1 à tester en P3)


class ComfyUIConfig(BaseModel):
    url: str = "http://127.0.0.1:8188"
    timeout: float = 300.0
    output_dir: str = ""


class OutputConfig(BaseModel):
    dir: str = "./output"


class ServerConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8000


class DatasetsConfig(BaseModel):
    dir: str = "./datasets"


class RagConfig(BaseModel):
    embed_model: str = "bge-m3"
    chroma_dir: str = "./chroma_db"


class LoggingConfig(BaseModel):
    level: str = "INFO"
    file: str = ""


class DedupConfig(BaseModel):
    """Déduplication approximative entre batches (anti-duplication multi-batch)."""
    jaccard_enabled: bool = True       # activer la mesure de diversité Jaccard
    jaccard_threshold: float = 0.8     # similarité au-delà de laquelle on régénère
    max_regenerations: int = 2         # tentatives de régénération max (puis on accepte)


class TracesConfig(BaseModel):
    enabled: bool = True
    dir: str = "traces"


class Config(BaseModel):
    llm: LLMConfig = Field(default_factory=LLMConfig)
    comfyui: ComfyUIConfig = Field(default_factory=ComfyUIConfig)
    output: OutputConfig = Field(default_factory=OutputConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)
    datasets: DatasetsConfig = Field(default_factory=DatasetsConfig)
    rag: RagConfig = Field(default_factory=RagConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    dedup: DedupConfig = Field(default_factory=DedupConfig)
    check_tags: bool = True       # vérification des tags contre la whitelist danbooru (SPEC_CHECK_TAGS.md)
    traces: TracesConfig = Field(default_factory=TracesConfig)


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> Config:
    """Charge config.yaml, avec valeurs par défaut si absent ou incomplet."""
    if not path.exists():
        return Config()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return Config(**data)
