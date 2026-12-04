# CONTRATS — Backend / UI / Fine-tuning

> **Source de vérité unique** des interfaces entre les 3 entités du projet.
> Toute évolution de format, d'API ou de taxonomie passe par ce fichier **AVANT**
> l'implémentation. Versionné dans `~/Code/Prolific` ; `~/Code/Finetune_Prolific`
> le référence (pas de copie divergente).

## 1. Méthode de travail

1. **Source unique** : ce fichier (+ changelog §6). Les 3 entités s'y réfèrent.
2. **Processus** : proposition ici → validation (Arnaud) → implémentation → mise à jour
   des roadmaps (`ROADMAP_HARNESS.md`, `ROADMAP_UI.md`, `docs/ROADMAP_TRAINING.md`).
3. **Règle MCP = UI** : les outils MCP enveloppent les MÊMES endpoints backend que l'UI
   consomme. Aucune logique métier dupliquée — une seule source de vérité.
4. **Validation** : `scripts/check_traces.py` (schéma + cohérence `job_id`), à lancer
   après toute modification backend.
5. **Propriété des données** : le backend écrit les traces ; le finetune les lit en
   **lecture seule** (jamais d'écriture hors mode test/eval) ; l'UI ne fait qu'afficher.

## 2. Format des traces (contrat principal du finetune)

### `drafts.jsonl` — un lot de drafts par ligne
| Champ | v1 | v2 |
|---|---|---|
| `timestamp`, `job_id`, `theme`, `style`, `model`, `temperature`, `orientation`, `preset` | ✅ | ✅ |
| `datasets`, `n`, `forced_searches`, `random_tags`, `random_datasets`, `min_words`, `draft_batch_size`, `tag` | ✅ | ✅ |
| `prompts[]`, `orientations[]`, `tool_calls[]`, `conversation[]` | ✅ | ✅ |
| `batch_idx` (indice du lot dans une job multi-batch) | ❌ | ➕ |
| `usage {tokens, duration_ms, done_reason}` (anti-boucle : suivi de longueur) | ❌ | ➕ |
| `error` (str \| null) | ❌ | ➕ |

### `images.jsonl` — une image par ligne
| Champ | v1 | v2 |
|---|---|---|
| `timestamp`, `job_id`, `image_id`, `positive`, `drafted`, `negative`, `seed`, `width`, `height`, `status`, `path`, `duration_seconds`, `error` | ✅ | ✅ |
| `batch_idx`, `draft_idx` (liaison image↔draft précise) | ❌ | ➕ |
| `tag` (str \| null) | ❌ | ➕ |

### `metrics.jsonl` — métriques de base (mode test/eval uniquement)
Champs actuels conservés (`job_id`, `theme`, `model`, `tag`, `n_requested`,
`n_returned`, `tool_call_count`, `tool_call_errors`, …) + en v2 : `tokens`, `duration_ms`.

### Règles
- **Append-only** : jamais d'édition d'une ligne existante ; la purge passe par les
  endpoints de suppression (job → bientôt image).
- `job_id` = référence commune ; sous-répertoires `test/` (test_mode) et `eval/`
  (draft_only) isolés des traces de prod.
- Le finetune s'appuie sur : `theme`, `prompts`, `orientations`, `tool_calls`,
  `conversation` (SFT), `tag` (sélection) et bientôt `usage` + `batch_idx` (diagnostics).

## 3. Taxonomie des tags (à figer — les stats s'adaptent)

Format : `scope:label` (séparateur `:`). Un job = un tag principal.

| Scope | Usage | Stats pertinentes |
|---|---|---|
| `eval:<nom>` | évals finetune (draft_only) | hallucination, entropie, tool_usage, parse — nécessitent la whitelist (côté finetune) |
| `gold` | référence teacher | comparaison qualitative |
| `campaign:<nom>` | campagnes d'entraînement | tags moyens, conformité, dédup batches |
| `dev` / `prod` | usage réel | stats de base + alertes (durées, erreurs, tokens) |

Règles d'adaptation :
- Stats **profondes** (whitelist) → uniquement tags `eval:` ; l'UI les marque
  indisponibles sinon.
- Stats **multi-batch** (dédup Jaccard) → uniquement si `batch_idx` présent et batch ≥ 2.
- Stats **images** (durées, statuts) → uniquement sur `images.jsonl`.

## 4. API (contrats UI & MCP)

### États de job (nouveau — source de l'indicateur d'étape UI)
`queued → drafting → generating → done | failed | cancelled`
→ exposés via `GET /jobs` et `GET /jobs/{id}` (champ `state`).

### Endpoints stables (existants)
`GET /config` · `GET /jobs` · `POST /jobs` · `GET /jobs/{id}` ·
`POST /jobs/{id}/stop|resume` · `DELETE /jobs/{id}/traces` · `DELETE /jobs/{id}` ·
`DELETE /jobs/{id}/purge`

### Endpoints nouveaux (v2)
| Endpoint | But |
|---|---|
| `POST /jobs/preview` | rend le **system + user exacts** qui seront envoyés (sans appeler le LLM) — alimente la page config UI |
| `GET /jobs/{id}/stats` | stats de base du job (tokens, durée, tool_calls, tags moyens, dédup batches) |
| `GET /stats/theme?tag=…` | agrégats par thème (graphiques) |
| `GET /jobs/{id}/messages` | conversation exacte (debug/analyse) |
| `DELETE /jobs/{id}/images/{image_id}` | **suppression fine** : image + sa ligne trace |

### Contrôles LLM exposés au job (nouveau)
`max_tokens` (num_predict) · `temperature` (existant) · `seed` · `repeat_penalty`
(avancé). → Miroir exact dans la page config UI.

### MCP
Mêmes capacités via outils (`preview_job`, `get_job_stats`, `get_theme_stats`,
`delete_image`…) — wrappers des endpoints ci-dessus, **pas de réimplémentation**.

## 5. Partage des métriques

- **Backend** : stats de base sans whitelist (durées, tokens, tool_calls, tags moyens,
  statuts, erreurs) — dispo UI + MCP via `/stats`.
- **Finetune** : stats profondes (hallucination, entropie, tool_usage, compliance) —
  calculées depuis `traces/eval/drafts.jsonl` (tags `eval:`), résultats dans
  `Finetune_Prolific/data/eval/results/`. Conventions de nommage alignées avec les
  stats backend (métrique, thème, modèle, tag).
- **UI** : graphiques adaptés au type de trace (drafts vs images) et au tag (eval vs prod).

## 6. Changelog

- **v1 (actuel)** : formats §2 colonne v1 ; API §4 existante.
- **v2 (implémenté 2026-12-04)** : `batch_idx`, `usage`, `error` (drafts) ;
  `batch_idx`/`draft_idx`, `tag` (images) ; états de job (`state`) ; endpoints
  preview/stats/suppression fine ; contrôles LLM `max_tokens`/`seed`/`repeat_penalty` ;
  `check_traces.py` ; anti-boucle (num_predict, caps 8/24, loop-breaker, interruption) ;
  `forbidden_tags` + `visible_prefix`. Reste à valider sur éval : régénération Jaccard,
  `repeat_penalty=1.1`/`repeat_last_n=256`.
