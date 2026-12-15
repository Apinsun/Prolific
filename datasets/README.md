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

1. Déposez le fichier `.csv` dans le dossier `datasets/` (ou dans un **sous-dossier**,
   ex. `datasets/danbooru_organised/attire/eyewear.csv`).
2. Indexez-le (l'indexation est **récursive**) :
   ```bash
   ./scripts/index_datasets.sh
   ```
3. Le dataset apparaît dans l'UI (arbre « Datasets RAG ») et dans le MCP.

### Sous-dossiers (organisation en arborescence)

Les CSV peuvent être rangés dans des sous-dossiers. L'**id de dataset** devient alors
son **chemin relatif** sans extension :

```
datasets/danbooru_organised/attire/eyewear.csv  →  danbooru_organised/attire/eyewear
```

- L'UI affiche un **arbre dépliable** : cocher un dossier = cocher tous ses CSV
  enfants ; on peut le déplier pour décocher certains CSV à la main.
- Le MCP (`list_datasets`) renvoie le même arbre ; `search_terms(dataset=…)` accepte
  soit un **fichier** (un CSV), soit un **dossier** (tous ses CSV enfants).

### Affinité de style (`datasets/manifest.json`)

Chaque dataset peut être rattaché à un type de prompt (`tags`, `prose`, `both` ou
`neutral`), pour que l'UI **mette en avant** les datasets pertinents selon le
« Type de prompt » choisi. Défaut : `neutral`.

`datasets/manifest.json` :

```json
{
  "danbooru": "tags",
  "danbooru_organised": "tags"
}
```

- Une **clé** peut être un id exact (`"danbooru"`) ou un **préfixe de dossier**
  (`"danbooru_organised"` → tous les `danbooru_organised/...`).
- Une **valeur** ∈ `tags` | `prose` | `both` | `neutral`.
- La correspondance la **plus longue** gagne (un dataset précis prime sur son dossier).

Exemple — marquer un futur dataset de descriptions en langage naturel :

```json
{
  "danbooru": "tags",
  "danbooru_organised": "tags",
  "ambiances": "prose"
}
```

Le dataset `ambiances` portera le badge « prose » et sera placé en tête quand le
« Type de prompt » est « Langage naturel ». Pas besoin de réindexer : le manifest
est lu à la volée.

## Remarques

- Le **nom du dataset** = le chemin relatif sans l'extension
  (`vetements.csv` → `vetements`, `attire/eyewear.csv` → `attire/eyewear`).
- Après avoir **modifié** un CSV, relancez le script pour réindexer.
- Privilégiez des définitions courtes (1 à 2 phrases) : ce sont elles qui sont utilisées
  pour la recherche de similarité.
- La colonne `category` alimente les outils RAG (`list_categories`,
  `search_terms(category=…)`, `random_term(category=…)`).
  `list_categories` renvoie un **arbre limité en profondeur** (`max_depth`, défaut 2),
  chaque nœud portant `is_tag` (True = aussi un tag danbooru valide) ; tout `name`
  reste une catégorie valide pour filtrer.
