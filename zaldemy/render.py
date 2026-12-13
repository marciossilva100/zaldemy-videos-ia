"""Renderização dos banners: Jinja2 preenche os templates HTML e o Playwright tira o screenshot."""
from __future__ import annotations

import html
import logging
import re
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .config import RAIZ

log = logging.getLogger(__name__)

TEMPLATES = RAIZ / "templates"
ASSETS = RAIZ / "assets"


def escolher_paletas(cfg: dict, dia: date) -> tuple[dict, dict]:
    """Par de cores (banner 1, banner 2) pelo dia do ano. Nunca são iguais."""
    paleta = cfg["cores"]["paleta"]
    n = len(paleta)
    dia_ano = dia.timetuple().tm_yday
    i1 = dia_ano % n
    passo = 1 + (dia_ano // n) % (n - 1)
    i2 = (i1 + passo) % n
    return paleta[i1], paleta[i2]


def _negrito(texto: str) -> str:
    """Escapa o texto e converte **trecho** em <b>trecho</b>."""
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(texto))


_EMOJI_RE = re.compile(
    "((?:[🇦-🇿]{2})|(?:[🀀-🫿←-⇿⌀-⏿☀-➿⬀-⯿][️]?))"
)


def _emoji(texto_html: str) -> str:
    """Troca cada emoji por um <img> SVG do Noto (assets/emoji/<codigo>.svg).

    O Chromium headless não desenha fontes de emoji coloridas de forma confiável,
    por isso usamos imagens. Sem o SVG, o emoji fica como texto.
    """
    pasta = ASSETS / "emoji"

    def trocar(m: re.Match) -> str:
        codigo = "-".join(f"{ord(ch):x}" for ch in m.group(1) if ch != "️")
        svg = pasta / f"{codigo}.svg"
        if svg.exists():
            return f'<img class="emoji" src="{svg.resolve().as_uri()}" alt="">'
        log.warning("Emoji sem SVG em assets/emoji: %s (%s.svg)", m.group(1), codigo)
        return f'<span class="emoji-txt">{m.group(1)}</span>'

    return _EMOJI_RE.sub(trocar, texto_html)


_PONTUACAO = {
    "“": "pq-abre", "”": "pq-fecha", ".": "p-ponto", ",": "p-ponto", ":": "p-ponto", "?": "p-int", "!": "p-int",
}


def _pontuacao(texto_html: str) -> str:
    """Aproxima aspas e pontuação das letras, como no visual de referência.

    Só mexe em texto fora de tags HTML.
    """
    partes = re.split(r"(<[^>]+>)", texto_html)
    for i, parte in enumerate(partes):
        if parte.startswith("<"):
            continue
        partes[i] = "".join(
            f'<span class="{_PONTUACAO[ch]}">{ch}</span>' if ch in _PONTUACAO else ch for ch in parte
        )
    return "".join(partes)


def _frase_html(frase: str, palavra: str) -> str:
    """Frase entre aspas curvas com a palavra-pegadinha destacada."""
    frase = frase.strip().strip('"“”').replace("'", "’")
    esc = html.escape(frase)
    padrao = re.compile(r"(?<![\w])(" + re.escape(html.escape(palavra)) + r")(?![\w])", re.IGNORECASE)
    esc, n = padrao.subn(r'<span class="pegadinha">\1</span>', esc, count=1)
    if n == 0:
        log.warning("A palavra '%s' não foi encontrada na frase '%s'", palavra, frase)
    return _pontuacao(f"“{esc}”")


def _arquivo_tela(nome: str | None) -> str | None:
    """URI do print cru de assets/telas/<nome>.png|jpg|webp, se existir."""
    if not nome:
        return None
    pasta = ASSETS / "telas"
    for ext in (".png", ".jpg", ".jpeg", ".webp"):
        p = pasta / f"{nome}{ext}"
        if p.exists():
            return p.resolve().as_uri()
    return None


def preparar_contexto(cfg: dict, idioma: str, conteudo: dict, dia: date) -> dict:
    t = cfg["textos"][idioma]
    p1, p2 = escolher_paletas(cfg, dia)
    env_css = Environment(autoescape=False)
    assets_uri = ASSETS.resolve().as_uri()
    css_base = env_css.from_string((TEMPLATES / "base.css").read_text(encoding="utf-8")).render(
        assets=assets_uri, cores=cfg["cores"]
    )

    badge = ASSETS / f"badge_{idioma}.png"
    if badge.exists():
        badge_uri = badge.resolve().as_uri()
    else:
        badge_uri = None
        log.warning("[%s] %s não existe: usando o selo de fallback em CSS", idioma, badge.name)

    tela = conteudo.get("banner3", {}).get("tela")
    tela_print = _arquivo_tela(tela)
    if tela and not tela_print:
        log.info("[%s] Print 'assets/telas/%s' não existe: usando phone_treino.png", idioma, tela)

    return {
        "c": conteudo,
        "t": t,
        "lang_html": t.get("lang_html", idioma),
        "cores": cfg["cores"],
        "p1": p1,
        "p2": p2,
        "assets": assets_uri,
        "css_base": css_base,
        "fit_js": (TEMPLATES / "fit.js").read_text(encoding="utf-8"),
        "frase_html": _frase_html(conteudo["frase"], conteudo["palavra"]),
        "pergunta_html": _pontuacao(html.escape(conteudo["pergunta"])),
        "comente_html": _emoji(html.escape(t["comente_ab"])),
        "correcao_html": _pontuacao(_negrito(conteudo["correcao"])),
        "salve_html": _emoji(_pontuacao(html.escape(t["salve"]))),
        "resposta_html": _pontuacao(html.escape(t["resposta_label"]))
        + ' <span class="valor">' + _pontuacao(html.escape(conteudo["resposta_titulo"])) + "</span>",
        "titulo1_html": _pontuacao(html.escape(conteudo["banner3"]["titulo_1"])),
        "titulo2_html": _pontuacao(html.escape(conteudo["banner3"]["titulo_2"])),
        "gratis_html": _negrito(t["finais"]["tiktok"]["banner"]),
        "badge": badge_uri,
        "tela_print": tela_print,
    }


def renderizar_banners(cfg: dict, idioma: str, conteudo: dict, dia: date, pasta: Path) -> list[Path]:
    """Gera banner1..3.html e banner1..3.png em `pasta`. Retorna os PNGs."""
    from playwright.sync_api import sync_playwright

    env = Environment(loader=FileSystemLoader(str(TEMPLATES)), autoescape=select_autoescape(["html"]))
    ctx = preparar_contexto(cfg, idioma, conteudo, dia)
    pasta.mkdir(parents=True, exist_ok=True)

    htmls = []
    for i in (1, 2, 3):
        destino = pasta / f"banner{i}.html"
        destino.write_text(env.get_template(f"banner{i}.html").render(**ctx), encoding="utf-8")
        htmls.append(destino)
    # Banner 3 de cada rede: muda só o final ("Link na bio", "Link na descrição")
    variantes = []
    for rede, fim in cfg["textos"][idioma]["finais"].items():
        if rede == "tiktok":
            continue
        destino = pasta / f"banner3_{rede}.html"
        destino.write_text(env.get_template("banner3.html").render(**{**ctx, "gratis_html": _negrito(fim["banner"])}),
                           encoding="utf-8")
        variantes.append(destino)

    pngs = []
    with sync_playwright() as pw:
        navegador = pw.chromium.launch()
        try:
            pagina = navegador.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1)
            for i, arq in enumerate(htmls, start=1):
                pagina.goto(arq.resolve().as_uri(), wait_until="load")
                pagina.evaluate("document.fonts.ready.then(() => true)")
                pagina.wait_for_function("window.__fitDone === true", timeout=15000)
                estourou = pagina.eval_on_selector_all("[data-fit-estourou]", "els => els.map(e => e.textContent.trim())")
                if estourou:
                    log.warning("[%s] banner%d: texto não coube nem no tamanho mínimo: %s", idioma, i, estourou)
                png = pasta / f"banner{i}.png"
                pagina.screenshot(path=str(png), full_page=False)
                pngs.append(png)
            for arq in variantes:
                pagina.goto(arq.resolve().as_uri(), wait_until="load")
                pagina.evaluate("document.fonts.ready.then(() => true)")
                pagina.wait_for_function("window.__fitDone === true", timeout=15000)
                pagina.screenshot(path=str(arq.with_suffix(".png")), full_page=False)
        finally:
            navegador.close()
    log.info("[%s] Banners renderizados em %s", idioma, pasta)
    return pngs
