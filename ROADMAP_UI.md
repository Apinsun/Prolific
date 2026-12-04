# ROADMAP UI — page config, étapes, stats & suppression fine

Feuille de route pour l'agent qui améliore l'UI de Prolific (`static/`, servie par
FastAPI). Les interfaces sont définies dans **`CONTRATS.md`** (à lire d'abord) ; le côté
backend dans `ROADMAP_HARNESS.md`.

## Règles

- **L'UI ne fait qu'afficher** : toute donnée vient des endpoints backend (aucune
  logique métier dupliquée, aucun accès direct aux fichiers de traces).
- **MCP = UI** : si une action doit exister côté MCP, elle passe par le même endpoint —
  signalez au backend ce dont vous avez besoin (cf. CONTRATS §4).
- Le préview des messages vient de `POST /jobs/preview` (backend rend le vrai
  system + user ; l'UI n'imite pas les templates).

## P0 — suivi d'un job en cours

1. **Indicateur d'étape** : afficher l'état du job (`queued → drafting → generating →
   done | failed | cancelled`, CONTRATS §4) dans la liste ET dans la vue job — bouton
   style « Rédaction… » puis « Génération d'images… ». Dépendance : backend tâche 11
   (états de job). En attendant, dériver un équivalent depuis les données existantes si
   possible (interdiction : pas de fake state en dur).
2. **Mise en valeur du job visionné** : dans la liste, surligner la ligne du job
   actuellement ouvert (état local UI, pas besoin de backend).

## P1 — page dédiée à la configuration d'un job

3. **Page config** (remplace le formulaire actuel dispersé) : toutes les options de
   `JobCreate` (CONTRATS §4), organisées par sections :
   - Thème & contenu (theme, style, n, batch, min_words, orientation) ;
   - Modèle & RAG (model, datasets, forced_searches, random_tags, preset) ;
   - **Contrôles LLM** (max_tokens, temperature, seed, repeat_penalty — backend tâche 8) ;
   - **Dédup Jaccard** (jaccard_enabled, jaccard_threshold, max_regenerations —
     surcharge par job de la config globale `dedup`, backend tâche 17) ;
   - Avancé (visible_prefix, forbidden_tags, positive_suffix, negative, test_mode…).
4. **Aperçu du prompt + thème envoyé au LLM** : zone « preview » qui appelle
   `POST /jobs/preview` et affiche le system + user exacts (avec rafraîchissement à
   chaque changement de champ). Dépendance : backend tâche 12.

## P2 — stats & graphiques (CONTRATS §3-5)

5. **Vue stats d'un job** : `GET /jobs/{id}/stats` → cartes (tokens, durée, tool_calls,
   tags moyens, statuts, erreurs) + dédup entre batches (Jaccard hors préfixe/suffixe).
6. **Vue stats par thème/modèle** : `GET /stats/theme?tag=…` → graphiques (histogrammes
   tags/thème, courbes durée/tokens par job, taux d'erreur). **Adapter les graphiques au
   type de trace** (drafts vs images) **et au tag** (stats profondes uniquement si
   `eval:` — sinon les masquer, CONTRATS §3). Dépendance : backend tâche 13.
7. **Suppression fine** dans la vue job : bouton par image (corbeille) →
   `DELETE /jobs/{id}/images/{image_id}` + option « purger aussi le draft lié ».
   Dépendance : backend tâche 15.

## P3 — confort

8. Badges de tag (`eval:…`, `campaign:…`, `prod`) dans les listes (source : `tag` des
   traces / API).
9. États d'erreur visibles : job failed → message + lien vers `GET /jobs/{id}/messages`
   (conversation exacte) pour debug.

## Dépendances backend (ordre de déblocage)

| Tâche UI | Attend |
|---|---|
| 1 (étapes) | backend tâche 11 |
| 4 (preview) | backend tâche 12 |
| 5-6 (stats) | backend tâche 13 |
| 7 (suppression fine) | backend tâche 15 |
| 3 (contrôles LLM) | backend tâche 8 |
| 3 (dédup Jaccard) | backend tâche 17 |
