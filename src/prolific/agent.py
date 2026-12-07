"""Agent de rédaction de prompts : boucle LLM ↔ outils + raffinement si trop court."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from prolific.prompting import (
    PROMPTS_DIR,
    PromptingError,
    build_draft_system,
    build_draft_user,
    normalize_draft_full,
)
from prolific.tagcheck import get_tag_checker, normalize_tag

MAX_TOOL_ITERATIONS = 6
# retry sur min_words (contrainte molle, sans outils, puis on laisse passer)
MAX_REFINE_ITERATIONS = 1
MAX_TOOL_CALL_ATTEMPTS = 2      # essais pour un tool call invalide avant résultat de secours
MAX_JSON_ATTEMPTS = 3           # essais pour un JSON final invalide, puis abandon
MAX_TOOL_CALLS_PER_RESPONSE = 8  # cap caché anti-boucle : tool calls exécutés par réponse
MAX_TOOL_CALLS_PER_JOB = 24      # cap caché anti-boucle : tool calls cumulés par job
INTERRUPTION_MSG = "Rédige maintenant le JSON final, sans aucun nouvel appel d'outil."

logger = logging.getLogger(__name__)


def _hr(title: str) -> str:
    """Séparateur visuel pour délimiter les blocs dans les logs."""
    return f"{'─' * 20} {title} {'─' * 20}"


def _count_units(prompt: str, style: str) -> int:
    """Nombre d'unités : tags (séparés par virgules) ou mots (prose)."""
    if style == "tags":
        return len([t for t in prompt.split(",") if t.strip()])
    return len(prompt.split())


def _strip_forbidden(prompts: list[str], forbidden_tags: list[str] | None) -> list[str]:
    """Retire post-hoc les tags interdits du positif (filtre dur)."""
    if not forbidden_tags:
        return prompts
    forbidden = {t.strip().lower().replace(" ", "_") for t in forbidden_tags}
    out: list[str] = []
    for p in prompts:
        kept = [
            t for t in (x.strip() for x in p.split(","))
            if t and t.lower().replace(" ", "_") not in forbidden
        ]
        out.append(", ".join(kept))
    return out


def _suggest_tags(rag: Any, checker: Any, tag: str) -> list[str]:
    """Suggestions pour un tag invalide : recherche sémantique sur le tag COMPLET
    (la phrase entre virgules), PAS mot à mot — un mot isolé (`spread`, `cold`) ferait
    remonter des tags arbitraires voire NSFW (`pussy_spread`)."""
    suggs: list[str] = []
    seen: set[str] = set()

    def add(term: str | None) -> None:
        if term and term not in seen:
            seen.add(term)
            suggs.append(term)

    # 1. recherche sémantique sur le tag complet
    if rag is not None:
        try:
            for t in rag.search_whitelist(tag, top_k=3):
                add(t)
        except Exception:  # noqa: BLE001
            pass

    # 2. repli : le tag (normalisé) est déjà valide tel quel → le garder
    if not suggs and checker.is_valid(tag):
        add(normalize_tag(tag))

    return suggs[:3]


_MAX_TAG_WORDS = 4


def _split_into_tag_chunks(chunk: str, max_words: int = _MAX_TAG_WORDS) -> list[str]:
    """Découpe un morceau (entre virgules) en blocs de `max_words` mots max.

    Cas nominal : le modèle sépare ses tags par des virgules ; chaque morceau est un
    tag (1 à 4 mots). S'il n'y a PAS de virgule (morceau > 4 mots), on découpe par
    blocs de 4 mots. Préserve le morceau tel quel s'il tient dans la limite.
    """
    tokens = chunk.replace("_", " ").split()
    if len(tokens) <= max_words:
        return [chunk]
    return [" ".join(tokens[i : i + max_words]) for i in range(0, len(tokens), max_words)]


def _check_and_correct_tags(
    llm: Any,
    tools: list,
    messages: list,
    prompts: list[str],
    orientations: list[str | None],
    style: str,
    *,
    rag: Any = None,
    visible_prefix: str | None = None,
    positive_prefix: str | None = None,
    positive_suffix: str | None = None,
) -> tuple[list[str], list[str | None]]:
    """Vérifie les tags finaux contre la whitelist ; 1 round de correction si besoin.

    SPEC_CHECK_TAGS.md : la séquence « tag invalide → correction » est conservée dans
    `messages` (donc dans `drafts.jsonl`). Ne se déclenche pas si tout est valide.
    """
    checker = get_tag_checker()
    if not checker.loaded and not checker.path.exists():
        return prompts, orientations  # whitelist absente : on ne vérifie pas

    # tags fixes imposés par l'utilisateur : jamais signalés invalides
    fixed_tags: set[str] = set()
    for f in (visible_prefix, positive_prefix, positive_suffix):
        for t in (f or "").split(","):
            t = t.strip()
            if t:
                fixed_tags.add(normalize_tag(t))

    # tags invalides (dédoublonnés, ordre stable)
    invalid: list[str] = []
    seen: set[str] = set()
    for prompt in prompts:
        for chunk in prompt.split(","):
            chunk = chunk.strip()
            if not chunk:
                continue
            for t in _split_into_tag_chunks(chunk):
                t = t.strip()
                if not t:
                    continue
                norm = normalize_tag(t)
                if norm in fixed_tags or norm in seen:
                    continue
                if not checker.is_valid(t):
                    invalid.append(t)
                    seen.add(norm)

    if not invalid:
        return prompts, orientations

    # suggestions RAG (recherche sur TOUS les datasets, pas seulement ceux du job)
    suggestions: dict[str, list[str]] = {}
    for tag in invalid:
        suggs = _suggest_tags(rag, checker, tag)
        if suggs:
            suggestions[tag] = suggs

    lines = []
    for tag in invalid:
        if suggestions.get(tag):
            lines.append(f"- « {tag} » → {', '.join(suggestions[tag])}")
        else:
            lines.append(f"- « {tag} »")
    invalid_list = ", ".join(f"« {tag} »" for tag in invalid)
    correction = (
        f"Certains tags n'existent pas dans la base danbooru : {invalid_list}\n"
        "\n"
        "Suggestions AUTOMATIQUES (approximatives — à toi de juger de leur pertinence) :\n"
        + "\n".join(lines)
        + "\n\n"
        "Réponds UNIQUEMENT avec le JSON complet corrigé :\n"
        "- remplace CHAQUE tag invalide par un tag valide et PERTINENT pour le thème ;\n"
        "- tu peux utiliser une suggestion, l'adapter, ou choisir toi-même un "
        "tag valide plus approprié ;\n"
        "- ne réutilise JAMAIS un tag invalide ;\n"
        "- garde tous les tags valides inchangés, même nombre de prompts, même ordre."
    )
    messages.append(HumanMessage(content=correction))
    logger.info("%s\n%s", _hr("CORRECTION TAGS — envoyé au LLM"), correction)

    # relance le LLM SANS outils, un seul round
    resp = llm.invoke(messages)
    messages.append(resp)
    raw = resp.content if isinstance(resp.content, str) else str(resp.content)
    try:
        corrected, corr_orientations = normalize_draft_full(raw, style)
    except PromptingError:
        corrected, corr_orientations = [], []
    if corrected and len(corrected) == len(prompts):
        return corrected, (corr_orientations or orientations)
    return prompts, orientations


def _fallback_result(tools: list) -> str:
    """Résultat de secours (terme aléatoire) quand un appel d'outil échoue à répétition."""
    random_tool = next((t for t in tools if t.name == "random_term"), None)
    if random_tool is not None:
        try:
            return str(random_tool.invoke({"count": 5}))
        except Exception:  # noqa: BLE001
            pass
    return "Aucun résultat de recherche disponible."


def _run_until_answer(
    llm_with_tools: Any,
    tools: list,
    messages: list,
    tool_calls_log: list[dict],
    exact_tool_calls: int = 0,
    tool_call_budget: list[int] | None = None,
    usage_acc: dict[str, Any] | None = None,
) -> AIMessage | None:
    """Boucle LLM↔outils jusqu'à une réponse finale (ou épuisement des itérations).

    Anti-boucle à trois niveaux :
    - `exact_tool_calls` : budget STRICT (0 = libre) ;
    - MAX_TOOL_CALLS_PER_RESPONSE : cap par réponse (les excédentaires sont ignorés) ;
    - `tool_call_budget` : cap cumulé par job (liste [restant] partagée entre chunks).
    Cap atteint → INTERRUPTION_MSG (texte figé du contrat).
    Un appel d'outil invalide est réessayé jusqu'à MAX_TOOL_CALL_ATTEMPTS fois, puis
    on injecte un résultat de secours aléatoire.
    """
    resp: AIMessage | None = None
    done_calls = 0
    tool_failures = 0
    call_counts: dict[str, int] = {}
    last_results: dict[str, str] = {}
    max_rounds = max(MAX_TOOL_ITERATIONS, exact_tool_calls + 2)
    for round_idx in range(max_rounds):
        resp = llm_with_tools.invoke(messages)
        if usage_acc is not None:
            um = getattr(resp, "usage_metadata", None) or {}
            tok = um.get("output_tokens") or um.get("total_tokens")
            if isinstance(tok, int) and tok:
                usage_acc["tokens"] = usage_acc.get("tokens", 0) + tok
            rm = getattr(resp, "response_metadata", None) or {}
            if rm.get("done_reason"):
                usage_acc["done_reason"] = rm["done_reason"]
        messages.append(resp)

        content = resp.content if isinstance(resp.content, str) else str(resp.content)
        if content:
            logger.info("%s\n%s", _hr(f"RÉPONSE LLM (tour {round_idx + 1})"), content)

        extra = getattr(resp, "additional_kwargs", None) or {}
        thinking = extra.get("reasoning_content") or extra.get("thinking")
        if thinking:
            logger.info("%s\n%s", _hr(f"RAISONNEMENT LLM (tour {round_idx + 1})"), thinking)

        calls = resp.tool_calls or []
        if not calls:
            if done_calls < exact_tool_calls:
                remaining = exact_tool_calls - done_calls
                messages.append(HumanMessage(content=(
                    f"Tu n'as pas encore effectué le nombre exact de recherches demandé. "
                    f"Effectue encore {remaining} recherche(s) avec les outils "
                    f"(search_terms, list_categories ou random_term) avant de rédiger."
                )))
                continue
            break  # réponse finale

        logger.info("llm (%d) — %d tool call(s)", round_idx + 1, len(calls))
        executed_this_response = 0
        capped = False
        for call in calls:
            # caps anti-boucle : budget exact, cap/réponse, cap/job
            if exact_tool_calls and done_calls >= exact_tool_calls:
                capped = True
                break
            if executed_this_response >= MAX_TOOL_CALLS_PER_RESPONSE:
                capped = True
                break
            if tool_call_budget is not None and tool_call_budget[0] <= 0:
                capped = True
                break

            # loop-breaker : même outil + mêmes args ×3 → ne plus ré-exécuter
            call_key = f"{call['name']}::{json.dumps(call.get('args') or {}, sort_keys=True)}"
            call_counts[call_key] = call_counts.get(call_key, 0) + 1
            if call_counts[call_key] > 3:
                content = last_results.get(call_key, "Résultat déjà fourni (appel répété).")
                messages.append(HumanMessage(content=(
                    "Tu répètes le même appel d'outil avec les mêmes arguments. " + INTERRUPTION_MSG
                )))
                messages.append(ToolMessage(content=content, tool_call_id=call["id"]))
                continue

            done_calls += 1
            executed_this_response += 1
            if tool_call_budget is not None:
                tool_call_budget[0] -= 1

            tool = next((t for t in tools if t.name == call["name"]), None)
            failed = False
            if tool is None:
                content = f"Outil inconnu : {call['name']}"
                logger.warning("tool call inconnu : %s", call["name"])
                failed = True
            else:
                try:
                    content = str(tool.invoke(call["args"]))
                except Exception as exc:  # noqa: BLE001
                    content = f"Erreur de l'outil : {exc}"
                    logger.error("tool call %s a échoué : %s", call["name"], exc)
                    failed = True

            tool_calls_log.append(
                {"name": call["name"], "args": call.get("args"), "result": content}
            )
            logger.info("APPEL D'OUTIL : %s(%s)", call["name"], call.get("args"))
            logger.info("RÉSULTAT D'OUTIL : %s", content[:500])
            messages.append(ToolMessage(content=content, tool_call_id=call["id"]))
            last_results[call_key] = content

            if failed:
                tool_failures += 1
                if tool_failures < MAX_TOOL_CALL_ATTEMPTS:
                    messages.append(HumanMessage(content=(
                        f"L'appel d'outil « {call['name']} » a échoué : {content}. "
                        f"Réessaie avec un outil valide et des arguments corrects."
                    )))
                else:
                    fallback = _fallback_result(tools)
                    messages.append(HumanMessage(content=(
                        f"L'appel d'outil « {call['name']} » a échoué plusieurs fois, "
                        f"on abandonne cet appel. Voici un résultat de secours que tu "
                        f"peux utiliser pour continuer :"
                    )))
                    messages.append(ToolMessage(content=fallback, tool_call_id=call["id"]))
                    tool_failures = 0
            else:
                tool_failures = 0

        # cap atteint (budget exact ou cap caché) : message d'interruption figé
        if capped or (exact_tool_calls and done_calls >= exact_tool_calls):
            messages.append(HumanMessage(content=INTERRUPTION_MSG))
    return resp


def _looks_garbage(prompts: list[str]) -> bool:
    """Détecte des artefacts de parse (fences, crochets, guillemets englobants)."""
    for p in prompts:
        p = p.strip()
        if not p or len(p) < 8:
            return True
        if p.startswith(("```", "{", "[")):
            return True
        if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'":
            return True
    return False


def _parse_draft(
    llm_with_tools: Any,
    tools: list,
    messages: list,
    tool_calls_log: list[dict],
    raw: str,
    style: str,
    max_retries: int = MAX_JSON_ATTEMPTS - 1,
) -> tuple[list[str], list[str | None]]:
    """Normalise la sortie LLM, avec re-demande au LLM si elle est invalide/artefactée."""
    for _ in range(max_retries + 1):
        try:
            prompts, orientations = normalize_draft_full(raw, style)
        except PromptingError:
            prompts, orientations = [], []
        if prompts and not _looks_garbage(prompts):
            return prompts, orientations
        messages.append(HumanMessage(content=(
            "Ta réponse n'est pas du JSON valide ou contient des artefacts "
            "(fences markdown, crochets, guillemets englobants). Réponds UNIQUEMENT "
            "avec un objet JSON {\"prompts\": [\"...\", \"...\"]} complet et valide, "
            "sans rien autour."
        )))
        resp = _run_until_answer(llm_with_tools, tools, messages, tool_calls_log)
        if resp is None:
            break
        raw = resp.content if isinstance(resp.content, str) else str(resp.content)
    try:
        return normalize_draft_full(raw, style)
    except PromptingError:
        return [], []


def _build_refine_message(short_prompts: list[str], min_units: int, style: str, tool: Any) -> str:
    """Construit la consigne d'enrichissement (glossaire RAG dédoublonné + définitions)."""
    unit_label = "tags" if style == "tags" else "mots"
    lines = "\n".join(f"- {p}" for p in short_prompts)
    glossary: dict[str, str] = {}
    if tool is not None:
        seen_concepts: set[str] = set()
        for p in short_prompts:
            if p in seen_concepts:
                continue
            seen_concepts.add(p)
            try:
                result = tool.invoke({"concept": p, "top_k": 6})
                data = json.loads(result)
                for item in data:
                    if isinstance(item, dict) and item.get("term"):
                        term = item["term"]
                        if term not in glossary:
                            glossary[term] = item.get("definition") or ""
            except Exception:
                pass
    suggestions = ""
    if glossary:
        entries = "\n".join(
            f"- {t}" + (f" : {d}" if d else "")
            for t, d in list(glossary.items())[:40]
        )
        suggestions = (
            f"\nTermes suggérés (avec définitions, dédoublonnés) :\n{entries}\n"
        )
    return (
        f"Les prompts suivants sont trop courts (moins de {min_units} {unit_label}). "
        f"Enrichis-les en ajoutant plus de détails (apparence, pose, environnement, "
        f"éclairage, style). Utilise les termes suggérés ci-dessous s'ils sont pertinents.\n\n"
        f"{lines}\n{suggestions}\n"
        f"Réponds UNIQUEMENT au format JSON : {{\"prompts\": [\"...\", \"...\"]}} "
        f"avec uniquement les versions enrichies, dans le même ordre."
    )


def _to_conversation(messages: list) -> list[dict]:
    """Convertit l'historique en liste {role, content, tool_calls?} (format fine-tuning)."""
    conv: list[dict] = []
    for m in messages:
        if isinstance(m, SystemMessage):
            role = "system"
        elif isinstance(m, HumanMessage):
            role = "user"
        elif isinstance(m, AIMessage):
            role = "assistant"
        elif isinstance(m, ToolMessage):
            role = "tool"
        else:
            role = "unknown"
        entry: dict = {
            "role": role,
            "content": m.content if isinstance(m.content, str) else str(m.content),
        }
        if isinstance(m, AIMessage) and m.tool_calls:
            entry["tool_calls"] = m.tool_calls
        extra = getattr(m, "additional_kwargs", None) or {}
        if extra.get("reasoning_content"):
            entry["thinking"] = extra["reasoning_content"]
        conv.append(entry)
    return conv


def draft_prompts_agent(
    llm: Any,
    tools: list,
    *,
    n: int,
    theme: str,
    style: str = "tags",
    datasets: list[str] | None = None,
    history: list[str] | None = None,
    min_words: int = 0,
    random_terms: list[list[str]] | None = None,
    prompts_dir: Path = PROMPTS_DIR,
    preset: str | None = None,
    forced_searches: int = 0,
    orientation: str | None = None,
    forbidden_tags: list[str] | None = None,
    visible_prefix: str | None = None,
    positive_prefix: str | None = None,
    positive_suffix: str | None = None,
    check_tags: bool = True,
    rag: Any = None,
    tool_call_budget: list[int] | None = None,
) -> tuple[list[str], list[str | None], list[dict], list[dict], dict[str, Any]]:
    """Rédige `n` prompts via une boucle LLM↔outils, puis raffine si trop courts.

    Retourne (prompts, orientations, tool_calls, conversation, usage). La conversation
    contient tout l'échange (system, user, assistant, tool) — utile pour le fine-tuning.
    `usage` accumule tokens / done_reason (diagnostics anti-boucle).
    """
    system = build_draft_system(
        style=style, datasets=datasets, random_terms=random_terms, prompts_dir=prompts_dir,
        preset=preset,
    )
    user = build_draft_user(
        n=n, theme=theme, history=history, orientation=orientation,
        forbidden_tags=forbidden_tags, visible_prefix=visible_prefix,
        prompts_dir=prompts_dir,
    )
    # recherches forcées : uniquement si des outils RAG sont disponibles
    # (sinon le modèle serait poussé à appeler des outils inexistants → boucle)
    effective_searches = forced_searches if tools else 0
    if forced_searches > 0 and not tools:
        logger.warning(
            "forced_searches=%d ignoré : aucun dataset (donc aucun outil de recherche)",
            forced_searches,
        )
    if effective_searches > 0:
        user += (
            f"\n\nIMPORTANT : effectue exactement {effective_searches} recherches avec les "
            f"outils (search_terms, list_categories ou random_term) avant de rédiger les prompts."
        )
    logger.info("%s\n%s", _hr("SYSTEM — envoyé au LLM"), system)
    logger.info("%s\n%s", _hr("USER — envoyé au LLM"), user)

    llm_with_tools = llm.bind_tools(tools) if tools else llm
    messages: list = [SystemMessage(content=system), HumanMessage(content=user)]
    tool_calls_log: list[dict] = []
    usage_acc: dict[str, Any] = {"tokens": 0}

    resp = _run_until_answer(
        llm_with_tools, tools, messages, tool_calls_log,
        exact_tool_calls=effective_searches,
        tool_call_budget=tool_call_budget,
        usage_acc=usage_acc,
    )
    raw = (
        resp.content if resp is not None and isinstance(resp.content, str)
        else str(resp.content) if resp is not None else ""
    )
    prompts, orientations = _parse_draft(
        llm_with_tools, tools, messages, tool_calls_log, raw, style
    )

    # Raffinement des prompts trop courts
    for _ in range(MAX_REFINE_ITERATIONS):
        if min_words <= 0:
            break
        short = [
            (i, p) for i, p in enumerate(prompts) if _count_units(p, style) < min_words
        ]
        if not short:
            break
        refine = _build_refine_message(
            [p for _, p in short], min_words, style, tools[0] if tools else None
        )
        logger.info(
            "%s\n%s",
            _hr(f"HINT RAFFINEMENT — envoyé au LLM ({len(short)} prompts)"),
            refine,
        )
        messages.append(HumanMessage(content=refine))
        # raffinement SANS outils : le glossaire est déjà dans le message
        resp = _run_until_answer(
            llm, [], messages, tool_calls_log,
            tool_call_budget=tool_call_budget,
            usage_acc=usage_acc,
        )
        if resp is None:
            break
        raw = resp.content if isinstance(resp.content, str) else str(resp.content)
        refined, _ = _parse_draft(
            llm, [], messages, tool_calls_log, raw, style
        )
        if not refined:
            break
        for (idx, _), new_p in zip(short, refined):
            if idx < len(prompts):
                prompts[idx] = new_p

    prompts = _strip_forbidden(prompts, forbidden_tags)
    # vérification des tags contre la whitelist (uniquement style tags)
    if check_tags and style == "tags" and prompts:
        prompts, orientations = _check_and_correct_tags(
            llm, tools, messages, prompts, orientations, style,
            rag=rag,
            visible_prefix=visible_prefix,
            positive_prefix=positive_prefix,
            positive_suffix=positive_suffix,
        )
    return prompts, orientations, tool_calls_log, _to_conversation(messages), usage_acc
