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

## Suggestions RAG

- Pour un tag invalide, appeler `search_terms(tag, top_k=3)` (le RAG existant) →
  renvoyer les **3 termes** (pas les définitions).
- Granularité : **découper le prompt par `,` et vérifier chaque terme** (décision
  validée). La décomposition d'une phrase (`"long blonde hair"`) est couverte par les
  suggestions RAG — ne PAS faire de découpage mot-à-mot supplémentaire.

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

Format exact (le finetune s'alignera dessus) :

```
Certains tags n'existent pas dans la base danbooru. Remplace-les par des tags valides :
- « <tag invalide> » → <sugg1>, <sugg2>, <sugg3>
- ...
Réponds UNIQUEMENT avec le JSON complet corrigé : garde tous les tags valides inchangés,
remplace uniquement les tags invalides, même nombre de prompts, même ordre.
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
