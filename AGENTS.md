# AGENTS.md — conventions de travail pour les agents IA (Prolific)

À lire en début de session.

## Règle d'or : les contrats

- **`CONTRATS.md` (racine) est la source de vérité unique** entre les 3 entités
  (backend, UI, fine-tuning). Toute évolution de format de trace, d'API ou de
  taxonomie des tags passe par ce fichier **AVANT** l'implémentation (+ maj du
  changelog §6).
- **Règle MCP = UI** : les outils MCP enveloppent les MÊMES endpoints backend que
  l'UI consomme. Aucune logique métier dupliquée — une seule source de vérité.
- Roadmaps : `ROADMAP_HARNESS.md` (backend), `ROADMAP_UI.md` (UI).
- Le fine-tuning vit dans `~/Code/Finetune_Prolific/` (docs `AGENTS.md`,
  `docs/ROADMAP_TRAINING.md`) : il lit nos traces **en lecture seule**.

## Traces (ne jamais casser)

- `traces/` : `drafts.jsonl` (lots de drafts), `images.jsonl` (images),
  `metrics.jsonl` (métriques de base). Sous-répertoires isolés : `test/`
  (test_mode) et `eval/` (draft_only).
- **Append-only** : on n'édite jamais une ligne existante ; la suppression passe
  uniquement par les endpoints dédiés (job, bientôt image).
- **Ne jamais polluer `traces/` de prod** avec des tests : toute éval/campagne du
  finetune passe par test_mode/draft_only et des tags explicites (`eval:…`,
  `campaign:…`).
- Format v2 (CONTRATS.md §2) à implémenter en **gardant les champs v1** :
  `batch_idx` + `usage {tokens, duration_ms, done_reason}` + `error` (drafts) ;
  `batch_idx`/`draft_idx` + `tag` (images).

## Modèle & prompts (règles d'alignement finetune)

- Modèles fine-tunés : température **0.3** (Modelfile) ; `RENDERER qwen3.5` +
  `PARSER qwen3.5` **obligatoires** (sinon tool calling cassé).
- Les templates vivent dans `prompts/*.txt`. **Toute évolution du template
  user/system doit être versionnée et communiquée au finetune** : ses exemples SFT
  sont générés avec le MÊME template que l'inférence.
- Garde-fous anti-boucle à ne jamais retirer : `num_predict` (~4-6k), cap 8 tool
  calls/réponse + 24/job, message d'interruption figé (cf. `ROADMAP_HARNESS.md`).

## Méthode de travail

- Committer souvent, messages clairs, périmètre cohérent.
- Gros changement de format/API : **d'abord `CONTRATS.md`, ensuite le code**, puis
  mise à jour des roadmaps concernées.
- Deux agents simultanés dans ce repo = risque de conflits git. **Ordre recommandé :
  backend d'abord (il produit les contrats), puis UI** (qui consomme les endpoints).
  Si parallélisme quand même : backend → `src/`, UI → `static/`, jamais les mêmes
  fichiers.
- Docs du repo : `ARCHITECTURE.md` (architecture), `FINETUNING.md` (guide
  fine-tuning), `TODO.md` (pistes), `RAPPORT.md`.
