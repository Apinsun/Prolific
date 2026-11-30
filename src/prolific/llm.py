"""LLM ChatOllama spécialisé : capture du raisonnement des modèles Inkling 2.

Le modèle `inkling2_loop` (Inkling-2-Mini) rejette `think=true` (erreur 400
« does not support thinking »), mais expose quand même son raisonnement dans le
champ `thinking` de la réponse Ollama. On force donc `think=false` et on capture
toujours ce champ dans `additional_kwargs["reasoning_content"]`, exactement comme
le ferait `reasoning=True` pour un modèle Qwen classique.
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGenerationChunk
from langchain_ollama import ChatOllama
from langchain_ollama.chat_models import (
    _get_tool_calls_from_response,
    _get_usage_metadata_from_generation_info,
)


class InklingChatOllama(ChatOllama):
    """ChatOllama pour Inkling 2 : think=false forcé + capture du `thinking`."""

    reasoning: bool | str | None = False

    def _iterate_over_stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        **kwargs: Any,
    ) -> Any:
        # On retire tout `reasoning` des kwargs : `think` restera false (défaut du
        # modèle), ce que le rendu Inkling accepte (think=true → 400).
        kwargs.pop("reasoning", None)
        for stream_resp in self._create_chat_stream(messages, stop, **kwargs):
            if isinstance(stream_resp, str):
                continue
            content = (
                stream_resp["message"]["content"]
                if "message" in stream_resp and "content" in stream_resp["message"]
                else ""
            )

            is_load_response_with_empty_content = (
                stream_resp.get("done") is True
                and stream_resp.get("done_reason") == "load"
                and not content.strip()
            )
            if is_load_response_with_empty_content:
                continue

            if stream_resp.get("done") is True:
                generation_info = dict(stream_resp)
                if "model" in generation_info:
                    generation_info["model_name"] = generation_info["model"]
                generation_info["model_provider"] = "ollama"
                _ = generation_info.pop("message", None)
            else:
                chunk_logprobs = stream_resp.get("logprobs")
                generation_info = (
                    {"logprobs": chunk_logprobs}
                    if chunk_logprobs is not None
                    else None
                )

            additional_kwargs: dict[str, Any] = {}
            # Capture TOUJOURS le thinking (pas de gate sur `reasoning`), car
            # Inkling renvoie son raisonnement même avec think=false.
            if "message" in stream_resp and (
                thinking_content := stream_resp["message"].get("thinking")
            ):
                additional_kwargs["reasoning_content"] = thinking_content

            yield ChatGenerationChunk(
                message=AIMessageChunk(
                    content=content,
                    additional_kwargs=additional_kwargs,
                    usage_metadata=_get_usage_metadata_from_generation_info(
                        stream_resp
                    ),
                    tool_calls=_get_tool_calls_from_response(stream_resp),
                ),
                generation_info=generation_info,
            )
