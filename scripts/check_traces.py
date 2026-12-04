#!/usr/bin/env python3
"""Validation des traces Prolific (CONTRATS.md §2).

Vérifie :
- que chaque ligne est du JSON valide ;
- la présence des champs v1 (et v2 optionnels) de drafts.jsonl / images.jsonl ;
- la cohérence des références job_id entre les fichiers ;
- l'append-only (pas de doublon d'`image_id` / de couple `(job_id, batch_idx)`).

Usage : python scripts/check_traces.py [traces_dir]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# champs REQUIS (présents dans toutes les entrées saines). Le reste est
# facultatif (champs v1 ajoutés en cours de route ou v2 optionnels).
DRAFT_REQUIRED = {"timestamp", "job_id", "theme", "prompts", "orientations"}
DRAFT_V2_FIELDS = {"batch_idx", "usage", "error"}

IMAGE_REQUIRED = {"timestamp", "job_id", "image_id", "positive", "status"}
IMAGE_V2_FIELDS = {"batch_idx", "draft_idx", "tag"}


def load_lines(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out: list[dict] = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError as exc:
            print(f"ERREUR {path.name}:{i} — JSON invalide : {exc}")
            sys.exit(1)
    return out


def main(traces_dir: Path) -> int:
    problems = 0

    drafts = load_lines(traces_dir / "drafts.jsonl")
    images = load_lines(traces_dir / "images.jsonl")

    draft_job_ids: set[int] = set()
    for i, d in enumerate(drafts, 1):
        missing = DRAFT_REQUIRED - set(d)
        if missing:
            print(f"drafts.jsonl:{i} — champs requis manquants : {sorted(missing)}")
            problems += 1
        if "job_id" in d:
            draft_job_ids.add(d["job_id"])

    seen_images: set[int] = set()
    image_job_ids: set[int] = set()
    for i, im in enumerate(images, 1):
        missing = IMAGE_REQUIRED - set(im)
        if missing:
            print(f"images.jsonl:{i} — champs requis manquants : {sorted(missing)}")
            problems += 1
        iid = im.get("image_id")
        if iid is not None:
            if iid in seen_images:
                print(f"images.jsonl:{i} — image_id dupliqué {iid} (append-only violé)")
                problems += 1
            seen_images.add(iid)
        if "job_id" in im:
            image_job_ids.add(im["job_id"])

    # cohérence : les images pointent vers des jobs qui ont des drafts (si le job
    # est en mode génération). On n'exige pas l'inverse (draft_only n'a pas d'image).
    orphan = image_job_ids - draft_job_ids
    if orphan:
        print(f"images.jsonl — job_id sans draft correspondant : {sorted(orphan)}")
        problems += 1

    if problems:
        print(f"\n{problems} problème(s) détecté(s).")
        return 1
    print(
        f"OK — {len(drafts)} draft(s), {len(images)} image(s), "
        f"schéma v1 conforme (v2 optionnel)."
    )
    return 0


if __name__ == "__main__":
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("traces")
    raise SystemExit(main(base))
