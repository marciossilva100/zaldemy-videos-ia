"""Coisas comuns aos robôs de navegador (TikTok e Meta) e à API:
- conferência da legenda (sem domínios/URLs externos);
- argumentos do Chrome (idioma; desliga o aviso e o sinalizador de automação do Playwright);
- pausas aleatórias entre etapas e digitação caractere a caractere.
"""
from __future__ import annotations

import logging
import random
import re
import time

log = logging.getLogger("tiktok")

# Chrome do robô: janela visível, perfil persistente. Remove a flag --enable-automation e desativa o recurso
# AutomationControlled (tira a barra "controlado por software automatizado" e o navigator.webdriver).
ARGS_CHROME = ["--lang=pt-BR", "--disable-blink-features=AutomationControlled"]
IGNORAR_ARGS_CHROME = ["--enable-automation"]

# Algo com cara de domínio ou de link.
PADRAO_LINK = re.compile(r"https?://|www\.|\b[\w-]+\.(?:io|com|net|ai|app|br|org|me|co|ly|gg|tv)\b", re.I)

# Só a descrição do Facebook pode ter os links do próprio Zaldemy ("Link na descrição").
LINKS_PERMITIDOS = {
    "facebook": [r"https://play\.google\.com/store/apps/details\?id=com\.zaldemy\.app", r"\bzaldemy\.com\b"],
}


def links_na_legenda(texto: str, rede: str) -> list[str]:
    """Domínios/URLs proibidos encontrados na legenda (lista vazia = ok)."""
    limpo = texto
    for permitido in LINKS_PERMITIDOS.get(rede, []):
        limpo = re.sub(permitido, " ", limpo, flags=re.I)
    achados = []
    for m in PADRAO_LINK.finditer(limpo):
        ini, fim = m.start(), m.end()
        while ini > 0 and not limpo[ini - 1].isspace():
            ini -= 1
        while fim < len(limpo) and not limpo[fim].isspace():
            fim += 1
        achados.append(limpo[ini:fim])
    return achados


def legenda_ok(texto: str, rede: str) -> bool:
    achados = links_na_legenda(texto, rede)
    if achados:
        log.error("Legenda do %s com domínio/URL (%s): NÃO vou publicar. Corrija o texto e tente de novo.",
                  rede, ", ".join(achados))
        return False
    return True


def pausa(minimo: float = 1.5, maximo: float = 4.0, page=None) -> None:
    """Espera um tempo aleatório entre duas ações."""
    s = random.uniform(minimo, maximo)
    if page is not None:
        page.wait_for_timeout(int(s * 1000))
    else:
        time.sleep(s)


def digitar(page, texto: str) -> None:
    """Digita o texto um caractere por vez, com atraso aleatório entre teclas (Enter para quebrar linha)."""
    for ch in texto:
        if ch == "\n":
            page.keyboard.press("Enter")
        elif ch.isascii():
            page.keyboard.type(ch)
        else:
            page.keyboard.insert_text(ch)  # acentos e emojis
        page.wait_for_timeout(random.randint(25, 90))
        if ch in " \n" and random.random() < 0.08:
            page.wait_for_timeout(random.randint(200, 600))


def intervalo_entre_redes(rede: str, dry_run: bool, minimo_min: float = 3, maximo_min: float = 7) -> None:
    """Alguns minutos entre uma rede e outra (nada no modo teste)."""
    if dry_run:
        return
    s = random.uniform(minimo_min * 60, maximo_min * 60)
    log.info("Esperando %d min %02d s antes de publicar no %s", s // 60, s % 60, rede)
    time.sleep(s)
