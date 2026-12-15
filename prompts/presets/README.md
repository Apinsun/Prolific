# Presets de prompt

Un **preset** est un fichier texte qui remplace le system prompt par défaut
(`prompts/draft_system.txt`). Il permet de tester rapidement différentes
« personnalités » de rédaction sans toucher au code.

## Où les mettre

Déposez vos fichiers `.txt` (ou `.md`) dans l'un des **sous-dossiers** de
`prompts/presets/`, selon le type de prompt visé :

| Dossier | Affinité | Usage |
|---|---|---|
| `tags/` | tags danbooru | presets qui rédigent des lignes de tags (ex. `expert-danbooru`, `cascade`) |
| `prose/` | langage naturel | presets qui rédigent des descriptions en phrases |
| `both/` | les deux | presets pour modèles qui mélangent tags ET langage naturel (ex. `anima`) |
| `neutral/` | neutre | presets qui s'adaptent au style choisi (`$style_directive`) |

Le **nom du fichier** (sans extension) devient le nom du preset. L'UI regroupe le
dropdown « Prompt de base » par dossier et **met en premier** les presets pertinents
selon le « Type de prompt » choisi (tags → `tags/` d'abord, etc.).

> Les fichiers dont le nom commence par `_` ou `.` (et `README`) sont ignorés, ainsi
> que les fichiers posés directement à la racine de `presets/` (hors sous-dossier).

Presets fournis : `expert-danbooru`, `cascade`, `exploration`, `exploration2`,
`homme`, `paysage` (dans `tags/`) ; `generaliste`, `minimal` (dans `neutral/`).

### Exemple — ajouter un preset « langage naturel »

Créez `prompts/presets/prose/poetique.txt` :

```text
Tu es un rédacteur de prompts poétiques en langage naturel.

$style_directive

Pour chaque prompt : une phrase évocatrice, riche en sensations (lumière, matière,
ambiance), sans liste de mots-clés.

Réponds UNIQUEMENT au format JSON :
{"prompts": ["...", "..."], "orientations": ["carre", "paysage", ...]}
```

Il apparaîtra dans le dropdown sous le groupe « Langage naturel », placé en tête
quand le « Type de prompt » est « Langage naturel ».

## Comment ça marche

Le contenu du fichier est utilisé **tel quel** comme system prompt. Il peut :

- **utiliser des placeholders** remplacés au runtime :
  - `$style_directive` → la directive de style (tags/prose/hybrid, depuis `style_*.txt`)
  - `$datasets_hint`   → la mention des outils RAG (si un dataset est sélectionné)
  - `$random_hint`     → les termes aléatoires suggérés (si « mots aléatoires » est coché)
- **ou être 100 % autonome** : n'incluez aucun placeholder — le style, le RAG et les
  mots aléatoires n'auront alors **aucun effet**.

> Seuls ces trois placeholders sont reconnus ; un `$inconnu` est laissé tel quel.

---

## Exemple 1 — avec placeholders (`expert-danbooru.txt`)

```text
Tu es un expert en tags danbooru pour un générateur d'images.

$style_directive

$datasets_hint

$random_hint

Règles supplémentaires :
- Ordonne les tags du plus général au plus spécifique.
- Pas plus de 35 tags par prompt.

Réponds UNIQUEMENT au format JSON :
{"prompts": ["...", "..."], "orientations": ["carre", "paysage", ...]}
```

Ici le style choisi dans l'UI, les outils RAG et les mots aléatoires continuent de
s'appliquer (les placeholders sont remplacés).

---

## Exemple 2 — preset minimaliste (`minimal.txt`)

```text
Tu es un rédacteur de prompts minimalistes et percutants.

$style_directive

Pour chaque prompt : sujet, action, décor. Rien d'autre.

Réponds UNIQUEMENT au format JSON :
{"prompts": ["...", "..."], "orientations": ["carre", "paysage", ...]}
```

Le style choisi (tags/prose/hybrid) s'applique ; les datasets RAG et les mots
aléatoires n'ont **aucun effet** (pas de `$datasets_hint` ni `$random_hint`).
