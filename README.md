# Prolific

Générez des images **en masse** avec un LLM + ComfyUI. Vous décrivez un thème,
Prolific rédige les prompts, les enrichit (recherche de vrais tags), et lance les
générations tout seul — en gérant la mémoire GPU (VRAM) et en suivant un objectif
(nombre d'images ou durée).

## Prérequis

- **ComfyUI** lancé (sur `http://127.0.0.1:8188` par défaut)
- **Ollama** lancé (sur `http://localhost:11434` par défaut), avec au moins un modèle
- Un **workflow ComfyUI** exporté (voir ci-dessous)

## Installation

```bash
./scripts/install.sh
```

## Démarrage

```bash
./scripts/start.sh
```

Puis ouvrez **http://127.0.0.1:8000** dans votre navigateur. Pour arrêter :
`./scripts/stop.sh`.

## Préparer un workflow

1. Dans ComfyUI, construisez votre workflow, puis **Workflow → Export (API)**.
2. Placez le fichier `.json` dans le dossier `workflows/`.
3. Déclarez-le dans `workflows/manifest.json` (copiez `workflows/manifest.example.json`).
   Indiquez : le fichier, les résolutions par format, et les **slots** (où écrire le
   prompt positif, le négatif, la largeur, la hauteur, les seeds).

## Lancer une génération

Remplissez le formulaire de l'UI :

| Champ | Rôle |
|-------|------|
| Thème / prompt | ce que vous voulez générer |
| Workflow / Modèle | à choisir dans les listes |
| Objectif | nombre de prompts, ou durée en minutes |
| Dimensions | carré / paysage / portrait / aléatoire, ou **Auto** (le modèle choisit) |
| Type de prompt | tags (danbooru) / langage naturel / les deux |
| Prompt de base (preset) | system prompt alternatif (voir `prompts/presets/`, ex. `cascade`) |
| Datasets RAG | cochez pour aider le LLM à trouver de vrais termes |
| Datasets pour l'aléatoire | où piocher les termes aléatoires (séparé de la recherche ; vide = recherche) |
| Mots aléatoires (RAG) | automatique : actif dès qu'au moins un dataset est coché (recherche ou aléatoire) |
| Suffixe positif / négatif | texte concaténé au prompt |
| Préfixe positif | texte concaténé au **DÉBUT** du prompt (ex. trigger de LoRA, répété volontairement si besoin) |
| Batch | **vrai batching** : N images générées en parallèle par prompt (1 envoi ComfyUI = N latents) |
| Longueur min | force le LLM à enrichir les prompts trop courts |
| Taille du lot de rédaction | découpe la rédaction en N prompts par appel LLM (vide = tout en un appel) |
| Recherches forcées | impose au LLM N recherches RAG avant de rédiger (par chunk) |
| Sous-dossier de sortie | redirige les images dans un sous-dossier de l'output ComfyUI (ex. `batch-prolificN1`) |
| Température | laissez vide = défaut du modèle, sinon réglez la créativité |
| Tracer (dataset fine-tuning) | décochez pour ne pas écrire les traces de ce job |
| Mode test | traces + métriques séparées dans `traces/test/` |

Le panneau de droite affiche la progression et les miniatures. Cliquez sur une image
pour l'agrandir : naviguez aux **flèches du clavier** (← →) ou aux boutons ‹ ›,
**Échap** pour fermer. Chaque job peut être **arrêté** (mis en pause, reprenable),
**retiré des traces**, **supprimé** (garde les traces) ou **purgé** (job + images +
traces). Les boutons **« Tout en pause » / « Tout reprendre »** gèlent ou relancent
toute la file (utile pour libérer la machine).

## Ajouter un dataset (tags / vocabulaire)

Voir [datasets/README.md](datasets/README.md). En résumé : déposez un CSV
(`term, definition, category`) dans `datasets/`, puis lancez `./scripts/index_datasets.sh`.

## Astuces de prompt

Des consignes prêtes à copier-coller (diversité, éviter les tags hors-sujet, cadrages,
rendu…) : voir [prompts/snippets.md](prompts/snippets.md).

## Piloter Prolific via MCP (ex. avec pi)

Prolific expose un serveur MCP sur `http://127.0.0.1:8000/mcp` (une fois
`./scripts/start.sh` lancé).

Avec **pi** (recommandé : `deferred`, les outils n'entrent dans le contexte qu'à la
demande) :

```bash
pi mcp add prolific --url http://127.0.0.1:8000/mcp --exposure deferred \
  --description "Génération d'images en masse via LLM + ComfyUI"
pi mcp list   # vérifier la connexion et lister les outils
```

Puis, dans une session pi, les outils (préfixés `mcp__prolific__`) sont disponibles :

- **lancement/suivi** : `create_job`, `get_job`, `list_jobs`, `stop_job`, `resume_job`,
  `preview_job` ;
- **suppression** : `delete_traces`, `delete_job`, `purge_job`, `delete_image` ;
- **stats/analyse** : `get_job_stats`, `get_job_messages`, `get_theme_stats` ;
- **RAG** : `list_datasets`, `list_categories`, `search_terms`, `random_term` ;
- **divers** : `list_workflows`, `model_temperature`.

Avec `deferred`, dites par exemple « cherche l'outil `create_job` de prolific, puis
génère 5 images de femmes fatales steampunk avec le workflow test-dollamor ».

> **Exposure** : `deferred` (défaut ici) = le serveur est listé mais les outils ne
> sont chargés dans le contexte qu'après une recherche d'outils — idéal pour un usage
> ponctuel, sans polluer la session. `direct` = les 19 outils sont déclarés en
> permanence (pratique si vous pilotez Prolific très souvent). `codemode` = pas
> déclarés au modèle, accessibles uniquement via des scripts codemode. Pour un serveur
> propre à un projet, ajoutez `--local` (écrit `.pi/mcp.json`).

## Où sont les choses

- **Images** : dans le dossier de sortie de ComfyUI (`ComfyUI/output`), éventuellement
  dans un sous-dossier si vous renseignez « Sous-dossier de sortie » (ex. `batch-prolificN1`).
- **Traces** (pour un futur fine-tuning) : dossier `traces/`, supprimables par job.
  Voir [FINETUNING.md](FINETUNING.md) pour le guide du projet de fine-tuning.
- **Logs** : console (ou fichier si `logging.file` est renseigné dans `config.yaml`).
- **Données locales** : `prolific.sqlite` (jobs, images, calibration).

## Dépannage rapide

- « Workflow inconnu » → vérifiez `workflows/manifest.json`.
- « ComfyUI injoignable » → lancez ComfyUI et vérifiez l'URL dans `config.yaml`.
- Un job semble bloqué → relancez le service : les jobs `running` repassent en `paused`
  (reprise possible), les `queued` sont conservés (« Tout reprendre » pour les relancer).
- Le RAG ne répond pas → lancez `ollama pull bge-m3` puis `./scripts/index_datasets.sh`.

> Documentation technique (architecture, graphes) : voir [ARCHITECTURE.md](ARCHITECTURE.md).
