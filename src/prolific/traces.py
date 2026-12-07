"""Capture de traces JSONL (pour un éventuel fine-tuning ultérieur).

Écrit dans `traces/` (gitignoré) :
- `drafts.jsonl`  : consigne → prompts générés (+ config, orientations, datasets).
- `images.jsonl`  : prompt final → résultat de génération (seed, dimensions, statut).

Sous-répertoires :
- `traces/test/`  : mode test (métriques + traces séparées).
- `traces/eval/`  : mode draft-only (évaluation d'un modèle, sans génération d'images).
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class TraceLogger:
    def __init__(self, directory: Path, enabled: bool = True) -> None:
        self.directory = Path(directory)
        self.test_directory = self.directory / "test"
        self.eval_directory = self.directory / "eval"
        self.enabled = enabled
        self._lock = threading.Lock()

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def _append(
        self,
        filename: str,
        record: dict[str, Any],
        subdir: str | None = None,
    ) -> None:
        if not self.enabled:
            return
        base = self.directory if subdir is None else self.directory / subdir
        base.mkdir(parents=True, exist_ok=True)
        with self._lock:
            with (base / filename).open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def log_draft(
        self,
        *,
        job_id: int,
        theme: str,
        style: str | None,
        datasets: list[str],
        n: int,
        temperature: float | None,
        prompts: list[str],
        orientations: list[str | None],
        tool_calls: list[dict],
        conversation: list[dict],
        model: str | None = None,
        orientation: str | None = None,
        preset: str | None = None,
        forced_searches: int | None = None,
        random_tags: bool | None = None,
        random_datasets: list[str] | None = None,
        min_words: int | None = None,
        draft_batch_size: int | None = None,
        tag: str | None = None,
        batch_idx: int | None = None,
        usage: dict | None = None,
        error: str | None = None,
        test_mode: bool = False,
        eval_mode: bool = False,
    ) -> None:
        subdir = "eval" if eval_mode else ("test" if test_mode else None)
        self._append(
            "drafts.jsonl",
            {
                "timestamp": self._now(),
                "job_id": job_id,
                "theme": theme,
                "style": style,
                "datasets": datasets,
                "n": n,
                "temperature": temperature,
                "model": model,
                "orientation": orientation,
                "preset": preset,
                "forced_searches": forced_searches,
                "random_tags": random_tags,
                "random_datasets": random_datasets,
                "min_words": min_words,
                "draft_batch_size": draft_batch_size,
                "tag": tag,
                "batch_idx": batch_idx,
                "usage": usage,
                "error": error,
                "prompts": prompts,
                "orientations": orientations,
                "tool_calls": tool_calls,
                "conversation": conversation,
            },
            subdir=subdir,
        )

    def log_image(
        self,
        *,
        job_id: int,
        image_id: int,
        positive: str,
        drafted: str | None = None,
        negative: str | None = None,
        seed: int | None = None,
        width: int | None = None,
        height: int | None = None,
        status: str,
        path: str | None = None,
        duration: float | None = None,
        error: str | None = None,
        batch_idx: int | None = None,
        draft_idx: int | None = None,
        tag: str | None = None,
        test_mode: bool = False,
    ) -> None:
        self._append(
            "images.jsonl",
            {
                "timestamp": self._now(),
                "job_id": job_id,
                "image_id": image_id,
                "positive": positive,
                "drafted": drafted,
                "negative": negative,
                "seed": seed,
                "width": width,
                "height": height,
                "status": status,
                "path": path,
                "duration_seconds": duration,
                "error": error,
                "batch_idx": batch_idx,
                "draft_idx": draft_idx,
                "tag": tag,
            },
            subdir="test" if test_mode else None,
        )

    def log_metric(self, record: dict[str, Any], eval_mode: bool = False) -> None:
        """Enregistre une métrique d'évaluation dans test/ (ou eval/ si eval_mode)."""
        self._append("metrics.jsonl", record, subdir="eval" if eval_mode else "test")

    def delete_job(self, job_id: int) -> None:
        """Supprime les traces d'un job (réécrit les fichiers sans ses lignes)."""
        for base in (self.directory, self.test_directory, self.eval_directory):
            for filename in ("drafts.jsonl", "images.jsonl", "metrics.jsonl"):
                self._drop_job(base / filename, job_id)

    def delete_image(self, job_id: int, image_id: int) -> None:
        """Supprime la ligne d'une image précise (job_id + image_id)."""
        for base in (self.directory, self.test_directory):
            path = base / "images.jsonl"
            if not path.exists():
                continue
            kept: list[str] = []
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    d = json.loads(line)
                    if d.get("job_id") == job_id and d.get("image_id") == image_id:
                        continue
                except (json.JSONDecodeError, TypeError):
                    pass
                kept.append(line)
            path.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")

    @staticmethod
    def subdir_for_job(*, draft_only: bool = False, test_mode: bool = False) -> str:
        """Sous-répertoire de traces d'un job ('prod', 'test' ou 'eval')."""
        if draft_only:
            return "eval"
        if test_mode:
            return "test"
        return "prod"

    def _bases(self, subdir: str | None) -> list[Path]:
        if subdir == "test":
            return [self.test_directory]
        if subdir == "eval":
            return [self.eval_directory]
        if subdir == "prod":
            return [self.directory]
        return [self.directory, self.test_directory, self.eval_directory]

    def load_drafts(
        self,
        *,
        job_id: int | None = None,
        tag: str | None = None,
        subdir: str | None = None,
    ) -> list[dict[str, Any]]:
        """Charge les entrées drafts, filtrées par job_id et/ou tag.

        `subdir` limite la lecture à un répertoire ('prod', 'test' ou 'eval') ;
        None (défaut) lit les trois.
        """
        out: list[dict[str, Any]] = []
        for base in self._bases(subdir):
            path = base / "drafts.jsonl"
            if not path.exists():
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    d = json.loads(line)
                except (json.JSONDecodeError, TypeError):
                    continue
                if job_id is not None and d.get("job_id") != job_id:
                    continue
                if tag is not None and d.get("tag") != tag:
                    continue
                out.append(d)
        return out

    def _drop_job(self, path: Path, job_id: int) -> None:
        if not path.exists():
            return
        kept: list[str] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                if json.loads(line).get("job_id") == job_id:
                    continue
            except (json.JSONDecodeError, TypeError):
                pass
            kept.append(line)
        path.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
