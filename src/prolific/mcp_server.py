"""Serveur MCP : expose Prolific aux agents LLM externes (pi, Claude, ...).

Transport : Streamable HTTP (monté sur le même process FastAPI, chemin `/mcp`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastmcp import FastMCP

from prolific.clients.ollama import OllamaClient
from prolific.config import Config
from prolific.db import Database, serialize_job
from prolific.orchestrator import Orchestrator
from prolific.prompting import build_draft_system, build_draft_user
from prolific.rag import RagIndex
from prolific.stats import compute_job_stats
from prolific.traces import TraceLogger

MCP_NAME = "prolific"


def build_mcp(
    *,
    orchestrator: Orchestrator,
    db: Database,
    rag: RagIndex,
    manifest: dict[str, Any],
    config: Config,
    ollama: OllamaClient,
    trace_logger: TraceLogger | None = None,
) -> FastMCP:
    """Construit le serveur MCP avec les outils v1."""
    mcp = FastMCP(
        MCP_NAME,
        instructions=(
            "Prolific orchestre la génération d'images en masse via ComfyUI. "
            "Utilisez create_job pour lancer une génération (N images ou T minutes), "
            "get_job/list_jobs pour suivre, stop_job pour arrêter, list_workflows pour "
            "lister les workflows, list_datasets/search_terms pour la recherche de termes."
        ),
    )

    @mcp.tool()
    def list_workflows() -> list[dict[str, Any]]:
        """Liste les workflows ComfyUI disponibles (nom, description, style, formats)."""
        return [
            {
                "name": name,
                "description": entry.get("description", ""),
                "style": entry.get("style", "tags"),
                "formats": entry.get("formats", {}),
            }
            for name, entry in manifest.items()
        ]

    @mcp.tool()
    def list_datasets() -> list[dict[str, Any]]:
        """Arbre des datasets RAG indexés (dossiers → fichiers).

        Chaque nœud a un `id` (chemin) et un `type` (`dir` ou `file`). Un dossier
        peut être passé à `dataset` (search_terms/random_term) pour cibler tous ses
        CSV enfants ; un fichier cible un seul CSV.
        """
        return rag.dataset_tree()

    @mcp.tool()
    def search_terms(
        concept: str,
        dataset: str | None = None,
        top_k: int = 10,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        """Recherche des termes (tags ou vocabulaire) correspondant à un concept.

        Args:
            concept: Concept ou description en langage naturel.
            dataset: Id de dataset (fichier) ou de dossier (tous ses CSV enfants),
                tel que renvoyé par list_datasets. Optionnel ; tous sinon.
            top_k: Nombre maximum de résultats.
            category: Catégorie optionnelle pour filtrer (voir list_categories).
        """
        datasets = [dataset] if dataset else None
        return rag.search(concept, datasets=datasets, top_k=top_k, category=category)

    @mcp.tool()
    def list_categories(
        dataset: str | None = None, path: str | None = None, max_depth: int = 2
    ) -> list[dict[str, Any]]:
        """Catégories des datasets RAG, en arbre limité à `max_depth` (défaut 2).

        `path` (ex. ``attire > headwear``) zoome sur une branche ; sinon racine.
        Chaque nœud a `name`, `is_tag` (True = tag danbooru valide, False = simple
        catégorie) et éventuellement `children`, `tags` ou `has_more`. Chaque `name`
        est une catégorie valide pour `category` dans search_terms/random_term.
        """
        datasets = [dataset] if dataset else None
        return rag.list_categories(datasets, path=path, max_depth=max_depth)

    @mcp.tool()
    def random_term(
        category: str | None = None,
        dataset: str | None = None,
        count: int = 3,
    ) -> list[str]:
        """Tire des termes aléatoires (dans une catégorie si précisée)."""
        datasets = [dataset] if dataset else None
        return rag.random_terms(datasets, k=count, category=category)

    @mcp.tool()
    def create_job(
        theme: str,
        workflow: str,
        objective_type: str = "count",
        n: int | None = None,
        minutes: int | None = None,
        orientation: str = "carre",
        style: str | None = None,
        datasets: list[str] | None = None,
        swap_vram: bool = False,
        seed: int | None = None,
        temperature: float | None = None,
        batch: int = 1,
        min_words: int = 0,
        random_tags: bool = False,
        random_tags_count: int = 15,
        positive_suffix: str | None = None,
        positive_prefix: str | None = None,
        negative: str | None = None,
        filename_prefix: str | None = None,
        draft_batch_size: int | None = None,
        enable_traces: bool = True,
        preset: str | None = None,
        forced_searches: int | None = None,
        test_mode: bool = False,
        random_datasets: list[str] | None = None,
        draft_only: bool = False,
        tag: str | None = None,
        max_tokens: int | None = None,
        forbidden_tags: list[str] | None = None,
        visible_prefix: str | None = None,
        jaccard_enabled: bool | None = None,
        jaccard_threshold: float | None = None,
        max_regenerations: int | None = None,
        check_tags: bool | None = None,
    ) -> int:
        """Crée et lance un job de génération.

        Args:
            theme: Thème des images à générer.
            workflow: Nom du workflow ComfyUI (voir list_workflows).
            objective_type: 'count' (n images) ou 'duration' (minutes).
            n: Nombre d'images (si objective_type='count').
            minutes: Durée du job (si objective_type='duration').
            orientation: carre | paysage | portrait | random | auto (le modèle choisit).
            style: tags | prose | hybrid (défaut : celui du workflow).
            datasets: Datasets RAG actifs pour la rédaction.
            swap_vram: Décharger/recharger les modèles autour des lots.
            seed: Seed fixe (optionnel).
            temperature: Créativité du LLM (0.0-2.0 ; None = défaut du modèle).
            batch: Nombre d'images par prompt (seeds différents).
            min_words: Longueur minimale d'un prompt (0 = pas de minimum).
            random_tags: Injecter des termes aléatoires du RAG (si datasets sélectionnés).
            random_tags_count: Nombre de termes aléatoires proposés par prompt.
            positive_suffix: Texte concaténé au prompt positif.
            positive_prefix: Texte concaténé au DÉBUT du prompt positif (ex. trigger de LoRA).
            negative: Prompt négatif (remplace celui du workflow).
            filename_prefix: Sous-dossier de sortie (relatif au output_dir ComfyUI).
            draft_batch_size: Taille max d'un lot de rédaction (None = tout en un appel).
            enable_traces: Écrire les traces (dataset de fine-tuning). Défaut True.
            preset: Nom d'un preset de prompt (voir prompts/presets/).
            forced_searches: Nombre de recherches outils imposé avant la rédaction
                (None = défaut : 3 si datasets, sinon 0).
            test_mode: Mode test : traces et métriques dans traces/test/ (pas de traces normales).
            random_datasets: Datasets où piocher l'aléatoire (None = datasets de recherche).
            draft_only: Mode éval : rédige puis termine (pas de génération,
                traces dans traces/eval/).
            tag: Étiquette libre (ex. 'eval:v3') pour regrouper/filtrer les runs.
            max_tokens: Plafond de tokens par réponse LLM (anti-boucle). None = défaut config.
        """
        if objective_type == "count":
            if not n:
                raise ValueError("n est requis pour objective_type='count'")
            objective: dict = {"type": "count", "n": int(n)}
        elif objective_type == "duration":
            if not minutes:
                raise ValueError("minutes est requis pour objective_type='duration'")
            objective = {"type": "duration", "minutes": int(minutes)}
        else:
            raise ValueError("objective_type doit être 'count' ou 'duration'")

        fs = forced_searches
        if fs is None:
            fs = 3 if datasets else 0

        return orchestrator.submit(
            theme=theme,
            workflow=workflow,
            objective=objective,
            style=style,
            orientation=orientation,
            datasets=datasets,
            swap_vram=swap_vram,
            seed=seed,
            temperature=temperature,
            batch=batch,
            min_words=min_words,
            random_tags=random_tags,
            random_tags_count=random_tags_count,
            positive_suffix=positive_suffix,
            positive_prefix=positive_prefix,
            negative=negative,
            filename_prefix=filename_prefix,
            draft_batch_size=draft_batch_size,
            enable_traces=enable_traces,
            preset=preset,
            forced_searches=fs,
            test_mode=test_mode,
            random_datasets=random_datasets,
            draft_only=draft_only,
            tag=tag,
            max_tokens=max_tokens,
            forbidden_tags=forbidden_tags,
            visible_prefix=visible_prefix,
            jaccard_enabled=jaccard_enabled,
            jaccard_threshold=jaccard_threshold,
            max_regenerations=max_regenerations,
            check_tags=check_tags,
        )

    @mcp.tool()
    def get_job(job_id: int) -> dict[str, Any]:
        """Récupère l'état d'un job et la liste de ses images."""
        job = db.get_job(job_id)
        if job is None:
            return {"error": f"job {job_id} introuvable"}
        job = serialize_job(job)
        job["images"] = db.list_images(job_id)
        return job

    @mcp.tool()
    def list_jobs(limit: int = 20) -> list[dict[str, Any]]:
        """Liste les jobs récents (du plus récent au plus ancien)."""
        return [serialize_job(job) for job in db.list_jobs(limit)]

    @mcp.tool()
    def stop_job(job_id: int) -> str:
        """Demande l'arrêt propre d'un job (pris en compte entre deux images)."""
        orchestrator.stop(job_id)
        return f"Arrêt demandé pour le job {job_id}."

    @mcp.tool()
    def resume_job(job_id: int) -> str:
        """Reprend un job mis en pause (depuis le checkpoint LangGraph)."""
        orchestrator.resume(job_id)
        return f"Reprise demandée pour le job {job_id}."

    @mcp.tool()
    def delete_traces(job_id: int) -> str:
        """Retire un job des traces (dataset de fine-tuning), sans supprimer le job."""
        if trace_logger is not None:
            trace_logger.delete_job(job_id)
        return f"Traces du job {job_id} retirées."

    @mcp.tool()
    def delete_job(job_id: int) -> str:
        """Supprime un job et ses images (fichiers si output_dir configuré).

        Les traces sont conservées : utiliser delete_traces pour les retirer,
        ou purge_job pour tout supprimer.
        """
        if db.get_job(job_id) is None:
            return f"Job {job_id} introuvable."
        orchestrator.stop(job_id)
        if config.comfyui.output_dir:
            out = Path(config.comfyui.output_dir)
            for img in db.list_images(job_id):
                if img.get("path"):
                    try:
                        (out / img["path"]).unlink(missing_ok=True)
                    except OSError:
                        pass
        db.delete_job(job_id)
        return f"Job {job_id} supprimé (traces conservées)."

    @mcp.tool()
    def purge_job(job_id: int) -> str:
        """Supprime un job, ses images (fichiers) ET ses traces."""
        if db.get_job(job_id) is None:
            return f"Job {job_id} introuvable."
        orchestrator.stop(job_id)
        if config.comfyui.output_dir:
            out = Path(config.comfyui.output_dir)
            for img in db.list_images(job_id):
                if img.get("path"):
                    try:
                        (out / img["path"]).unlink(missing_ok=True)
                    except OSError:
                        pass
        db.delete_job(job_id)
        if trace_logger is not None:
            trace_logger.delete_job(job_id)
        return f"Job {job_id} purgé (images + traces)."

    @mcp.tool()
    def model_temperature(model: str) -> float | None:
        """Température déclarée par un modèle Ollama (None = défaut du modèle)."""
        return ollama.model_temperature(model)

    @mcp.tool()
    def preview_job(
        theme: str,
        workflow: str = "test-dollamor",
        style: str | None = None,
        datasets: list[str] | None = None,
        preset: str | None = None,
        forced_searches: int | None = None,
        random_tags: bool = False,
        random_tags_count: int = 15,
        random_datasets: list[str] | None = None,
        n: int = 5,
        orientation: str = "auto",
        forbidden_tags: list[str] | None = None,
        visible_prefix: str | None = None,
    ) -> dict[str, Any]:
        """Rend le system + user exacts qui seraient envoyés (sans appeler le LLM)."""
        datasets = datasets or []
        fs = forced_searches
        if fs is None:
            fs = 3 if datasets else 0
        random_terms: list[list[str]] = []
        if random_tags and (random_datasets or datasets):
            rds = random_datasets or datasets
            random_terms = [rag.random_terms(rds, k=random_tags_count) for _ in range(n)]
        system = build_draft_system(
            style=style, datasets=datasets, random_terms=random_terms,
            prompts_dir=orchestrator.prompts_dir, preset=preset,
        )
        user = build_draft_user(
            n=n, theme=theme, orientation=orientation,
            forbidden_tags=forbidden_tags, visible_prefix=visible_prefix,
            prompts_dir=orchestrator.prompts_dir,
        )
        if fs > 0 and datasets:
            user += (
                f"\n\nIMPORTANT : effectue exactement {fs} recherches avec les "
                f"outils (search_terms, list_categories ou random_term) avant de rédiger les prompts."
            )
        return {"system": system, "user": user, "forced_searches": fs}

    @mcp.tool()
    def get_job_stats(job_id: int) -> dict[str, Any]:
        """Stats d'un job : base + diversité (Jaccard) + réutilisation des termes."""
        drafts = trace_logger.load_drafts(job_id=job_id) if trace_logger else []
        images = db.list_images(job_id)
        return compute_job_stats(job_id, drafts, images)

    @mcp.tool()
    def get_job_messages(job_id: int) -> dict[str, Any]:
        """Conversation exacte du LLM (system/user/assistant/tool) d'un job."""
        drafts = trace_logger.load_drafts(job_id=job_id) if trace_logger else []
        return {
            "job_id": job_id,
            "conversations": [
                {"batch_idx": d.get("batch_idx"), "messages": d.get("conversation", [])}
                for d in drafts
            ],
        }

    @mcp.tool()
    def get_theme_stats(tag: str = "") -> dict[str, Any]:
        """Agrégats par thème (filtrés par tag si fourni)."""
        drafts = trace_logger.load_drafts(tag=tag or None) if trace_logger else []
        agg: dict[str, dict[str, Any]] = {}
        for d in drafts:
            theme = d.get("theme") or "(sans thème)"
            a = agg.setdefault(theme, {"prompts": 0, "tags": 0, "tool_calls": 0, "tokens": 0})
            prompts = d.get("prompts", [])
            a["prompts"] += len(prompts)
            a["tags"] += sum(len([t for t in p.split(",") if t.strip()]) for p in prompts)
            a["tool_calls"] += len(d.get("tool_calls", []))
            a["tokens"] += (d.get("usage") or {}).get("tokens") or 0
        themes = [
            {**a, "theme": theme, "avg_tags": round(a["tags"] / a["prompts"], 2) if a["prompts"] else 0}
            for theme, a in agg.items()
        ]
        themes.sort(key=lambda x: -x["prompts"])
        return {"themes": themes}

    @mcp.tool()
    def delete_image(job_id: int, image_id: int) -> str:
        """Supprime une image précise (fichier + trace), sans toucher au reste du job."""
        img = next((i for i in db.list_images(job_id) if i["id"] == image_id), None)
        if img is None:
            return f"Image {image_id} introuvable dans le job {job_id}."
        if img.get("path") and config.comfyui.output_dir:
            try:
                (Path(config.comfyui.output_dir) / img["path"]).unlink(missing_ok=True)
            except OSError:
                pass
        if trace_logger is not None:
            trace_logger.delete_image(job_id, image_id)
        db.delete_image(image_id)
        return f"Image {image_id} du job {job_id} supprimée."

    return mcp
