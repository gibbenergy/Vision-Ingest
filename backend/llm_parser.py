"""LLM-based parser (Brain - converts markdown to JSON)."""
import asyncio
import json
import re
from functools import cached_property
from typing import Dict, Any, Optional
from fastapi import HTTPException
from loguru import logger
import httpx
import ollama

from config import MAX_CONTEXT_WINDOW, TEMPLATES_DIR, list_templates, settings

# Browsers round numbers with more than 15 digits, such as account numbers. As text they stay exact
READER = json.JSONDecoder(parse_int=lambda digits: int(digits) if len(digits) <= 15 else digits)

# Before this version, Ollama always leaves out a part of a document that is too long, and doesn't say so
OLDEST_OLLAMA = (0, 12, 6)


def check_template(template_id: str):
    """Refuse anything that isn't a file in the templates folder, such as a path to another file."""
    if template_id not in {template["id"] for template in list_templates()}:
        raise HTTPException(400, "This document type doesn't exist.")


def is_empty(value) -> bool:
    """True if there is no information in it, however deep it goes. 0 and False are information."""
    if isinstance(value, dict):
        return all(is_empty(item) for item in value.values())
    if isinstance(value, list):
        return all(is_empty(item) for item in value)
    return value is None or value == ""


class LLMError(Exception):
    """The AI step failed. The message is shown to the user."""


class LLMParser:
    """Parse document markdown into structured JSON using Ollama LLM."""
    
    def __init__(self):
        """Initialize the parser."""
        self._template_cache: Dict[str, tuple[str, str]] = {}
        self._used: set[str] = set()  # AI models that may still be in graphics memory
    
    @cached_property
    def _client(self) -> ollama.AsyncClient:
        """The connection to Ollama. Kept, because making a new one takes a moment."""
        return ollama.AsyncClient(timeout=httpx.Timeout(settings.llm_timeout, connect=5))
    
    def _load_template(self, template_id: str) -> tuple[str, str]:
        """Load template schema and prompt for a given template ID."""
        check_template(template_id)
        if template_id in self._template_cache:
            return self._template_cache[template_id]
        
        schema_path = TEMPLATES_DIR / f"{template_id}.json"
        prompt_path = TEMPLATES_DIR / f"{template_id}.txt"
        
        # Load schema
        if schema_path.exists():
            schema = schema_path.read_text(encoding="utf-8")
        else:
            logger.warning(f"Template schema not found: {schema_path}")
            schema = '{"data": {}}'
        
        # Load prompt
        if prompt_path.exists():
            prompt = prompt_path.read_text(encoding="utf-8")
        else:
            logger.warning(f"Template prompt not found: {prompt_path}")
            prompt = "Extract the document data into the JSON schema provided."
        
        self._template_cache[template_id] = (schema, prompt)
        return schema, prompt
    
    async def parse_markdown(
        self, 
        markdown: str, 
        model: str = "gpt-oss:latest",
        template: str = "resume",
        context_window: int = settings.context_window
    ) -> Dict[str, Any]:
        """
        Parse document markdown into structured JSON using selected template.
        This is the "Brain" step - reasoning over clean text.
        The context window has to hold the whole document and the answer.
        """
        logger.info(f"Parsing markdown with LLM: {model}, template: {template}, context window: {context_window}")
        
        schema, template_prompt = self._load_template(template)
        self._used.add(model)
        
        prompt = f"""{template_prompt}

JSON Schema:
{schema}

Document Text:
{markdown}

Return ONLY the JSON object:"""

        response = await self._ask(model, prompt, context_window, format='json')
        if not response['message']['content'].strip() and response.get('done_reason') != 'length':
            # Older Ollama versions give gpt-oss models an empty answer when only JSON is allowed
            response = await self._ask(model, prompt, context_window, format='')
        return self._read_json(response)
    
    async def unload_models(self):
        """Make room for the OCR model. Ollama would keep an AI model in graphics memory for 5 more minutes."""
        used = set(self._used)
        names = used | {f"{model}:latest" for model in used}  # Ollama adds :latest to a name without a size
        try:
            for model in used:
                await self._send('POST', '/api/chat', model=model, messages=[], keep_alive=0, stream=False)
            for _ in range(50):  # it answers before the memory is free
                if not any(model['name'] in names for model in (await self._send('GET', '/api/ps'))['models']):
                    break
                await asyncio.sleep(0.1)
        except (httpx.HTTPError, ConnectionError, ollama.ResponseError) as e:
            logger.warning(f"The AI model may still be in graphics memory: {type(e).__name__}")
        self._used -= used
    
    def empty_fields(self, template: str, data: Dict[str, Any]) -> list[str]:
        """The fields of this document type for which nothing was found."""
        schema, _ = self._load_template(template)
        return [field for field in json.loads(schema) if is_empty(data.get(field))]
    
    async def _send(self, method: str, path: str, **body):
        """One request to Ollama. The chat() of its package can't send `truncate` and `shift` yet."""
        return (await self._client._request_raw(method, path, json=body or None)).json()
    
    async def _ask(self, model: str, prompt: str, context_window: int, format: str):
        """Ask Ollama, and turn every failure into a message for the user."""
        request = dict(
            model=model,
            messages=[{'role': 'user', 'content': prompt}],
            format=format,
            stream=False,
            options={'temperature': 0.0, 'num_ctx': context_window},
            truncate=False,  # refuse a document that is too long, instead of leaving out a part
            shift=False  # stop when the window is full, instead of forgetting the start
        )
        try:
            version = (await self._send('GET', '/api/version'))['version']
            if tuple(int(number) for number in re.findall(r'\d+', version)[:3]) < OLDEST_OLLAMA:
                raise LLMError(f"Ollama {version} would leave out parts of long documents. Update Ollama first.")
            return await self._send('POST', '/api/chat', **request)
        except (httpx.ConnectError, httpx.ConnectTimeout, ConnectionError):
            raise LLMError("Ollama isn't running. Start Ollama and try again.")
        except httpx.TimeoutException:
            minutes = round(settings.llm_timeout / 60)
            raise LLMError(f"The AI model took longer than {minutes} minutes. Try a smaller model or document.")
        except ollama.ResponseError as e:
            logger.error(f"Ollama answered with error {e.status_code}")
            if e.status_code == 404:
                raise LLMError(f"The AI model {model} isn't installed in Ollama.")
            if e.status_code == 400 and re.search(r'(exceeds|longer than) .*context', e.error):
                raise LLMError(await self._explain_too_long(request))
            raise LLMError("Ollama couldn't run this AI model. It may need more memory than you have.")
        except httpx.HTTPError as e:
            logger.error(f"The connection to Ollama failed: {type(e).__name__}")
            raise LLMError("The connection to Ollama was lost. Try again.")
    
    async def _explain_too_long(self, request: dict) -> str:
        """What to do about a document that is too long. Ollama has just refused this request."""
        model, chosen = request['model'], request['options']['num_ctx']
        # With `shift` on, its refusal has numbers: request (6340 tokens) exceeds the ... size (4096 tokens)
        numbers = []
        try:
            await self._send('POST', '/api/chat', **{**request, 'shift': True, 'options': {**request['options'], 'num_predict': 1}})
        except ollama.ResponseError as e:
            numbers = [int(number) for number in re.findall(r'\((\d+) tokens\)', e.error)]
        except (httpx.HTTPError, ConnectionError):
            pass  # then the message has no numbers
        needed, room = numbers if len(numbers) == 2 else (0, chosen)
        
        size = f" It needs {needed:,}, and room for the answer as well." if needed else ""
        if room < chosen:
            return f"This document is too long for {model}, which can only hold {room:,} tokens.{size} Choose another AI model."
        larger = chosen * 2
        while larger < needed * 1.5:
            larger *= 2
        larger = min(larger, MAX_CONTEXT_WINDOW)
        advice = f"Choose {larger:,} or more." if larger > chosen else "Split it into smaller files."
        return f"This document doesn't fit in the context window of {chosen:,} tokens.{size} {advice}"
    
    def _read_json(self, response) -> Dict[str, Any]:
        """Get the JSON out of the answer. An unusable answer is an error, never an empty result."""
        if response.get('done_reason') == 'length':
            raise LLMError("The AI's answer was cut off because it was too long. Try a larger context window.")
        
        result = response['message']['content']
        logger.info(f"LLM response length: {len(result)} chars")
        
        # Some models think out loud first, and may use brackets while doing so
        result = re.sub(r'<think>.*?</think>', '', result, flags=re.DOTALL)
        
        # Read from the first bracket, and ignore any text before and after the JSON
        start = re.search(r'[{\[]', result)
        try:
            parsed = READER.raw_decode(result, start.start())[0] if start else None
        except json.JSONDecodeError:
            parsed = None
        if not isinstance(parsed, dict) or not parsed:
            logger.error("The LLM response isn't usable JSON")
            raise LLMError("The AI's answer couldn't be used. Try again, or choose another AI model.")
        return parsed


# Global instance
llm_parser: Optional[LLMParser] = None


def get_llm_parser() -> LLMParser:
    """Get the global LLM parser instance."""
    global llm_parser
    if llm_parser is None:
        llm_parser = LLMParser()
    return llm_parser
