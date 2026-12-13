"""Bot do Telegram (API HTTP oficial) usado para aprovar os vídeos antes de publicar.

O token fica no .env (TELEGRAM_BOT_TOKEN). O chat autorizado fica em TELEGRAM_CHAT_ID; se ainda não
existir, o primeiro /start recebido define o chat e é gravado no .env.
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

import requests

try:  # usa os certificados do Windows (a lista do requests não reconhece a cadeia desta rede)
    import truststore
    truststore.inject_into_ssl()
except Exception:
    pass

RAIZ = Path(__file__).resolve().parent.parent
ENV = RAIZ / ".env"
log = logging.getLogger("tiktok")


class ErroTelegram(Exception):
    pass


def _carregar_env() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(ENV, override=False)
    except Exception:
        pass


def token() -> str:
    _carregar_env()
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


def chat_id() -> str:
    _carregar_env()
    return os.environ.get("TELEGRAM_CHAT_ID", "").strip()


def configurado() -> bool:
    return bool(token())


def gravar_chat_id(valor: str) -> None:
    texto = ENV.read_text(encoding="utf-8") if ENV.exists() else ""
    if re.search(r"^TELEGRAM_CHAT_ID=", texto, re.M):
        texto = re.sub(r"^TELEGRAM_CHAT_ID=.*$", f"TELEGRAM_CHAT_ID={valor}", texto, flags=re.M)
    else:
        texto = texto.rstrip("\n") + f"\nTELEGRAM_CHAT_ID={valor}\n"
    ENV.write_text(texto, encoding="utf-8")
    os.environ["TELEGRAM_CHAT_ID"] = str(valor)


def api(metodo: str, limite_http: float = 40, arquivos: dict | None = None, **dados):
    tok = token()
    if not tok:
        raise ErroTelegram("TELEGRAM_BOT_TOKEN não está no .env")
    url = f"https://api.telegram.org/bot{tok}/{metodo}"
    try:
        if arquivos:
            form = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in dados.items()}
            r = requests.post(url, data=form, files=arquivos, timeout=limite_http)
        else:
            r = requests.post(url, json=dados, timeout=limite_http)
    except requests.RequestException as e:
        # a mensagem de erro do requests traz a URL, que contém o token: não repassa
        raise ErroTelegram(f"Falha de conexão com o Telegram ({type(e).__name__})") from None
    d = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if not d.get("ok"):
        raise ErroTelegram(f"Telegram respondeu {r.status_code}: {d.get('description', r.text[:200])}")
    return d["result"]


def teclado(botoes: list[list[tuple[str, str]]]) -> dict:
    return {"inline_keyboard": [[{"text": t, "callback_data": c} for t, c in linha] for linha in botoes]}


def enviar_texto(texto: str, **extra) -> dict | None:
    if not chat_id():
        return None
    return api("sendMessage", chat_id=chat_id(), text=texto, **extra)


def enviar_video(video: Path, legenda: str, botoes: dict | None = None) -> dict:
    if not chat_id():
        raise ErroTelegram("Ainda não sei o seu chat: mande /start para o bot no Telegram.")
    dados = {"chat_id": chat_id(), "caption": legenda[:1024], "supports_streaming": "true"}
    if botoes:
        dados["reply_markup"] = botoes
    with open(video, "rb") as f:
        return api("sendVideo", limite_http=180, arquivos={"video": (video.name, f, "video/mp4")}, **dados)


def responder_botao(callback_id: str, texto: str) -> None:
    try:
        api("answerCallbackQuery", callback_query_id=callback_id, text=texto[:190])
    except ErroTelegram as e:
        log.warning("Não consegui responder o botão: %s", e)


def trocar_botoes(message_id: int, botoes: dict | None) -> None:
    try:
        api("editMessageReplyMarkup", chat_id=chat_id(), message_id=message_id,
            reply_markup=botoes or {"inline_keyboard": []})
    except ErroTelegram as e:
        if "not modified" not in str(e):
            log.warning("Não consegui trocar os botões: %s", e)


def novidades(offset: int | None, espera: int = 25) -> list[dict]:
    """getUpdates com espera longa (o Telegram segura a conexão até chegar algo)."""
    dados = {"timeout": espera, "allowed_updates": ["message", "callback_query"]}
    if offset is not None:
        dados["offset"] = offset
    return api("getUpdates", limite_http=espera + 15, **dados)
