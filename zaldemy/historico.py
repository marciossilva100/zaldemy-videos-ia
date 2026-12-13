"""Histórico de quizzes publicados, separado por idioma, e checagem de repetição."""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from datetime import date
from pathlib import Path

from .config import RAIZ

log = logging.getLogger(__name__)

ARQUIVO_PADRAO = RAIZ / "data" / "historico.json"
PUBLICADOS = RAIZ / "tiktok" / "posted.json"


def normalizar(texto: str) -> str:
    """Minúsculas, sem acentos, sem pontuação e com espaços simples. "I'm full" -> "im full"."""
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    texto = texto.lower().replace("’", "").replace("'", "")
    texto = re.sub(r"[^\w\s]", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def palavras_do_quiz(conteudo: dict) -> list[str]:
    """Palavra principal + as duas 'outras', já normalizadas."""
    palavras = [normalizar(conteudo.get("palavra", ""))]
    for o in conteudo.get("outras", []) or []:
        palavras.append(normalizar(o.get("en", "")))
    return palavras


def palavras_publicadas(caminho: Path = PUBLICADOS) -> set[str]:
    """Palavras de todos os quizzes já publicados no TikTok (nunca podem voltar, mesmo se o dia for excluído)."""
    if not Path(caminho).exists():
        return set()
    try:
        dados = json.loads(Path(caminho).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    usadas = set()
    for item in dados.values():
        if item.get("privado"):
            continue
        for p in item.get("palavras", []) or []:
            usadas.add(normalizar(p))
    usadas.discard("")
    return usadas


class Historico:
    def __init__(self, caminho: Path = ARQUIVO_PADRAO, publicados: Path | None = None):
        self.caminho = Path(caminho)
        # Lista de publicações do TikTok: só acompanha o histórico de verdade (não os de teste).
        self.publicados = publicados or (PUBLICADOS if self.caminho == ARQUIVO_PADRAO else None)
        if self.caminho.exists():
            with open(self.caminho, encoding="utf-8") as f:
                self.dados = json.load(f)
        else:
            self.dados = {}

    def entradas(self, idioma: str, excluir_data: str | None = None) -> list[dict]:
        itens = self.dados.get(idioma, [])
        return [e for e in itens if not excluir_data or e.get("data") != excluir_data or e.get("refeito")]

    def palavras_usadas(self, idioma: str, excluir_data: str | None = None) -> set[str]:
        usadas = set()
        for e in self.entradas(idioma, excluir_data):
            usadas.add(normalizar(e.get("palavra", "")))
            for o in e.get("outras", []) or []:
                usadas.add(normalizar(o))
        usadas.discard("")
        return usadas

    def cenarios_recentes(self, idioma: str, n: int = 10, excluir_data: str | None = None) -> list[str]:
        com_cenario = [e for e in self.entradas(idioma, excluir_data) if e.get("cenario")]
        com_cenario.sort(key=lambda e: e.get("data") or "")
        return [e["cenario"] for e in com_cenario[-n:]]

    def ultimo_visual(self, idioma: str, antes_de: str) -> str | None:
        """Visual do banner 3 do dia publicado mais recente antes de `antes_de` (AAAA-MM-DD)."""
        anteriores = [e for e in self.entradas(idioma) if e.get("data") and e["data"] < antes_de and e.get("visual")]
        if not anteriores:
            return None
        return max(anteriores, key=lambda e: e["data"])["visual"]

    def registrar(self, idioma: str, dia: date, conteudo: dict) -> None:
        """Grava o quiz do dia. Se o dia foi refeito, o quiz anterior continua no histórico
        (marcado como "refeito"), porque ele pode já ter sido publicado."""
        data_txt = dia.isoformat()
        lista = self.dados.get(idioma, [])
        for e in lista:
            if e.get("data") == data_txt:
                e["refeito"] = True
        lista.append({
            "data": data_txt,
            "palavra": conteudo["palavra"],
            "outras": [o["en"] for o in conteudo.get("outras", [])],
            "cenario": conteudo.get("cenario", ""),
            "visual": conteudo.get("banner3", {}).get("visual", ""),
        })
        self.dados[idioma] = lista
        self.salvar()
        log.info("[%s] Histórico atualizado com '%s'", idioma, conteudo["palavra"])

    def palavras_proibidas(self, idioma: str) -> set[str]:
        """Palavras do histórico + palavras já publicadas no TikTok."""
        extra = palavras_publicadas(self.publicados) if self.publicados else set()
        return self.palavras_usadas(idioma) | extra

    def excluir_dia(self, data_txt: str) -> int:
        """Apaga do histórico todos os quizzes da data (em todos os idiomas). Devolve quantos apagou."""
        apagados = 0
        for idioma, lista in self.dados.items():
            nova = [e for e in lista if e.get("data") != data_txt]
            apagados += len(lista) - len(nova)
            self.dados[idioma] = nova
        if apagados:
            self.salvar()
        return apagados

    def salvar(self) -> None:
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.caminho.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.dados, f, ensure_ascii=False, indent=2)
        tmp.replace(self.caminho)


def checar_repeticao(conteudo: dict, usadas: set[str], cenarios_recentes: list[str]) -> list[str]:
    """Lista os problemas de repetição (vazia se estiver tudo certo)."""
    problemas = []
    palavras = palavras_do_quiz(conteudo)
    rotulos = ["palavra principal"] + [f"outras[{i}]" for i in range(len(palavras) - 1)]
    for rotulo, p in zip(rotulos, palavras):
        if p and p in usadas:
            problemas.append(f"A {rotulo} '{p}' já foi usada em outro dia. Escolha outra.")
    vistas = set()
    for p in palavras:
        if p and p in vistas:
            problemas.append(f"A palavra '{p}' aparece mais de uma vez no mesmo quiz.")
        vistas.add(p)
    cen = normalizar(conteudo.get("cenario", ""))
    if cen and cen in {normalizar(c) for c in cenarios_recentes}:
        problemas.append(f"O cenário '{conteudo.get('cenario')}' foi usado recentemente. Escolha outro cenário.")
    return problemas
