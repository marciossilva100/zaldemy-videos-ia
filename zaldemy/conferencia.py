"""Confere, com reconhecimento de fala, se um trecho gravado "em inglês" saiu mesmo em inglês.

Quem decide é o Google Speech-to-Text (inglês, com português e espanhol como alternativas). A transcrição
da ElevenLabs só é usada se o Google estiver indisponível: nos testes ela "ouviu" inglês num áudio lido
em português, então não serve como segunda opinião.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import wave
from pathlib import Path

import requests

log = logging.getLogger(__name__)

PASTA_INGLES = Path(__file__).resolve().parent.parent / "assets" / "ingles"
REGISTRO = PASTA_INGLES / "conferidos.json"


def _ler_registro() -> dict:
    try:
        return json.loads(REGISTRO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _gravar_registro(d: dict) -> None:
    REGISTRO.parent.mkdir(parents=True, exist_ok=True)
    REGISTRO.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def _google(wav: Path) -> dict | None:
    chave = os.environ.get("GOOGLE_TTS_API_KEY", "").strip()
    if not chave:
        return None
    with wave.open(str(wav)) as w:
        taxa = w.getframerate()
    corpo = {"config": {"encoding": "LINEAR16", "sampleRateHertz": taxa, "languageCode": "en-US",
                        "alternativeLanguageCodes": ["pt-BR", "es-US"]},
             "audio": {"content": base64.b64encode(wav.read_bytes()).decode()}}
    try:
        r = requests.post("https://speech.googleapis.com/v1p1beta1/speech:recognize", json=corpo,
                          headers={"X-Goog-Api-Key": chave}, timeout=60)
    except requests.RequestException as e:
        log.info("Conferência (Google) indisponível: %s", type(e).__name__)
        return None
    if r.status_code != 200:
        log.info("Conferência (Google) indisponível: %s", r.status_code)
        return None
    res = r.json().get("results", [])
    if not res:
        return {"servico": "google", "idioma": "", "texto": "", "ingles": False}
    idioma = (res[0].get("languageCode") or "").lower()
    texto = " ".join(x["alternatives"][0].get("transcript", "") for x in res).strip()
    return {"servico": "google", "idioma": idioma, "texto": texto, "ingles": idioma.startswith("en")}


def _elevenlabs(wav: Path) -> dict | None:
    from zaldemy.tts import chaves_elevenlabs
    for chave in chaves_elevenlabs():
        try:
            with open(wav, "rb") as a:
                r = requests.post("https://api.elevenlabs.io/v1/speech-to-text", headers={"xi-api-key": chave},
                                  data={"model_id": "scribe_v1"}, files={"file": (wav.name, a, "audio/wav")},
                                  timeout=90)
        except requests.RequestException:
            continue
        if r.status_code == 200:
            d = r.json()
            idioma = (d.get("language_code") or "").lower()
            return {"servico": "elevenlabs", "idioma": idioma, "texto": (d.get("text") or "").strip(),
                    "ingles": idioma in ("en", "eng")}
    return None


def conferir_ingles(wav: Path, esperado: str) -> dict:
    """{"ok": bool | None, "detalhes": [...]}; ok=None quando nenhum serviço pôde conferir."""
    registro = _ler_registro()
    if wav.name in registro:
        return registro[wav.name]
    detalhes = []
    ok = None
    for servico in (_google, _elevenlabs):
        r = servico(wav)
        if r is None:
            continue
        detalhes.append(r)
        ok = bool(r["ingles"])
        break  # o primeiro serviço que responder decide
    resultado = {"ok": ok, "esperado": esperado, "detalhes": detalhes}
    if ok is not None:
        registro[wav.name] = resultado
        _gravar_registro(registro)
    return resultado


def esquecer(wav: Path) -> None:
    registro = _ler_registro()
    if registro.pop(wav.name, None) is not None:
        _gravar_registro(registro)
