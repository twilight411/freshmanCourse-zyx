"""Configurable OpenAI-compatible LLM provider for cross-model Text-to-SQL comparisons."""

from dataclasses import dataclass, field
import hashlib
from http.client import IncompleteRead
import json
import os
from pathlib import Path
import re
from threading import Event, Lock, local as thread_local
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _redact(text, api_key=""):
    if not isinstance(text, str):
        return ""
    safe = text.replace(api_key, "[redacted]") if api_key else text
    safe = re.sub(r"(?:sk|sess)-[A-Za-z0-9_*-]+", "[redacted]", safe, flags=re.I)
    return " ".join(safe.split())[:350]


def normalize_chat_url(base_url):
    url = (base_url or "").strip().rstrip("/")
    if not url:
        raise ValueError("base_url must not be empty")
    if url.endswith("/chat/completions"):
        return url
    return url + "/chat/completions"


@dataclass
class ModelConfig:
    name: str
    base_url: str
    api_key: str
    model: str
    token_param: str = "max_tokens"
    budgets: tuple[int, ...] = (4096, 8192)
    temperature: float | None = 0.0
    extra_body: dict = field(default_factory=dict)
    timeout_seconds: int = 180
    max_retries: int = 4
    strict_model_check: bool = False

    @property
    def chat_url(self):
        return normalize_chat_url(self.base_url)

    def public_identity(self):
        """Non-secret configuration fingerprint for checkpoints and CRN cache."""
        return {
            "name": self.name,
            "base_url": self.chat_url,
            "model": self.model,
            "token_param": self.token_param,
            "budgets": list(self.budgets),
            "temperature": self.temperature,
            "extra_body": self.extra_body,
        }

    def build_payload(self, messages, budget):
        payload = {
            "model": self.model,
            "messages": messages,
            self.token_param: budget,
            **self.extra_body,
        }
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        return payload

    @classmethod
    def from_file(cls, path, *, base_url=None, api_key=None, model=None, token_param=None,
                  temperature=None, reasoning_effort=None, name=None):
        raw = json.loads(Path(path).read_text(encoding="utf-8")) if path else {}
        resolved_base = base_url or os.getenv("LLM_BASE_URL") or raw.get("base_url") or ""
        resolved_key = api_key or os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or raw.get("api_key") or ""
        resolved_model = model or os.getenv("LLM_MODEL") or raw.get("model") or ""
        resolved_token_param = token_param or raw.get("token_param") or "max_tokens"
        budgets = tuple(int(b) for b in (raw.get("budgets") or (4096, 8192)))
        extra_body = dict(raw.get("extra_body") or {})
        if reasoning_effort:
            extra_body["reasoning_effort"] = reasoning_effort
        resolved_temp = raw.get("temperature", 0.0) if temperature is None else temperature
        resolved_name = name or raw.get("name") or re.sub(r"[^A-Za-z0-9._-]+", "-", resolved_model or "custom")
        return cls(
            name=resolved_name,
            base_url=resolved_base,
            api_key=resolved_key,
            model=resolved_model,
            token_param=resolved_token_param,
            budgets=budgets,
            temperature=resolved_temp,
            extra_body=extra_body,
            timeout_seconds=int(raw.get("timeout_seconds", 180)),
            max_retries=int(raw.get("max_retries", 4)),
            strict_model_check=bool(raw.get("strict_model_check", False)),
        )


class OpenAICompatClient:
    """Thread-safe OpenAI-compatible HTTP client usable across Direct, DAIL-SQL, MAC-SQL, and GrainSQL."""

    def __init__(self, config: ModelConfig):
        self.config = config
        self._opener = build_opener(NoRedirect())

    def call_once(self, messages, budget):
        if not self.config.api_key or self.config.api_key.startswith("REPLACE_"):
            raise ValueError("A valid api_key must be configured in model_config.local.json or --api-key.")
        body = self.config.build_payload(messages, budget)
        request = Request(
            self.config.chat_url,
            json.dumps(body, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Content-Type": "application/json",
            },
        )
        try:
            with self._opener.open(request, timeout=self.config.timeout_seconds) as response:
                payload = json.load(response)
            choice = payload["choices"][0]
            msg = choice.get("message") or {}
            content = msg.get("content")
            reason = choice.get("finish_reason")
            reported = str(payload.get("model") or self.config.model)
            if content is None and reason in {"length", "content_filter"}:
                content = ""
            if not isinstance(content, str):
                raise ValueError("Non-text provider response")
            if self.config.strict_model_check and reported != self.config.model and not reported.startswith(self.config.model + "-"):
                return {"status": "unexpected_model", "reported_model": reported}
            out = {
                "status": "response",
                "content": content,
                "finish_reason": reason,
                "reported_model": reported,
                "usage": payload.get("usage"),
            }
            if isinstance(msg.get("reasoning_content"), str):
                out["reasoning_content"] = msg["reasoning_content"]
            return out
        except HTTPError as error:
            details = {"status": "http_error", "http_status": error.code}
            with error:
                try:
                    err_body = json.loads(error.read(32768))
                except (ValueError, OSError, IncompleteRead):
                    return details
            err_obj = err_body.get("error") if isinstance(err_body, dict) else None
            if isinstance(err_obj, dict):
                if err_obj.get("code") is not None:
                    details["provider_code"] = _redact(str(err_obj["code"]), self.config.api_key)
                if err_obj.get("message") is not None:
                    details["provider_message"] = _redact(str(err_obj["message"]), self.config.api_key)
            return details
        except (URLError, TimeoutError, ConnectionError, IncompleteRead) as error:
            return {"status": "transport_error", "error_type": type(error).__name__}
        except (ValueError, IndexError, KeyError, TypeError, AttributeError):
            return {"status": "invalid_provider_response"}

    def complete_messages(self, messages, stop: Event | None = None):
        attempts = []
        item = {"status": "provider_stopped"}
        for budget in self.config.budgets:
            for retry in range(self.config.max_retries):
                if stop is not None and stop.is_set():
                    item = {"status": "provider_stopped"}
                    break
                item = self.call_once(messages, budget)
                attempts.append({
                    self.config.token_param: budget,
                    **{k: item[k] for k in ("status", "finish_reason", "usage", "http_status",
                                            "provider_code", "provider_message", "reported_model") if k in item},
                })
                http = item.get("http_status", 0)
                code = str(item.get("provider_code") or "").lower()
                msg = str(item.get("provider_message") or "").lower()
                quota_hit = any(
                    tok in code or tok in msg
                    for tok in ("insufficient_quota", "billing_hard_limit", "budget", "quota", "balance", "余额", "额度", "欠费")
                )
                fatal = (
                    item["status"] == "unexpected_model"
                    or http in (401, 402, 403, 404, 422)
                    or quota_hit
                )
                if fatal and stop is not None:
                    stop.set()
                transient = (
                    not quota_hit
                    and (
                        item["status"] in {"transport_error", "invalid_provider_response"}
                        or http in (408, 429)
                        or http >= 500
                    )
                )
                if fatal or not transient or retry == self.config.max_retries - 1:
                    break
                delay = min(30, 2 ** (retry + 1))
                if stop is not None:
                    if stop.wait(delay):
                        break
                else:
                    sleep(delay)
            if item.get("finish_reason") != "length" or (stop is not None and stop.is_set()):
                break
        return {**item, "generation_attempts": attempts}

    def generate_rsi(self, _key, prompt, question, schema, grounding, stop: Event | None = None):
        """Drop-in replacement for bird_dev2024_luna_legacy.generate used by Direct & GrainSQL."""
        source = {
            "question": question["question"],
            "question_evidence": question.get("evidence") or "",
            "schema": schema,
            **(grounding or {}),
        }
        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(source, ensure_ascii=False)},
        ]
        return self.complete_messages(messages, stop=stop)

    def probe(self):
        return self.call_once([{"role": "user", "content": "Reply with OK."}], min(self.config.budgets[0], 64))


class ModelRequestCache:
    """Exact-request CRN cache scoped to a specific ModelConfig identity."""

    def __init__(self, path: Path, config: ModelConfig):
        self.path = path
        self.config_id = config.public_identity()
        self._lock = Lock()
        self._entries = {}
        self._inflight = {}
        self._local = thread_local()
        self.hits = 0
        self.misses = 0
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            with path.open("rb+") as stream:
                while line := stream.readline():
                    start = stream.tell() - len(line)
                    if not line.endswith(b"\n"):
                        stream.seek(start)
                        stream.truncate()
                        break
                    row = json.loads(line)
                    self._entries[row["key"]] = (row["response"], row.get("elapsed_ms", 0))

    def request_key(self, prompt, question, schema, grounding):
        source = {
            "question": question["question"],
            "question_evidence": question.get("evidence") or "",
            "schema": schema,
            **(grounding or {}),
        }
        payload = {
            "config": self.config_id,
            "messages": [
                {"role": "system", "content": prompt},
                {"role": "user", "content": json.dumps(source, ensure_ascii=False, sort_keys=True)},
            ],
        }
        return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()

    def reset_saved_ms(self):
        self._local.saved_ms = 0

    def take_saved_ms(self):
        ms = getattr(self._local, "saved_ms", 0)
        self._local.saved_ms = 0
        return ms

    def wrap(self, generate_fn):
        def cached(key, prompt, question, schema, grounding):
            fingerprint = self.request_key(prompt, question, schema, grounding)
            while True:
                with self._lock:
                    if fingerprint in self._entries:
                        response, elapsed_ms = self._entries[fingerprint]
                        self.hits += 1
                        self._local.saved_ms = getattr(self._local, "saved_ms", 0) + elapsed_ms
                        return json.loads(json.dumps(response))
                    event = self._inflight.get(fingerprint)
                    if event is None:
                        event = Event()
                        self._inflight[fingerprint] = event
                        break
                event.wait()
            try:
                started = monotonic()
                response = generate_fn(key, prompt, question, schema, grounding)
                elapsed_ms = round((monotonic() - started) * 1000)
                if response.get("status") == "response" and response.get("finish_reason") == "stop":
                    with self._lock:
                        self._entries[fingerprint] = (response, elapsed_ms)
                        self.misses += 1
                        with self.path.open("a", encoding="utf-8", newline="\n") as stream:
                            stream.write(json.dumps({"key": fingerprint, "response": response,
                                                     "elapsed_ms": elapsed_ms}, ensure_ascii=False) + "\n")
                else:
                    with self._lock:
                        self.misses += 1
                return response
            finally:
                with self._lock:
                    self._inflight.pop(fingerprint, None)
                    event.set()
        return cached
