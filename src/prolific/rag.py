"""RAG : indexation de datasets CSV en ChromaDB + recherche de termes.

Un dataset = un CSV (`term, definition, category`, catégorie optionnelle) indexé dans
sa propre collection ChromaDB `rag_<nom>`. Embeddings via Ollama (`/api/embed`).
"""

from __future__ import annotations

import csv
import json
import logging
import random
import re
from pathlib import Path
from typing import Any

import chromadb

from prolific.clients.ollama import OllamaClient
from prolific.tagcheck import get_tag_checker

logger = logging.getLogger(__name__)


class RagError(Exception):
    """Erreur liée au RAG (CSV invalide, embedding en échec…)."""


def _clean(value: Any) -> str:
    return str(value or "").strip()


def load_dataset_manifest(datasets_dir: Path) -> dict[str, str]:
    """Charge `datasets/manifest.json` (id ou préfixe → style : tags/prose/neutral/both)."""
    path = Path(datasets_dir) / "manifest.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items()}


class RagIndex:
    def __init__(self, chroma_dir: Path, ollama: OllamaClient, embed_model: str) -> None:
        self.ollama = ollama
        self.embed_model = embed_model
        self.client = chromadb.PersistentClient(path=str(chroma_dir))

    @staticmethod
    def _encode_dataset_id(dataset: str) -> str:
        """Encode un id de dataset (chemin relatif avec `/`) en nom ChromaDB valide."""
        return dataset.replace("/", "__")

    @staticmethod
    def _decode_dataset_id(name: str) -> str:
        return name.replace("__", "/")

    @staticmethod
    def _collection_name(dataset: str) -> str:
        return f"rag_{RagIndex._encode_dataset_id(dataset)}"

    # ── indexation ──────────────────────────────────────────────────────
    def index_csv(
        self,
        csv_path: Path,
        dataset: str | None = None,
        *,
        batch_size: int = 50,
    ) -> int:
        """Indexe un CSV. Retourne le nombre d'entrées. Ré-écrase la collection."""
        dataset = dataset or csv_path.stem
        terms, definitions, categories, category_paths = self._load_csv(csv_path)

        if not terms:
            raise RagError(f"CSV vide ou colonnes invalides : {csv_path}")

        name = self._collection_name(dataset)
        self._drop_collection(name)
        # chemins distincts (spécifique → général, joints par '>') pour l'arbre
        distinct_paths = sorted({">".join(p) for paths in category_paths for p in paths})
        collection = self.client.create_collection(
            name=name,
            metadata={
                "hnsw:space": "cosine",
                "categories": json.dumps(distinct_paths),
            },
        )

        for i in range(0, len(terms), batch_size):
            batch_terms = terms[i : i + batch_size]
            batch_defs = definitions[i : i + batch_size]
            batch_cats = categories[i : i + batch_size]
            texts = [f"{t}: {d}" for t, d in zip(batch_terms, batch_defs)]
            embeddings = self.ollama.embed(self.embed_model, texts)
            metadatas = []
            for t, c in zip(batch_terms, batch_cats):
                meta: dict[str, Any] = {"term": t, "dataset": dataset}
                if c:
                    meta["category"] = c
                metadatas.append(meta)
            collection.add(
                ids=[f"{dataset}_{j}" for j in range(i, i + len(batch_terms))],
                embeddings=embeddings,
                documents=batch_defs,
                metadatas=metadatas,
            )

        return len(terms)

    def index_all(self, datasets_dir: Path) -> list[str]:
        """Indexe tous les CSV (récursif). Retourne les ids de datasets indexés.

        L'id d'un dataset = son chemin relatif à `datasets_dir`, sans extension,
        avec `/` (ex. `danbooru_organised/attire/accessories`).
        """
        indexed: list[str] = []
        for csv_path in sorted(datasets_dir.rglob("*.csv")):
            rel = csv_path.relative_to(datasets_dir)
            dataset_id = str(rel.with_suffix("")).replace("\\", "/")
            self.index_csv(csv_path, dataset=dataset_id)
            indexed.append(dataset_id)
        return indexed

    # ── recherche ───────────────────────────────────────────────────────
    def search(
        self,
        concept: str,
        datasets: list[str] | None = None,
        *,
        top_k: int = 10,
        threshold: float = 0.3,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        """Recherche un concept (optionnellement filtré par catégorie).

        Si la catégorie ne donne rien (ex. un nom de dataset passé au lieu d'une vraie
        catégorie), on replie sur une recherche sans filtre pour ne pas renvoyer vide.
        """
        query_embedding = self.ollama.embed(self.embed_model, [concept])[0]

        if datasets is None:
            datasets = self.list_datasets()
        else:
            datasets = self._expand_datasets(datasets)

        def run(filter_category: str | None) -> list[dict[str, Any]]:
            results: list[dict[str, Any]] = []
            for dataset in datasets:
                try:
                    collection = self.client.get_collection(self._collection_name(dataset))
                except Exception:
                    continue  # dataset non indexé : on l'ignore
                kwargs: dict[str, Any] = {}
                if filter_category:
                    kwargs["where"] = {"category": {"$contains": filter_category}}
                hit = collection.query(
                    query_embeddings=[query_embedding],
                    n_results=min(top_k * 2, 100),
                    include=["documents", "metadatas", "distances"],
                    **kwargs,
                )
                for i in range(len(hit["ids"][0])):
                    meta = hit["metadatas"][0][i]
                    similarity = 1.0 - hit["distances"][0][i]
                    if similarity >= threshold:
                        results.append(
                            {
                                "term": meta.get("term", ""),
                                "definition": hit["documents"][0][i],
                                "category": meta.get("category") or None,
                                "dataset": dataset,
                                "similarity": round(similarity, 4),
                            }
                        )
            results.sort(key=lambda r: r["similarity"], reverse=True)
            return results[:top_k]

        results = run(category)
        if not results and category:
            logger.info("catégorie %r sans résultat — repli sans filtre", category)
            results = run(None)
        return results

    def index_whitelist(self, path: Path, *, batch_size: int = 256) -> int:
        """Indexe la whitelist (un tag pré-normalisé par ligne) dans `rag_whitelist`.

        Exclut les noms de personnages (`_(source)`) pour garder un index de
        suggestions propre (la validité, elle, utilise la whitelist entière).
        """
        tags = [
            line.strip() for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and "_(" not in line and len(line.strip()) >= 2
        ]
        name = "rag_whitelist"
        self._drop_collection(name)
        collection = self.client.create_collection(
            name=name, metadata={"hnsw:space": "cosine"}
        )
        for i in range(0, len(tags), batch_size):
            batch = tags[i : i + batch_size]
            embeddings = self.ollama.embed(self.embed_model, batch)
            collection.add(
                ids=[f"w_{j}" for j in range(i, i + len(batch))],
                embeddings=embeddings,
                documents=batch,
                metadatas=[{"term": t} for t in batch],
            )
        return len(tags)

    def search_whitelist(self, concept: str, *, top_k: int = 5) -> list[str]:
        """Recherche sémantique dans la whitelist indexée (termes uniquement)."""
        query_embedding = self.ollama.embed(self.embed_model, [concept])[0]
        try:
            collection = self.client.get_collection("rag_whitelist")
        except Exception:
            return []
        hit = collection.query(
            query_embeddings=[query_embedding],
            n_results=top_k,
            include=["metadatas"],
        )
        return [m["term"] for m in hit["metadatas"][0]]

    # ── utilitaires ─────────────────────────────────────────────────────
    def list_datasets(self) -> list[str]:
        """Ids des datasets indexés (chemins relatifs avec `/`)."""
        prefix = "rag_"
        return sorted(
            RagIndex._decode_dataset_id(c.name[len(prefix) :])
            for c in self.client.list_collections()
            if c.name.startswith(prefix) and c.name != "rag_whitelist"
        )

    def _expand_datasets(self, datasets: list[str]) -> list[str]:
        """Remplace les ids de dossier par leurs datasets enfants (préfixe + `/`).

        Un id de dossier (`danbooru_organised/attire`) devient tous ses CSV enfants ;
        un id de fichier est conservé tel quel.
        """
        all_ids = self.list_datasets()
        expanded: list[str] = []
        for d in datasets:
            if d in all_ids:
                expanded.append(d)
            else:
                children = [x for x in all_ids if x.startswith(d + "/")]
                expanded.extend(children or [d])
        seen: set[str] = set()
        out: list[str] = []
        for d in expanded:
            if d not in seen:
                seen.add(d)
                out.append(d)
        return out

    def dataset_tree(self, styles: dict[str, str] | None = None) -> list[dict[str, Any]]:
        """Arbre des datasets (dossiers → fichiers) pour l'UI et le MCP.

        Retourne une liste de nœuds : {name, id, type, style, children?}.
        `styles` (id ou préfixe → tags/prose/neutral/both) ajoute l'affinité de style ;
        défaut `neutral`. Un dossier hérite du style le plus précis qui matche son id.
        """
        styles = styles or {}
        ids = self.list_datasets()
        root: dict[str, Any] = {}
        for ds in ids:
            parts = ds.split("/")
            node = root
            for i, part in enumerate(parts):
                if i == len(parts) - 1:
                    node.setdefault(part, None)  # feuille (fichier)
                else:
                    child = node.get(part)
                    if not isinstance(child, dict):
                        child = {}
                        node[part] = child
                    node = child

        def style_for(node_id: str) -> str:
            best_key = ""
            best_style = "neutral"
            for key, val in styles.items():
                if (node_id == key or node_id.startswith(key + "/")) and len(key) > len(best_key):
                    best_key, best_style = key, val
            return best_style

        def to_list(node: dict[str, Any], prefix: str) -> list[dict[str, Any]]:
            out: list[dict[str, Any]] = []
            for name in sorted(node):
                val = node[name]
                node_id = f"{prefix}/{name}" if prefix else name
                if isinstance(val, dict):
                    out.append(
                        {
                            "name": name,
                            "id": node_id,
                            "type": "dir",
                            "style": style_for(node_id),
                            "children": to_list(val, node_id),
                        }
                    )
                else:
                    out.append(
                        {
                            "name": name,
                            "id": node_id,
                            "type": "file",
                            "style": style_for(node_id),
                        }
                    )
            return out

        return to_list(root, "")

    def list_categories(
        self,
        datasets: list[str] | None = None,
        path: str | None = None,
        max_depth: int = 2,
    ) -> list[dict[str, Any]]:
        """Catégories des datasets (tous si None), en arbre limité à `max_depth`.

        Args:
            datasets: ids de datasets/dossiers (ou un seul, en string) ; None = tous.
            path: chemin `général > spécifique` (ex. ``attire > headwear``) pour zoomer
                sur une branche. None = racine.
            max_depth: profondeur max affichée depuis la racine (ou depuis `path`).

        Chaque nœud = {name, is_tag, children? | tags? | has_more?} :
        - `is_tag` : le nom est aussi un tag danbooru valide (sinon simple catégorie) ;
        - `tags` : tags directement sous ce nœud (quand on atteint `max_depth`) ;
        - `has_more` : des sous-catégories existent au-delà de `max_depth`.
        Toute clé (à toute profondeur) reste une catégorie valide pour
        `search_terms(category=…)` (les descendants sont inclus).
        """
        datasets = self._normalize_datasets(datasets)
        if datasets is None:
            datasets = self.list_datasets()
        else:
            datasets = self._expand_datasets(datasets)
        paths: list[list[str]] = []
        for dataset in datasets:
            try:
                collection = self.client.get_collection(self._collection_name(dataset))
            except Exception:
                continue
            metadata = getattr(collection, "metadata", None) or {}
            raw = metadata.get("categories") or "[]"
            try:
                for p in json.loads(raw):
                    levels = [lv for lv in str(p).split(">") if lv]
                    if levels and levels not in paths:
                        paths.append(levels)
            except (json.JSONDecodeError, TypeError):
                pass
        tree = self._build_category_tree(paths)
        tree = self._collapse_single_child_chains(tree)
        if path:
            tree = self._navigate_tree(tree, path)
        return self._flatten_category_tree(tree, max_depth)

    @staticmethod
    def _normalize_datasets(
        datasets: list[str] | str | None,
    ) -> list[str] | None:
        """Coerce `datasets` en liste (ou None), pour tolérer une string seule."""
        if datasets is None:
            return None
        if isinstance(datasets, str):
            return [datasets]
        return datasets

    @staticmethod
    def _navigate_tree(tree: dict, path: str) -> dict:
        """Descend dans `tree` le long de `path` (``a > b > c``) ; retourne le sous-arbre."""
        levels = [lv.strip() for lv in path.split(">") if lv.strip()]
        if not levels:
            return tree
        node: Any = tree
        for level in levels:
            if not isinstance(node, dict) or level not in node:
                return {}
            node = node[level]
        # Ré-encapsule le nœud cible pour que son nom apparaisse en racine.
        return {levels[-1]: node}

    @staticmethod
    def _collapse_single_child_chains(tree: dict) -> dict:
        """Fusionne les chaînes pass-through (nœud à un seul enfant, non-tag).

        ``covering > body parts > covering_privates`` devient
        ``covering > covering_privates`` (le nom intermédiaire inutile est retiré).
        Les noms qui sont de vrais tags sont conservés (ne jamais masquer un tag).
        """
        checker = get_tag_checker()
        out: dict = {}
        for name, children in tree.items():
            collapsed = RagIndex._collapse_single_child_chains(children)
            if len(collapsed) == 1 and not checker.is_valid(name):
                child_name, child_subtree = next(iter(collapsed.items()))
                out[child_name] = child_subtree
            else:
                out[name] = collapsed
        return out

    @staticmethod
    def _flatten_category_tree(
        tree: dict, max_depth: int, depth: int = 1, max_tags: int = 20
    ) -> list[dict[str, Any]]:
        """Convertit l'arbre de catégories en liste annotée, limitée en profondeur.

        Au niveau `max_depth`, expose les tags directs (`tags`) et signale les
        sous-catégories restantes (`has_more`), au lieu d'un simple `has_more`.
        """
        checker = get_tag_checker()
        out: list[dict[str, Any]] = []
        for name in sorted(tree):
            children = tree[name]
            node: dict[str, Any] = {"name": name, "is_tag": checker.is_valid(name)}
            if children:
                if depth < max_depth:
                    node["children"] = RagIndex._flatten_category_tree(
                        children, max_depth, depth + 1, max_tags
                    )
                else:
                    leaf_tags = sorted(
                        k for k, v in children.items() if not v and checker.is_valid(k)
                    )
                    sub_cats = [k for k, v in children.items() if v]
                    if leaf_tags:
                        node["tags"] = leaf_tags[:max_tags]
                        if len(leaf_tags) > max_tags:
                            node["tags_truncated"] = len(leaf_tags)
                    if sub_cats:
                        node["has_more"] = True
            out.append(node)
        return out

    @staticmethod
    def _sample_metas(collection: Any, k: int, category: str | None) -> list[dict]:
        """Échantillonne des métadonnées : par catégorie si possible, sinon au hasard."""
        if category:
            res = collection.get(
                where={"category": {"$contains": category}}, include=["metadatas"]
            )
            metas = res.get("metadatas", [])
            if metas:
                random.shuffle(metas)
                return metas[:k]
        ids = collection.get(include=[])["ids"]
        if not ids:
            return []
        sample_ids = random.sample(ids, min(k, len(ids)))
        res = collection.get(ids=sample_ids, include=["metadatas"])
        return res.get("metadatas", [])

    def random_terms(
        self,
        datasets: list[str] | None = None,
        k: int = 5,
        category: str | None = None,
    ) -> list[str]:
        """Tire jusqu'à k termes distincts (optionnellement dans une catégorie)."""
        if datasets is None:
            datasets = self.list_datasets()
        else:
            datasets = self._expand_datasets(datasets)
        terms: list[str] = []
        for dataset in datasets:
            try:
                collection = self.client.get_collection(self._collection_name(dataset))
            except Exception:
                continue
            for meta in self._sample_metas(collection, k, category):
                term = meta.get("term")
                if term and term not in terms:
                    terms.append(term)
        random.shuffle(terms)
        return terms[:k]

    @staticmethod
    def _parse_category(value: Any) -> tuple[list[str], list[list[str]]]:
        """Parse la colonne `category` en (niveaux à plat, chemins hiérarchiques).

        - `a|b;c` = multi-catégories (le terme appartient à a, b, c).
        - `a>b>c` = hiérarchie spécifique → général (a appartient à b appartient à c).
        Les niveaux à plat servent au filtre `$contains` ; les chemins servent à
        reconstruire l'arbre dans `list_categories`.
        """
        flat: list[str] = []
        seen_flat: set[str] = set()
        paths: list[list[str]] = []
        for part in re.split(r"[|;]", _clean(value)):
            levels = [lv.strip() for lv in part.split(">") if lv.strip()]
            if not levels:
                continue
            for lv in levels:
                if lv not in seen_flat:
                    seen_flat.add(lv)
                    flat.append(lv)
            if levels not in paths:
                paths.append(levels)
        return flat, paths

    @staticmethod
    def _build_category_tree(paths: list[list[str]]) -> dict:
        """Construit un arbre (général → spécifique) depuis des chemins spécifique→général."""
        tree: dict = {}
        for path in paths:
            node = tree
            for level in reversed(path):
                node = node.setdefault(level, {})
        return tree

    @staticmethod
    def _load_csv(
        csv_path: Path,
    ) -> tuple[list[str], list[str], list[list[str]], list[list[list[str]]]]:
        """Lit un CSV. Retourne (terms, definitions, categories_flat, category_paths).

        Accepte les variantes term/tag et definition/description. `categories_flat[i]`
        = niveaux à plat (pour le filtre `$contains`) ; `category_paths[i]` = chemins
        hiérarchiques (spécifique → général) pour reconstruire l'arbre.
        """
        terms: list[str] = []
        definitions: list[str] = []
        categories: list[list[str]] = []
        category_paths: list[list[list[str]]] = []
        with csv_path.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                term = _clean(row.get("term") or row.get("tag"))
                definition = _clean(
                    row.get("definition")
                    or row.get("description")
                    or row.get("description_propre")
                )
                flat, paths = RagIndex._parse_category(row.get("category"))
                if term and definition:
                    terms.append(term)
                    definitions.append(definition)
                    categories.append(flat)
                    category_paths.append(paths)
        return terms, definitions, categories, category_paths

    def _drop_collection(self, name: str) -> None:
        try:
            self.client.delete_collection(name)
        except Exception:
            pass
