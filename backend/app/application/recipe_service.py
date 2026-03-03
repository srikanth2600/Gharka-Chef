import json
import logging
import re
from typing import Any
from copy import deepcopy
from pydantic import ValidationError

from openai import OpenAI

logger = logging.getLogger(__name__)

from app.application.recipe_retriever import RecipeRetriever
from app.core.config import settings
from app.core.db import get_connection
from app.domain.recipe import Recipe

# Only reuse cached recipe if semantic similarity is very strong.
# Prevents wrong reuse for different dietary intent.
SIMILARITY_THRESHOLD = 0.85

SUPPORTED_OLLAMA_MODELS = {
    "llama3.1:latest",
    "llama3:latest",
}

retriever = RecipeRetriever()


def _load_recipe_from_db(recipe_id: int):
    """
    Load structured recipe + ingredients from existing SQL tables.
    Used when we get a semantic match from the vector layer.
    """
    with get_connection() as conn:
        cur = conn.cursor()

        # Load recipe core
        cur.execute(
            "SELECT title, steps_json, servings FROM recipe_master WHERE id = %s",
            (recipe_id,),
        )
        row = cur.fetchone()

        if not row:
            return None

        # Load ingredients
        cur.execute(
            """
            SELECT im.name, rim.quantity, rim.unit
            FROM recipe_ingredient_map rim
            JOIN ingredient_master im ON im.id = rim.ingredient_id
            WHERE rim.recipe_id = %s
            """,
            (recipe_id,),
        )
        ingredients = cur.fetchall()

        return {
            "title": row["title"],
            "steps": row["steps_json"],
            "servings": row["servings"],
            "ingredients": [
                {"name": i["name"], "quantity": i["quantity"], "unit": i["unit"]}
                for i in ingredients
            ],
        }


def _make_system_prompt() -> str:
    return """
You are an expert chef and nutrition assistant.

Return ONLY valid JSON.
Do not include markdown.
Do not include explanations.
Do not include ```json fences.
Output must be directly parseable by json.loads().

REQUIRED FIELDS:
- title: string
- servings: string
- ingredients: array of objects with:
    - name: string
    - quantity: string
- steps: array of strings

OPTIONAL STRUCTURED FIELDS (include when known):
- meta:
    - estimated_time: string
    - difficulty: string
    - cuisine: string

- nutrition:
    - calories: string
    - protein: string
    - carbs: string
    - fat: string

- tags: array of short labels (e.g., "high-protein", "vegetarian", "quick")

AI_CONTEXT (VERY IMPORTANT):
Always include ai_context.
This is NOT strict schema — it stores meaning of the recipe.

ai_context should include:
- user_intent (why this recipe matches request)
- health_goal (muscle gain / weight loss / comfort food / etc.)
- key_ingredients (array)
- cooking_style (home-style / restaurant-style / diet-friendly / etc.)
- protein_focus (low / medium / high if relevant)
- diet_type (veg / keto / balanced / etc.)
- any other useful reasoning fields

ai_context must be valid JSON but flexible.

Example ai_context:
{
  "user_intent": "Requested high protein paneer dish",
  "health_goal": "Muscle gain",
  "protein_focus": "high",
  "diet_type": "vegetarian",
  "key_ingredients": ["paneer", "cashew", "milk"],
  "cooking_style": "rich but protein-dense"
}

IMPORTANT:
Ingredients MUST always follow:
{ "name": "...", "quantity": "..." }

Never output ingredient as string.
Never rename fields.

Return JSON only.
"""


def _extract_json(text: str) -> str:
    """
    Extract the first JSON object from LLM output (balanced braces).
    Prevents crashes when models add explanations or extra text after the JSON.
    """
    start = text.find("{")
    if start == -1:
        raise ValueError(f"No JSON found in output: {text[:200]}")
    depth = 0
    in_string = False
    escape = False
    quote = None
    for i in range(start, len(text)):
        c = text[i]
        if escape:
            escape = False
            continue
        if c == "\\" and in_string:
            escape = True
            continue
        if not in_string:
            if c in ('"', "'"):
                in_string = True
                quote = c
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return text[start : i + 1]
        else:
            if c == quote:
                in_string = False
    raise ValueError(f"No complete JSON object in output: {text[:200]}")


def _clean_json_for_parse(raw: str) -> str:
    """
    Fix common LLM JSON mistakes (trailing commas, etc.) so json.loads succeeds.
    """
    # Remove trailing commas before } or ] (invalid in JSON but often emitted by LLMs)
    raw = re.sub(r",\s*}", "}", raw)
    raw = re.sub(r",\s*]", "]", raw)
    return raw


def _validate_and_coerce(data: dict[str, Any]) -> dict[str, Any]:
    """
    Validate recipe dict against the Recipe model.
    If validation fails, attempt a single coercion pass (e.g., extract int from servings like '4-6 people',
    convert steps string to list, normalize ingredients) and retry validation.
    Raises ValidationError or RuntimeError on irrecoverable failure.
    """
    # Preserve original servings value (raw) for UI display
    orig_serv = data.get("servings")
    try:
        recipe = Recipe.model_validate(data)
        out = recipe.model_dump()
        if orig_serv is not None:
            out["servings_raw"] = str(orig_serv) if not isinstance(orig_serv, str) else orig_serv
        return out
    except ValidationError as ve:
        # Attempt to coerce common issues
        d = deepcopy(data)
        # Coerce servings: extract first integer found, or average of range
        serv = d.get("servings")
        # preserve original raw value
        if serv is not None:
            d["servings_raw"] = str(serv) if not isinstance(serv, str) else serv
        if isinstance(serv, str):
            m_range = re.search(r"(\\d+)\\s*[-–]\\s*(\\d+)", serv)
            if m_range:
                try:
                    a = int(m_range.group(1))
                    b = int(m_range.group(2))
                    d["servings"] = max(1, (a + b) // 2)
                except Exception:
                    d["servings"] = 2
            else:
                m = re.search(r"(\\d+)", serv)
                if m:
                    try:
                        d["servings"] = int(m.group(1))
                    except Exception:
                        d["servings"] = 2
                else:
                    # fallback default
                    d["servings"] = 2

        # Ensure steps is a list
        steps = d.get("steps")
        if isinstance(steps, str):
            # split on newlines and periods heuristically
            parts = [s.strip() for s in re.split(r"[\\n\\r]+|\\.(?=\\s|$)", steps) if s.strip()]
            d["steps"] = parts or []

        # Ensure ingredients is a list of dicts
        ingredients = d.get("ingredients")
        if isinstance(ingredients, str):
            # try splitting lines
            items = [s.strip() for s in re.split(r"[\\n\\r]+", ingredients) if s.strip()]
            new_ing = []
            for it in items:
                # attempt to split quantity and name like "1 cup rice"
                m = re.match(r"^(\\d+[\\d\\s\\/\\.-]*)(.*)$", it)
                if m:
                    qty = m.group(1).strip()
                    name = m.group(2).strip()
                    new_ing.append({"name": name or qty, "quantity": qty, "unit": ""})
                else:
                    new_ing.append({"name": it, "quantity": "", "unit": ""})
            d["ingredients"] = new_ing
        elif isinstance(ingredients, list):
            # convert any string entries to dicts
            new_ing = []
            for it in ingredients:
                if isinstance(it, str):
                    new_ing.append({"name": it, "quantity": "", "unit": ""})
                elif isinstance(it, dict):
                    # ensure required keys
                    name = it.get("name") or it.get("ingredient") or ""
                    qty = it.get("quantity") or it.get("qty") or ""
                    unit = it.get("unit") or ""
                    new_ing.append({"name": name, "quantity": str(qty), "unit": unit})
            d["ingredients"] = new_ing

        # Ensure ai_context exists
        if "ai_context" not in d or d.get("ai_context") is None:
            d["ai_context"] = {}

        # Try validation again
        try:
            recipe = Recipe.model_validate(d)
            out = recipe.model_dump()
            # ensure servings_raw preserved if present in d
            if "servings_raw" in d and d["servings_raw"] is not None:
                out["servings_raw"] = d["servings_raw"]
            return out
        except ValidationError as ve2:
            # raise a clear error for upstream handling
            raise ve2


def _extract_intent_keywords(query: str) -> set[str]:
    query = query.lower()

    keywords = {
        "high_protein": ["high protein", "protein rich", "gym", "muscle"],
        "low_carb": ["low carb", "keto"],
        "weight_loss": ["weight loss", "diet", "low calorie"],
        "vegan": ["vegan", "no dairy"],
        "quick": ["quick", "fast", "5 minute"],
    }

    found = set()

    for label, variants in keywords.items():
        if any(v in query for v in variants):
            found.add(label)

    return found


def _mock_generate(title: str) -> dict[str, Any]:
    """Simple deterministic mock recipe used as an alternative provider for testing/demo."""
    return {
        "title": f"{title} (mock)",
        "servings": 2,
        "steps": [
            "Prepare ingredients.",
            "Cook with care.",
            "Serve hot."
        ],
        "ingredients": [
            {"name": "ingredient", "quantity": "1", "unit": "pcs"}
        ],
    }


def generate_recipe(title: str, provider: str | None = None) -> dict[str, Any]:
    """
    Application use-case for generating a recipe via LLM and validating it against domain models.
    """
    provider = (provider or settings.default_llm_provider).lower()

    # ----------------------------------------
    # LEVEL 2 CACHE — Semantic Vector Retrieval
    # ----------------------------------------
    try:
        vector_hits = retriever.search_similar(title, limit=1)

        if not vector_hits:
            pass  # No hits — continue to LLM
        else:
            hit = vector_hits[0]
            score = None
            payload = {}

            if isinstance(hit, (list, tuple)) and len(hit) >= 3:
                _, score, payload = hit[0], hit[1], hit[2]
                payload = payload or {}
            else:
                score = getattr(hit, "score", None)
                payload = getattr(hit, "payload", {}) or {}

            logger.info("[VECTOR] score=%s threshold=%s", score, SIMILARITY_THRESHOLD)
            if score is None or score < SIMILARITY_THRESHOLD:
                pass  # Too different — must generate new recipe; skip cache and continue to LLM
            else:
                recipe_id = payload.get("recipe_id")
                if recipe_id:
                    cached_recipe = _load_recipe_from_db(int(recipe_id))
                    if cached_recipe:
                        query_intent = _extract_intent_keywords(title)
                        cached_intent = set()
                        if isinstance(payload, dict):
                            cached_intent = set(payload.get("intent_tags", []))
                        if query_intent and query_intent != cached_intent:
                            pass  # Different cooking goal — do NOT reuse; skip cache and continue to LLM
                        else:
                            return cached_recipe
    except Exception:
        # Vector errors must NEVER break recipe generation
        pass
    # ----------------------------------------

    if provider == "mock":
        recipe = _mock_generate(title)
        # validate via domain model (coerce if needed)
        return _validate_and_coerce(recipe)

    if provider == "openai":
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is missing.")

        client = OpenAI(api_key=settings.openai_api_key)
        system_prompt = _make_system_prompt()
        user_prompt = f"Create a recipe for: {title}"

        def _request(extra_note: str | None = None) -> dict[str, Any]:
            prompt = user_prompt if not extra_note else f"{user_prompt}\n{extra_note}"
            response = client.responses.create(
                model=settings.openai_model,
                input=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt},
                ],
            )
            text = response.output_text
            try:
                data = json.loads(text)
            except Exception as exc:
                logger.exception("[RECIPE] OpenAI returned invalid JSON. Raw output snippet: %s", (text or "")[:2000])
                raise RuntimeError(f"OpenAI returned invalid JSON: {exc}. Raw output (truncated): {(text or '')[:1000]}") from exc
            # Ensure new optional fields exist so old recipes still work
            data.setdefault("meta", None)
            data.setdefault("nutrition", None)
            data.setdefault("tags", None)
            data.setdefault("ai_context", {})
            # validate via domain model with coercion/cleanup
            try:
                return _validate_and_coerce(data)
            except ValidationError as ve:
                logger.exception("[RECIPE] Validation failed for OpenAI response. Raw output snippet: %s", (text or "")[:2000])
                raise ve

        try:
            return _request()
        except Exception:
            retry_note = "Your previous response was invalid. Return ONLY valid JSON and nothing else."
            try:
                return _request(retry_note)
            except Exception as exc:
                raise RuntimeError(f"Invalid recipe JSON: {exc}") from exc
    # Support ollama provider. provider may be "ollama" or "ollama:modelname"
    if provider.startswith("ollama"):
        # extract model if provided
        parts = provider.split(":", 1)
        model = parts[1] if len(parts) > 1 and parts[1] else settings.default_ollama_model
        if model not in SUPPORTED_OLLAMA_MODELS:
            raise RuntimeError(
                f"Model '{model}' is not supported for structured recipe generation. "
                f"Use one of: {', '.join(sorted(SUPPORTED_OLLAMA_MODELS))}"
            )
        system_prompt = _make_system_prompt()
        user_prompt = f"Create a recipe for: {title}"
        prompt = f"{system_prompt}\n{user_prompt}"

        # Try Python ollama client first, then fallback to subprocess CLI
        try:
            import ollama  # type: ignore

            try:
                client = ollama.Ollama()  # type: ignore
                # client.generate may differ by SDK; attempt common patterns
                if hasattr(client, "generate"):
                    out = client.generate(model=model, prompt=prompt)
                    # ollama-python GenerateResponse uses .response; older clients may use .text
                    text = out if isinstance(out, str) else (getattr(out, "response", None) or getattr(out, "text", None) or str(out))
                elif hasattr(client, "create"):
                    out = client.create(model=model, prompt=prompt)
                    text = out if isinstance(out, str) else (getattr(out, "response", None) or getattr(out, "text", None) or str(out))
                else:
                    raise RuntimeError("Unsupported ollama python client API")
            except Exception:
                # last-resort: call CLI
                raise
        except Exception:
            # Fallback to calling the ollama CLI
            from subprocess import run, CalledProcessError

            try:
                proc = run(
                    ["ollama", "run", model, prompt, "--format", "json"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    check=True,
                )
                text = proc.stdout.strip()
            except CalledProcessError as exc:
                raise RuntimeError(f"Ollama run failed: {exc.stderr}") from exc

        print("OLLAMA RAW OUTPUT:", (text or "")[:500])
        # parse JSON and validate (with coercion/retry)
        try:
            clean_json = _extract_json(text)
            clean_json = _clean_json_for_parse(clean_json)
            try:
                data = json.loads(clean_json)
            except Exception as exc:
                logger.exception("[RECIPE] Ollama returned invalid JSON after extraction. Raw output snippet: %s", (text or "")[:2000])
                raise RuntimeError(f"Ollama returned invalid JSON: {exc}. Raw output (truncated): {(text or '')[:1000]}") from exc
            data.setdefault("meta", None)
            data.setdefault("nutrition", None)
            data.setdefault("tags", None)
            data.setdefault("ai_context", {})
            try:
                return _validate_and_coerce(data)
            except ValidationError as ve:
                logger.exception("[RECIPE] Validation failed for Ollama response. Cleaned JSON snippet: %s", (clean_json or "")[:2000])
                raise ve
        except Exception as exc:
            # Attempt one more relaxed retry: try to salvage by cleaning text aggressively
            try:
                salvaged = _clean_json_for_parse(_extract_json(text))
                try:
                    data2 = json.loads(salvaged)
                except Exception as exc2:
                    logger.exception("[RECIPE] Ollama salvage attempt failed to parse JSON. Salvaged snippet: %s", (salvaged or "")[:2000])
                    raise RuntimeError(f"Invalid recipe JSON from ollama: {exc2}. Salvaged (truncated): {(salvaged or '')[:1000]}") from exc2
                data2.setdefault("meta", None)
                data2.setdefault("nutrition", None)
                data2.setdefault("tags", None)
                data2.setdefault("ai_context", {})
                try:
                    return _validate_and_coerce(data2)
                except ValidationError as ve2:
                    logger.exception("[RECIPE] Validation failed for Ollama salvaged JSON. Salvaged snippet: %s", (salvaged or "")[:2000])
                    raise ve2
            except Exception as exc2:
                logger.exception("[RECIPE] Ollama final salvage attempt failed. Raw output snippet: %s", (text or "")[:2000])
                raise RuntimeError(f"Invalid recipe JSON from ollama: {exc2}. Raw output (truncated): {(text or '')[:1000]}") from exc2

    raise RuntimeError(f"Unknown recipe generation provider: {provider}")

