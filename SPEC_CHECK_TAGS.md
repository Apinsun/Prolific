# SPEC — Vérification des tags (`check_tags`) côté harness

## Objectif

Réduire l'hallucination de tags **en améliorant les traces**, pas en filtrant en aval :
après le draft, vérifier chaque tag contre la whitelist, et si des tags n'existent pas,
renvoyer au modèle la liste + des suggestions RAG pour qu'il corrige. La séquence
« tag invalide → correction » est **conservée dans la conversation** (donc dans
`drafts.jsonl`) pour le finetune.

## Contrat de validité (source unique)

- Un tag est **valide** ssi `normalize_tag(tag) ∈ whitelist`.
- `normalize_tag` : minuscules + tout caractère non `[a-z0-9]` → `_` + trim des `_`
  (ex. `"Long Blonde Hair"` → `long_blonde_hair`, `"bow (weapon)"` → `bow_weapon`).
- La whitelist = **exactement** celle de l'éval finetune (`load_whitelist()` dans
  `~/Code/Finetune_Prolific`) :
  1. danbooru tagcomplete (~140k) + alias officiels (~52k) ;
  2. index nettoyé (~/Documents/dataset_nettoye.csv, 11k) ;
  3. datasets Prolific (`datasets/*.csv`) ;
  4. liste qualité/style/count (hardcodée : `QUALITY_STYLE_TAGS` dans Finetune_Prolific).

⚠️ **Cross-repo** : ne pas réimplémenter la liste. Le finetune a déjà exporté un
**`whitelist.txt` pré-normalisé** (un tag par ligne, **214 442 tags**) ici :
`~/Code/Prolific/data/whitelist.txt`. Le harness le charge une fois au démarrage
(dans un `set`). L'agent peut le déplacer, mais doit alors mettre à jour le chemin
ici ET dans le code.

## Suggestions (index sémantique de la whitelist)

- Source : **index sémantique de la whitelist** (`rag_whitelist`), pas les datasets RAG
  curés (trop incomplets) ni le wiki dump `danbooru` (noms de personnages).
- Build : `scripts/index_whitelist.py` → embarque `data/whitelist.txt` avec `bge-m3`
  dans une collection ChromaDB (les noms de personnages `_(source)` sont exclus).
  ~159k tags, ~16 min, à relancer après mise à jour de la whitelist.
- Recherche : `rag.search_whitelist(concept, top_k)` → les tags valides les plus proches
  sémantiquement (ex. `cybernetic` → `cyborg`/`cybernetic`, `dragon wings` → `dragon`).

## Découpage : `,` puis recherche sur le tag COMPLET (pas mot à mot)

1. **Niveau prompt → tags** : chaque prompt est découpé par `,` ; chaque morceau est un
   « tag » (1 à 4 mots) à vérifier contre la whitelist.
2. **Suggestions sur le tag complet** : un tag invalide est recherché **tel quel** (la
   phrase entière entre virgules) dans l'index whitelist — **PAS mot à mot**. Un mot
   isolé (`spread`, `cold`, `sharp`) ferait remonter des tags arbitraires voire NSFW
   (`pussy_spread`). Ex. `"sharp fangs"` → `fangs`, `"wings spread"` → `spread_wings`.
3. **Cas sans virgules** : si un morceau dépasse 4 mots (le modèle n'a pas mis de
   virgules), il est découpé en blocs de 4 mots max, puis chaque bloc est vérifié.

## Étape de vérification (option b) — dans `draft_prompts_agent`

1. Se déclenche **après** la boucle de refine, sur les prompts finaux.
2. **Uniquement si `style == "tags"`** ET flag `check_tags` actif (champ job + config,
   défaut `true`). Désactivé automatiquement pour `prose`/`hybrid` (langage naturel).
3. Extraire les tags de chaque prompt (split `,`), en **excluant les parties fixes**
   imposées par l'utilisateur (peuvent être volontairement hors-danbooru — triggers
   LoRA…) :
   - `visible_prefix` (début du prompt, vu par le modèle) ;
   - `positive_prefix` (tête, collé après coup, caché au modèle) ;
   - `positive_suffix` (queue, collé après coup, caché au modèle).
   Ces chaînes sont connues (paramètres du job) : les retirer par correspondance
   normalisée avant vérification. (Les `forbidden_tags` sont déjà filtrés en aval.)
4. Vérifier chaque terme (normalisé) contre la whitelist. Si **tous valides → stop,
   aucun appel LLM** (coût = lookup déterministe, quasi nul → un modèle à connaissance
   parfaite n'est pas ralenti).
5. Si des invalides → construire le message de correction (contrat ci-dessous) et
   **relancer le LLM SANS outils** pour qu'il renvoie le JSON corrigé. **Un seul round
   de correction** (pas de boucle), puis accepter et loguer.
6. La correction remplace les prompts ; elle ne re-déclenche **pas** le refine.

## Message de correction (CONTRAT figé — va dans les traces)

Format exact (le finetune s'alignera dessus). **Les suggestions sont automatiques et
NON impératives** : le modèle doit juger de leur pertinence, pas les recopier :

```
Certains tags n'existent pas dans la base danbooru : « <tag invalide> », …

Suggestions AUTOMATIQUES (approximatives — à toi de juger de leur pertinence) :
- « <tag invalide> » → <sugg1>, <sugg2>, <sugg3>
- …

Réponds UNIQUEMENT avec le JSON complet corrigé :
- remplace CHAQUE tag invalide par un tag valide et PERTINENT pour le thème ;
- tu peux utiliser une suggestion, l'adapter, ou choisir toi-même un tag valide plus approprié ;
- ne réutilise JAMAIS un tag invalide ;
- garde tous les tags valides inchangés, même nombre de prompts, même ordre.
```

## Traces

- Le message de correction + la réponse corrigée sont **ajoutés à la conversation**
  (donc présents dans `drafts.jsonl`) — rien à inventer côté finetune.
- Cette vérification ne compte **pas** dans `forced_searches` (correction ≠ recherche).

## Critères d'acceptation

- Sur les drafts de `prolific_draft_9bad2_2ep` : la vérification tourne, ne ralentit pas
  les prompts déjà valides, et corrige les invalides en **1 round**.
- Les préfixes/suffixes imposés (`visible_prefix`, `positive_prefix`, `positive_suffix`)
  ne sont **jamais** signalés comme invalides.
- Un job `prose`/`hybrid` ne déclenche **pas** la vérification.
- `check_tags=false` désactive tout.
- La conversation des traces contient bien la correction (visible dans `drafts.jsonl`).

## Points d'attention

- Utiliser la **même `normalize_tag`** que l'éval (sinon faux invalides).
- Dédoublonner les tags invalides avant de construire le message.
- Un alias (ex. `girl`) est déjà dans la whitelist → valide → pas de correction inutile.
- Perf : la whitelist doit être un `set` en mémoire, chargé une seule fois.

## Réflexions & limites (v1)

- **Leçon Goodhart (v1 → v2)** : la première version découpait le tag invalide mot à
  mot et cherchait chaque mot isolé. Résultat : métrique d'hallucination à 0 %… mais en
  remplaçant de bons tags par des tags valides-mais-faux (`sharp fangs` → `sharp_focus`,
  `wings spread` → `pussy_spread` — fuite NSFW sur thème SFW). On optimisait l'appartenance
  à la whitelist, pas la justesse sémantique. **Correctif** : recherche sur le tag
  complet (la phrase entre virgules), jamais sur un mot isolé.
- Les suggestions sont toujours des tags **valides**, mais la recherche sémantique peut
  encore remonter des tags rares/étranges (`cluttered_composition`, `female_warrior_disgaea`…)
  — certains noms de personnages/classe sont stockés sans `_(source)` dans la whitelist
  et échappent au filtre d'index. Le modèle les ignore généralement. Pistes si besoin :
  exclure les tags ultra-rares, filtrer plus agressivement, réduire `top_k`.
- `female` → l'index whitelist renvoie `female` (mot exact) plutôt que `1girl` (tag de
  compte). Les deux sont valides ; le modèle combine suggestions + sa propre connaissance
  (il produit souvent `1girl` de lui-même). Pas de table d'alias codée en dur (retirée
  au profit de l'index sémantique).
- Repli sans index : si `rag_whitelist` n'est pas bâti, `_suggest_tags` renvoie le tag
  s'il est déjà valide tel quel ; sinon le message liste les tags invalides sans
  suggestions (le modèle corrige avec sa propre connaissance).
