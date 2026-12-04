"""API REST (JSON) pour l'interface web."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from prolific.clients.ollama import OllamaClient
from prolific.config import Config
from prolific.db import Database, serialize_job
from prolific.orchestrator import Orchestrator
from prolific.prompting import build_draft_system, build_draft_user, list_presets
from prolific.rag import RagIndex
from prolific.traces import TraceLogger

STYLES = ["tags", "prose", "hybrid"]
ORIENTATIONS = ["carre", "paysage", "portrait", "random", "auto"]


class JobCreate(BaseModel):
    theme: str
    workflow: str
    model: str | None = None
    objective_type: str = "count"
    n: int | None = None
    minutes: int | None = None
    orientation: str = "carre"
    style: str | None = None
    datasets: list[str] = []
    swap_vram: bool = False
    positive_suffix: str | None = None
    positive_prefix: str | None = None
    negative: str | None = None
    temperature: float | None = None
    batch: int = 1
    min_words: int = 0
    random_tags: bool = False
    random_tags_count: int = 15
    seed: int | None = None
    filename_prefix: str | None = None
    draft_batch_size: int | None = None
    enable_traces: bool = True
    preset: str | None = None
    forced_searches: int | None = None   # None → défaut : 3 si datasets, sinon 0
    test_mode: bool = False
    random_datasets: list[str] | None = None
    draft_only: bool = False
    tag: str | None = None
    max_tokens: int | None = None
    forbidden_tags: list[str] | None = None
    visible_prefix: str | None = None
    jaccard_enabled: bool | None = None
    jaccard_threshold: float | None = None
    max_regenerations: int | None = None


def build_api(
    *,
    config: Config,
    db: Database,
    ollama: OllamaClient,
    rag: RagIndex,
    manifest: dict[str, Any],
    orchestrator: Orchestrator,
    trace_logger: TraceLogger | None = None,
) -> APIRouter:
    router = APIRouter()

    def _image_url(path: str | None) -> str | None:
        """Construit l'URL ComfyUI /view d'une image (stockée en 'subfolder/filename')."""
        if not path:
            return None
        path = path.lstrip("/")
        if "/" in path:
            subfolder, filename = path.rsplit("/", 1)
        else:
            subfolder, filename = "", path
        base = config.comfyui.url.rstrip("/")
        return f"{base}/view?filename={filename}&subfolder={subfolder}&type=output"

    def _job_detail(job_id: int) -> dict[str, Any]:
        job = db.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job introuvable")
        job = serialize_job(job)
        images = db.list_images(job_id)
        for img in images:
            img["url"] = _image_url(img.get("path"))
        job["images"] = images
        return job

    @router.get("/config")
    def get_config() -> dict[str, Any]:
        models: list[str] = []
        try:
            models = [m["name"] for m in ollama.list_models()]
        except Exception:
            pass
        return {
            "workflows": [
                {
                    "name": name,
                    "description": entry.get("description", ""),
                    "style": entry.get("style", "tags"),
                    "formats": entry.get("formats", {}),
                }
                for name, entry in manifest.items()
            ],
            "models": models,
            "datasets": rag.list_datasets(),
            "styles": STYLES,
            "orientations": ORIENTATIONS,
            "presets": list_presets(orchestrator.prompts_dir),
        }

    @router.get("/model_temperature")
    def model_temperature(model: str) -> dict[str, float | None]:
        """Température déclarée par un modèle Ollama (None = défaut du modèle)."""
        return {"temperature": ollama.model_temperature(model)}

    @router.post("/jobs")
    def create_job(payload: JobCreate) -> dict[str, int]:
        if payload.objective_type == "count":
            if not payload.n:
                raise HTTPException(status_code=400, detail="n requis pour objective_type='count'")
            objective: dict = {"type": "count", "n": payload.n}
        elif payload.objective_type == "duration":
            if not payload.minutes:
                raise HTTPException(
                    status_code=400, detail="minutes requis pour objective_type='duration'"
                )
            objective = {"type": "duration", "minutes": payload.minutes}
        else:
            raise HTTPException(status_code=400, detail="objective_type invalide")

        # défaut anti-boucle : 3 recherches si des datasets sont sélectionnés (0 sinon)
        forced_searches = payload.forced_searches
        if forced_searches is None:
            forced_searches = 3 if payload.datasets else 0

        job_id = orchestrator.submit(
            theme=payload.theme,
            workflow=payload.workflow,
            objective=objective,
            model=payload.model,
            style=payload.style,
            orientation=payload.orientation,
            datasets=payload.datasets,
            swap_vram=payload.swap_vram,
            seed=payload.seed,
            positive_suffix=payload.positive_suffix,
            positive_prefix=payload.positive_prefix,
            negative=payload.negative,
            temperature=payload.temperature,
            batch=payload.batch,
            min_words=payload.min_words,
            random_tags=payload.random_tags,
            random_tags_count=payload.random_tags_count,
            filename_prefix=payload.filename_prefix,
            draft_batch_size=payload.draft_batch_size,
            enable_traces=payload.enable_traces,
            preset=payload.preset,
            forced_searches=forced_searches,
            test_mode=payload.test_mode,
            random_datasets=payload.random_datasets,
            draft_only=payload.draft_only,
            tag=payload.tag,
            max_tokens=payload.max_tokens,
            forbidden_tags=payload.forbidden_tags,
            visible_prefix=payload.visible_prefix,
            jaccard_enabled=payload.jaccard_enabled,
            jaccard_threshold=payload.jaccard_threshold,
            max_regenerations=payload.max_regenerations,
        )
        return {"job_id": job_id}

    @router.get("/jobs")
    def list_jobs(
        search: str = "",
        status: str = "",
        offset: int = 0,
        limit: int = 20,
    ) -> dict[str, Any]:
        jobs, total = db.search_jobs(search=search, status=status, offset=offset, limit=limit)
        return {"jobs": [serialize_job(job) for job in jobs], "total": total}

    @router.get("/jobs/{job_id}")
    def get_job(job_id: int) -> dict[str, Any]:
        return _job_detail(job_id)

    @router.post("/jobs/{job_id}/stop")
    def stop_job(job_id: int) -> dict[str, str]:
        if db.get_job(job_id) is None:
            raise HTTPException(status_code=404, detail="job introuvable")
        orchestrator.stop(job_id)
        return {"status": "stopping"}

    @router.post("/jobs/{job_id}/resume")
    def resume_job(job_id: int) -> dict[str, str]:
        if db.get_job(job_id) is None:
            raise HTTPException(status_code=404, detail="job introuvable")
        orchestrator.resume(job_id)
        return {"status": "resuming"}

    @router.post("/jobs/pause-all")
    def pause_all_jobs() -> dict[str, str]:
        orchestrator.pause_all()
        return {"status": "pausing_all"}

    @router.post("/jobs/resume-all")
    def resume_all_jobs() -> dict[str, str]:
        orchestrator.resume_all()
        return {"status": "resuming_all"}

    @router.delete("/jobs/{job_id}/traces")
    def delete_job_traces(job_id: int) -> dict[str, str]:
        """Retire uniquement les traces (dataset de fine-tuning), garde le job.

        Fonctionne même si le job a déjà été supprimé (les traces sont indépendantes).
        """
        if trace_logger is not None:
            trace_logger.delete_job(job_id)
        return {"status": "traces_deleted"}

    @router.delete("/jobs/{job_id}")
    def delete_job(job_id: int) -> dict[str, str]:
        """Supprime le job et ses images (fichiers si output_dir configuré).

        Les traces sont conservées : utiliser /jobs/{id}/traces pour les retirer,
        ou /jobs/{id}/purge pour tout supprimer.
        """
        if db.get_job(job_id) is None:
            raise HTTPException(status_code=404, detail="job introuvable")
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
        return {"status": "deleted"}

    @router.delete("/jobs/{job_id}/purge")
    def purge_job(job_id: int) -> dict[str, str]:
        """Supprime le job, ses images (fichiers) ET ses traces."""
        if db.get_job(job_id) is None:
            raise HTTPException(status_code=404, detail="job introuvable")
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
        return {"status": "purged"}

    @router.delete("/jobs/{job_id}/images/{image_id}")
    def delete_image(job_id: int, image_id: int) -> dict[str, str]:
        """Suppression fine : image (fichier) + sa ligne trace, sans toucher au reste."""
        img = next((i for i in db.list_images(job_id) if i["id"] == image_id), None)
        if img is None:
            raise HTTPException(status_code=404, detail="image introuvable")
        if img.get("path") and config.comfyui.output_dir:
            try:
                (Path(config.comfyui.output_dir) / img["path"]).unlink(missing_ok=True)
            except OSError:
                pass
        if trace_logger is not None:
            trace_logger.delete_image(job_id, image_id)
        db.delete_image(image_id)
        return {"status": "image_deleted"}

    @router.post("/jobs/preview")
    def preview_job(payload: JobCreate) -> dict[str, Any]:
        """Rend le system + user exacts qui seront envoyés (sans appeler le LLM)."""
        datasets = payload.datasets or []
        fs = payload.forced_searches
        if fs is None:
            fs = 3 if datasets else 0
        n = payload.n or 1
        random_terms: list[list[str]] = []
        if payload.random_tags and (payload.random_datasets or datasets):
            rds = payload.random_datasets or datasets
            random_terms = [rag.random_terms(rds, k=payload.random_tags_count) for _ in range(n)]
        system = build_draft_system(
            style=payload.style,
            datasets=datasets,
            random_terms=random_terms,
            prompts_dir=orchestrator.prompts_dir,
            preset=payload.preset,
        )
        user = build_draft_user(
            n=n,
            theme=payload.theme,
            orientation=payload.orientation,
            forbidden_tags=payload.forbidden_tags,
            visible_prefix=payload.visible_prefix,
            prompts_dir=orchestrator.prompts_dir,
        )
        if fs > 0 and datasets:
            user += (
                f"\n\nIMPORTANT : effectue exactement {fs} recherches avec les "
                f"outils (search_terms, list_categories ou random_term) avant de rédiger les prompts."
            )
        return {"system": system, "user": user, "forced_searches": fs}

    @router.get("/jobs/{job_id}/stats")
    def job_stats(job_id: int) -> dict[str, Any]:
        """Stats de base d'un job (tokens, durée, tool_calls, tags moyens, images)."""
        drafts = trace_logger.load_drafts(job_id=job_id) if trace_logger else []
        tokens = sum((d.get("usage") or {}).get("tokens") or 0 for d in drafts)
        duration_ms = sum((d.get("usage") or {}).get("duration_ms") or 0 for d in drafts)
        tool_calls = sum(len(d.get("tool_calls", [])) for d in drafts)
        prompts = [p for d in drafts for p in d.get("prompts", [])]
        tags = [t.strip() for p in prompts for t in p.split(",") if t.strip()]
        images = db.list_images(job_id)
        return {
            "job_id": job_id,
            "draft_batches": len(drafts),
            "prompts": len(prompts),
            "tokens": tokens,
            "duration_ms": duration_ms,
            "tool_calls": tool_calls,
            "avg_tags": round(len(tags) / len(prompts), 2) if prompts else 0,
            "images": {
                "total": len(images),
                "done": sum(1 for i in images if i["status"] == "done"),
                "failed": sum(1 for i in images if i["status"] == "failed"),
            },
        }

    @router.get("/jobs/{job_id}/messages")
    def job_messages(job_id: int) -> dict[str, Any]:
        """Conversation exacte du LLM (system/user/assistant/tool) — debug/analyse."""
        drafts = trace_logger.load_drafts(job_id=job_id) if trace_logger else []
        return {
            "job_id": job_id,
            "conversations": [
                {"batch_idx": d.get("batch_idx"), "messages": d.get("conversation", [])}
                for d in drafts
            ],
        }

    @router.get("/jobs/{job_id}/drafts")
    def job_drafts(job_id: int) -> dict[str, Any]:
        """Prompts rédigés d'un job (utile pour le mode draft_only, sans images)."""
        drafts = trace_logger.load_drafts(job_id=job_id) if trace_logger else []
        return {
            "job_id": job_id,
            "drafts": [
                {
                    "batch_idx": d.get("batch_idx"),
                    "prompts": d.get("prompts", []),
                    "orientations": d.get("orientations", []),
                    "usage": d.get("usage"),
                    "tool_calls": d.get("tool_calls", []),
                }
                for d in drafts
            ],
        }

    @router.get("/stats/theme")
    def theme_stats(tag: str = "") -> dict[str, Any]:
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

    return router
