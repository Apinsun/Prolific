# TODO

## ✅ Fait — reprise d'un job en pause

La vraie reprise est implémentée :

- **Pause** : `interrupt()` LangGraph entre deux images → statut `paused`.
- **Reprise** : `POST /api/jobs/{id}/resume` (et bouton UI) → `graph.invoke(None,
  thread_id=job_id)` depuis le checkpoint.
- **Idempotence** : `generate` repart de `images_done` (pas de doublons).
- **Pause/reprise globale** : boutons « Tout en pause » / « Tout reprendre »
  (`/api/jobs/pause-all`, `/api/jobs/resume-all`) ; la file survit au redémarrage
  (reconstruction de l'état depuis la base).
- **Pré-rédaction** : en mode `count`, tous les prompts sont rédigés avant de générer
  (un seul cycle VRAM).

## ✅ Fait — anti-boucle & diversité (v2, cf. ROADMAP_HARNESS.md)

- `num_predict` (max_tokens), timeout HTTP, défaut `forced_searches=3`, caps 8/24.
- Loop-breaker, refine sans outils, message d'interruption figé.
- Trace v2 (`batch_idx`, `usage`, `error`), `scripts/check_traces.py`.
- États de job (`state`), endpoints `preview`/`stats`/`delete_image`, outils MCP miroirs.
- `forbidden_tags` + `visible_prefix`.
- Filtre de similarité Jaccard (configurable) avec régénération auto.

## Autres pistes

- Validation sur éval de `repeat_penalty=1.1` + `repeat_last_n=256`.
- Scénario de test `num_predict` bas (vérifier l'interruption).
- Réglage du seuil de similarité du RAG (actuellement 0.3).
- Wrapper MCP en stdio (en plus du HTTP), pour les outils qui l'exigent.
- Navigation du lightbox à la molette / tactile (en plus des flèches et boutons).
- Re-rendu incrémental des vignettes pendant la génération.
- Validation des tags rédigés contre l'index danbooru (signaler les tags hallucinés).
- Servir les images depuis Prolific (pour que les miniatures marchent sans ComfyUI).
- Jobs de rédaction parallèles (le worker est unique ; la génération reste limitée
  par la VRAM, mais la rédaction de plusieurs jobs pourrait tourner en parallèle).
- **Stockage des conversations par job** : `traces/eval/drafts.jsonl` pèse 303 Mo et
  `load_drafts` relit tout à chaque appel (~1,3 s). Direction retenue si on change
  quelque chose : un stockage de conversations **par job** (plutôt qu'un index SQLite
  d'offsets à côté du JSONL, ou SQLite comme store primaire). C'est un changement de
  format de trace → à passer par CONTRATS.md §2/§6 + coordination finetune (lecture en
  lecture seule). Pas pour aujourd'hui.
