# Ajouter un dataset

Un **dataset** est un fichier CSV qui liste des termes avec leur définition. Il aide le
LLM à employer les bons mots : tags danbooru, vocabulaire technique, noms de vêtements,
angles de caméra, etc.

## Format du CSV

Colonnes (dans n'importe quel ordre) :

| Colonne | Requis | Description |
|---------|--------|-------------|
| `term` (ou `tag`) | oui | le terme exact, ex. `corset`, `goggles` |
| `definition` (ou `description`) | oui | une courte définition |
| `category` | non | une ou plusieurs catégories, séparées par `\|` ou `;` ; hiérarchie via `>` (spécifique → général) |

Exemple (`datasets/vetements.csv`) :

```csv
term,definition,category
kimono,longue robe traditionnelle japonaise,vêtement|traditionnel
obi,large ceinture portée avec le kimono,vêtement;accessoire
goggles,lunettes de protection,accessoire
```

Un terme peut donc appartenir à **plusieurs catégories** (`vêtement|traditionnel`).
Il apparaîtra dans les recherches filtrées de chacune, et les tirages aléatoires
(`random_term`) le renverront une seule fois.

### Hiérarchie (`>`)

Le séparateur `>` décrit une hiérarchie, du **spécifique vers le général** :

```csv
term,definition,category
oeil,organe de la vision,oeil>tête>corps
sourcil,poils au-dessus de l'oeil,sourcil>tête>corps
mâchoire,os de la partie basse du visage,mâchoire>tête>corps
```

`oeil>tête>corps` signifie « oeil appartient à tête, qui appartient à corps ». Le terme
est alors rattaché à **chaque niveau** (`oeil`, `tête`, `corps`) :

- `search_terms(category="tête")` remonte `oeil`, `sourcil`, `mâchoire` (les descendants) ;
- `search_terms(category="corps")` remonte tous les descendants de `corps` ;
- `search_terms(category="oeil")` remonte uniquement `oeil`.

On peut combiner hiérarchie et multi-catégories : `oeil>tête>corps|regard`.

## Étapes

1. Déposez le fichier `.csv` dans le dossier `datasets/`.
2. Indexez-le :
   ```bash
   ./scripts/index_datasets.sh
   ```
3. Le dataset apparaît dans l'UI (cases à cocher « Datasets RAG »).

## Remarques

- Le **nom du dataset** = le nom du fichier sans l'extension
  (`vetements.csv` → `vetements`).
- Après avoir **modifié** un CSV, relancez le script pour réindexer.
- Privilégiez des définitions courtes (1 à 2 phrases) : ce sont elles qui sont utilisées
  pour la recherche de similarité.
- La colonne `category` alimente les outils RAG (`list_categories`,
  `search_terms(category=…)`, `random_term(category=…)`).
  `list_categories` renvoie un **arbre** (général → spécifique) quand `>` est utilisé ;
  chaque clé de l'arbre est une catégorie valide pour filtrer.
