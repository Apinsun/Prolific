# ROADMAP HARNESS — backend (anti-boucle, contrôles, traces & analyse)

Feuille de route pour l'agent qui améliore le backend Prolific.
Contexte : retours grandeur nature (génération géante, duplication multi-batch,
instructions complexes) + besoins analyse/UI (contrôles LLM, stats, suppression fine).
Les interfaces sont définies dans **`CONTRATS.md`** (à lire d'abord) ; le côté UI dans
`ROADMAP_UI.md` ; le côté entraînement dans `~/Code/Finetune_Prolific/docs/ROADMAP_TRAINING.md`.

## Spec à implémenter

- **`SPEC_CHECK_TAGS.md`** → outil de vérification des tags (option b) : whitelist partagée
  + suggestions RAG + correction dans les traces. Non compté dans `forced_searches`.

## Constats vérifiés dans le code

- **Aucun `num_predict`** : `ChatOllama(model, base_url, temperature, reasoning)` dans
  `src/prolific/orchestrator.py:143` — une seule réponse peut durer des minutes.
- **Mode libre par défaut** : `JobCreate.forced_searches: int = 0` dans
  `src/prolific/api.py:47`. Le budget strict de `_run_until_answer`
  (`src/prolific/agent.py`) ne s'active que si `forced_searches > 0` (éval).
- **Refine loop avec outils** : `min_words` (35 tags) → jusqu'à
  `MAX_REFINE_ITERATIONS = 2` relances de la boucle agent COMPLÈTE avec outils
  (`src/prolific/agent.py`, `draft_prompts_agent`), alors que le message de refine
  (`_build_refine_message`) fournit déjà un glossaire.
- **`MAX_TOOL_ITERATIONS = 6`** limite les ROUNDS, pas les tool calls par réponse.
- Déjà en place ✅ : pas de recherche demandée sans dataset, budget exact-N en éval,
  dédup exacte post-hoc, `history_hint`, MCP monté sur `/mcp`.

## Décisions prises avec Arnaud

- **Le mode libre est retiré** : défaut `forced_searches = 3` quand des datasets sont
  sélectionnés (0 sinon). Aligne prod/éval/entraînement.
- Le **cap caché reste quand même** (ceinture + bretelles) : un modèle stochastique
  bouclera toujours un jour, même en exact-N (JSON final géant possible).
- Un modèle « plus intelligent » n'est PAS un substitut aux caps. Réintroduire le mode
  libre un jour = cap caché + exemples d'entraînement en mode libre (variable N + stop).

## P0 — anti-boucle (urgent)

1. **`num_predict`** (~4096-6144) passé à `ChatOllama` dans `_make_llm`
   (orchestrator.py). Gérer `done_reason="length"` : la réponse tronquée passe quand
   même dans le parse JSON existant (`_parse_draft` retry déjà en place).
   *Critère : aucune réponse > ~6k tokens ; une job ne dépasse plus ~2 min de génération.*
2. **Timeout par requête + wall-clock par job** : job marquée en échec/partiel au lieu
   de bloquer la file.
3. `JobCreate.forced_searches` : défaut 0 → **3 si `datasets` non vide** (0 sinon).
   Garder `forced_searches=0` explicite pour les power users, mais avec le cap (tâche 4).
4. **Cap caché toujours actif** : max **8 tool calls par réponse** (les excédentaires
   sont ignorés, pas exécutés) + max **24 par job**. Généraliser le budget strict de
   `_run_until_answer` au mode sans `exact_tool_calls`. Cap atteint → message
   d'interruption (tâche 7).
   *Critère : aucune job > 24 tool calls, même en forced_searches=0 explicite.*

## P1 — loop-breaker, refine, interruption, contrôles

5. **Loop-breaker par répétition** : même outil + mêmes args ×3 → ne pas ré-exécuter,
   injecter le dernier résultat + message d'interruption.
   (Réfs : cookbook Mistral « Stop an agent that repeats itself » ; qwen-code per-turn
   circuit breaker #5234.)
6. **Refine sans outils** : pendant le refine, appeler le LLM SANS outils
   (`llm.invoke` au lieu de `llm_with_tools`), et `MAX_REFINE_ITERATIONS = 1`.
   Option : plafonner les tags finaux (`max_tags` → troncature post-hoc du positif).
7. **Interruption contrôlée (CONTRAT)** : texte figé unique pour tous les cas (tokens,
   caps, loop-breaker) : `« Rédige maintenant le JSON final, sans aucun nouvel appel d'outil. »`
   → À déclarer à l'agent training (exemples SFT dédiés).
8. **Contrôles LLM exposés** (CONTRATS §4) : `max_tokens` (num_predict par job),
   `seed`, `repeat_penalty` → dans `JobCreate` + transmis à `ChatOllama`/options.

## P1 — traces & analyse (CONTRATS §2-3-5)

9. **Migration trace v2** : ajouter `batch_idx` + `usage {tokens, duration_ms,
   done_reason}` + `error` à `drafts.jsonl` ; `batch_idx`/`draft_idx` + `tag` à
   `images.jsonl` ; `tokens`/`duration_ms` à `metrics.jsonl`. Conserver les champs v1
   (append-only, compat lecteurs).
10. **`scripts/check_traces.py`** : validation schéma + cohérence `job_id`/liaisons.
11. **États de job** : `queued → drafting → generating → done | failed | cancelled`,
    exposés dans `GET /jobs` et `GET /jobs/{id}` (source de l'indicateur d'étape UI).
12. **`POST /jobs/preview`** : rend le system + user exacts qui seront envoyés (sans
    appeler le LLM) — mêmes fonctions que le lancement réel (`build_draft_system` /
    `build_draft_user`), pour que l'UI affiche le vrai prompt.
13. **`GET /jobs/{id}/stats`** + **`GET /stats/theme?tag=…`** : stats de base sans
    whitelist (tokens, durée, tool_calls, tags moyens, statuts, erreurs, dédup batches
    calculée hors préfixe/suffixe — voir P2).
14. **MCP = UI** : outils `preview_job`, `get_job_stats`, `get_theme_stats`,
    `delete_image` — wrappers des endpoints, pas de réimplémentation.

## P1 — suppression fine (CONTRATS §4)

15. **`DELETE /jobs/{id}/images/{image_id}`** : supprime l'image (fichier) + sa ligne
    `images.jsonl` (+ option `?purge_draft=true` pour retirer aussi le draft lié).
    Réutiliser le mécanisme de réécriture de `TraceLogger._drop_job` mais au niveau
    ligne (`image_id`), pas job.

## P2 — anti-duplication multi-batch

16. Renforcer `prompts/history_hint.txt` : « Les prompts suivants ont déjà été produits :
    ... Rédige N prompts STRICTEMENT différents, sur des variations distinctes du thème ;
    ne réutilise pas les mêmes combinaisons de tags. » **L'historique montré au modèle
    doit EXCLURE le `visible_prefix` / `positive_suffix` (partie fixe)** — sinon le
    modèle risque de les retirer au 2e batch.
17. **Dédup approximative post-hoc** entre batches : Jaccard des ensembles de tags > 0.8
    vs batch précédent → régénérer (seed différent ou légère variation de température),
    max 2 tentatives. **Le Jaccard se calcule sur la partie VARIABLE du prompt
    uniquement** (`visible_prefix`, `positive_prefix`, `positive_suffix` retirés avant
    comparaison) — sinon le préfixe fixe gonfle artificiellement la similarité.

## P2 — nouveaux champs (problème 3)

18. **`forbidden_tags: list[str]`** : (a) bloc dans le message USER (« N'utilise JAMAIS
    ces tags : ... »), (b) filtre post-hoc dans la normalisation (retirer ces tags du
    positif s'ils apparaissent). Distinct du `negative`.
19. **`visible_prefix: str | None`** : préfixe inséré dans le message USER (« Commence
    chaque prompt par : ... »), distinct de `positive_prefix` (collé après coup,
    invisible au modèle). Versionner le template user. ⚠️ Exclu de la dédup/history
    (tâches 16-17) : il est fixe et doit être conservé dans tous les prompts.

## P3 — sampling & observabilité (à tester sur éval)

20. Tester `repeat_penalty=1.1` + `repeat_last_n=256` (options ChatOllama) — garder
    uniquement si aucune dégradation des tags (risque : pénaliser des tags répétés
    légitimes entre prompts).
21. Vérifier `num_ctx` suffisant (tools + history + glossaire) pour éviter des
    troncatures de contexte silencieuses.
22. Logger par job : tokens générés, nb de tool calls, durée, `done_reason`
    (alimente `usage` v2 + les stats).
23. Scénario de test : `num_predict` bas → vérifier que l'interruption fonctionne.
24. Mettre à jour `FINETUNING.md` / `TODO.md`.

## Contrats à figer AVANT la campagne v7 (à communiquer à l'agent training)

1. Défaut `forced_searches = 3` (datasets sélectionnés).
2. Texte exact du message d'interruption (tâche 7).
3. Template user final avec `forbidden_tags` (+ `visible_prefix` si retenu) — versionné
   dans `prompts/`. **Les exemples d'entraînement seront générés avec ce template exact.**
4. Format trace v2 (tâche 9) : les scénarios d'éval multi-batch/durée en dépendent.

## Références

- Mistral loop-breaker : https://docs.mistral.ai/studio/agents/examples/cookbooks/loop-breaker
- qwen-code per-turn tool-call cap : https://github.com/QwenLM/qwen-code/pull/5279
- Ollama `num_predict` / `done_reason` : https://docs.ollama.com/api/generate
- Ollama `repeat_penalty` / `repeat_last_n` : https://docs.ollama.com/modelfile
