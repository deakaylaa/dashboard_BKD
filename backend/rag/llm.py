"""Pembungkus tipis untuk Groq chat completions, dengan retry untuk kuota/gangguan."""
import logging
import os
import time

from groq import APIConnectionError, APIStatusError, BadRequestError, Groq, RateLimitError

from .config import GROQ_FALLBACK_MODEL, GROQ_MODEL

log = logging.getLogger(__name__)

_client = None

MAX_WAIT = 10        # detik: tunggu 429 paling lama segini; lebih dari itu biasanya kuota harian
GIVE_UP_WAIT = 20    # bila Groq minta menunggu lebih lama dari ini, jangan menunggu: gagal cepat


def _get_client() -> Groq:
    global _client
    if _client is None:
        key = os.getenv("GROQ_API_KEY")
        if not key:
            raise RuntimeError("GROQ_API_KEY belum diisi di backend/.env")
        # max_retries=0: retry diatur di chat() saja. Dulu SDK ikut mengulang sendiri (menunggu
        # diam-diam) di dalam retry kita, sehingga satu 429 bisa memakan belasan detik.
        _client = Groq(api_key=key, timeout=30, max_retries=0)
    return _client


def _retry_after(e: RateLimitError, attempt: int) -> float:
    try:
        wait = float(e.response.headers.get("retry-after", 0) or 0)
    except (TypeError, ValueError):
        wait = 0.0
    return wait or 5 * 2 ** attempt


def _failed_generation(e: BadRequestError) -> str | None:
    """Ambil teks mentah model dari error 400 `json_validate_failed` milik Groq.

    Di mode JSON, Groq menolak keluaran yang bukan JSON valid dengan HTTP 400 dan menaruh teks
    mentahnya di `failed_generation`. Itu bukan kegagalan teknis: kembalikan teksnya agar pemanggil
    bisa meminta model mengulang, alih-alih menjatuhkan seluruh request.
    """
    body = getattr(e, "body", None)
    err = body.get("error", body) if isinstance(body, dict) else {}
    if isinstance(err, dict) and err.get("code") == "json_validate_failed":
        return str(err.get("failed_generation") or "").strip() or None
    return None


def chat(messages: list[dict], *, json_mode: bool = False, max_tokens: int = 1500,
         temperature: float = 0.1, retries: int = 4, model: str | None = None) -> str:
    model = model or GROQ_MODEL
    client = _get_client()
    for attempt in range(retries):
        last = attempt == retries - 1
        kwargs = dict(model=model, messages=messages, temperature=temperature,
                      max_completion_tokens=max_tokens)
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if model.startswith("openai/gpt-oss"):
            kwargs["extra_body"] = {"reasoning_effort": "low"}  # jawaban lebih cepat, hemat token
        try:
            res = client.chat.completions.create(**kwargs)
            text = (res.choices[0].message.content or "").strip()
            if text:
                return text
            # Kosong biasanya berarti token habis untuk "berpikir": naikkan batasnya
            max_tokens *= 2
            if last:
                raise RuntimeError("Model mengembalikan jawaban kosong")
        except RateLimitError as e:
            # Kuota dihitung per model: pindah ke model cadangan lebih cepat daripada menunggu.
            if GROQ_FALLBACK_MODEL and model != GROQ_FALLBACK_MODEL:
                log.warning("Groq 429 di %s, pindah ke %s", model, GROQ_FALLBACK_MODEL)
                model = GROQ_FALLBACK_MODEL
                continue
            wait = _retry_after(e, attempt)
            if last or wait > GIVE_UP_WAIT:
                raise
            log.warning("Groq 429 di %s, coba lagi dalam %.0f detik", model, wait)
            time.sleep(min(wait, MAX_WAIT))
        except BadRequestError as e:
            raw = _failed_generation(e) if json_mode else None
            if raw is not None:
                log.warning("Groq json_validate_failed di %s: model tidak membalas JSON", model)
                return raw  # bukan JSON; pemanggil (planner) yang memutuskan mengulang
            raise
        except (APIConnectionError, APIStatusError) as e:
            code = getattr(e, "status_code", None)
            if last or (code is not None and code < 500):
                raise
            time.sleep(3 * (attempt + 1))
    raise RuntimeError("tidak seharusnya sampai sini")
