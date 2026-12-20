"""Histórico dos vídeos gerados, separado por idioma, e checagem de repetição."""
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


def limpar_destaque(texto: str) -> str:
    """Tira as marcas de destaque (** **) de um texto de banner."""
    return re.sub(r"\s+", " ", (texto or "").replace("**", "")).strip()


def chaves_do_conteudo(conteudo: dict) -> list[str]:
    """O que não pode se repetir em outro dia, já normalizado.

    "frases": as 3 frases em inglês. "metodo": a frase do cartão (verso). Quiz antigo: palavra + outras.
    """
    formato = conteudo.get("formato")
    if formato == "frases":
        brutas = [f.get("en", "") for f in conteudo.get("frases", []) or [] if isinstance(f, dict)]
    elif formato == "metodo":
        brutas = [(conteudo.get("como_funciona") or {}).get("verso", "")]
    else:
        brutas = [conteudo.get("palavra", "")] + [o.get("en", "") for o in conteudo.get("outras", []) or []]
    return [normalizar(b) for b in brutas]


# Nome antigo, mantido para quem ainda chama.
palavras_do_quiz = chaves_do_conteudo


def tema_do_conteudo(conteudo: dict) -> str:
    """Assunto do vídeo: a situação (formato "frases") ou o tema (formato "metodo")."""
    if conteudo.get("formato") == "frases":
        return conteudo.get("situacao", "")
    return conteudo.get("tema", "") or conteudo.get("cenario", "")


def rotulo_do_conteudo(conteudo: dict) -> str:
    """Nome curto do vídeo para mensagens e registros (o título, sem as marcas)."""
    return limpar_destaque(conteudo.get("titulo", "")) or conteudo.get("palavra", "") or "?"


def registro_de_publicacao(conteudo: dict) -> list[str]:
    """Lista gravada nos registros de publicação: rótulo + frases que não podem voltar."""
    if conteudo.get("formato") == "frases":
        chaves = [f.get("en", "") for f in conteudo.get("frases", []) or [] if isinstance(f, dict)]
    elif conteudo.get("formato") == "metodo":
        chaves = [(conteudo.get("como_funciona") or {}).get("verso", "")]
    else:
        chaves = [conteudo.get("palavra", "")] + [o.get("en", "") for o in conteudo.get("outras", []) or []]
    return [rotulo_do_conteudo(conteudo)] + chaves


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
            for k in e.get("chaves", []) or []:
                usadas.add(normalizar(k))
        usadas.discard("")
        return usadas

    def temas_recentes(self, idioma: str, formato: str, n: int = 10, excluir_data: str | None = None) -> list[str]:
        """Temas (ou situações) dos últimos `n` vídeos desse formato."""
        itens = [e for e in self.entradas(idioma, excluir_data) if e.get("formato") == formato and e.get("tema")]
        itens.sort(key=lambda e: e.get("data") or "")
        return [e["tema"] for e in itens[-n:]]

    def ultimo_formato(self, idioma: str, antes_de: str) -> str | None:
        """Formato do vídeo mais recente antes de `antes_de` (AAAA-MM-DD)."""
        anteriores = [e for e in self.entradas(idioma) if e.get("data") and e["data"] < antes_de and e.get("formato")]
        if not anteriores:
            return None
        return max(anteriores, key=lambda e: e["data"])["formato"]

    def contar_formato(self, idioma: str, formato: str, antes_de: str) -> int:
        """Quantos vídeos desse formato saíram antes de `antes_de` (para revezar o público)."""
        return sum(1 for e in self.entradas(idioma) if e.get("formato") == formato and (e.get("data") or "") < antes_de
                   and not e.get("refeito"))

    def registrar(self, idioma: str, dia: date, conteudo: dict) -> None:
        """Grava o vídeo do dia. Se o dia foi refeito, o anterior continua no histórico
        (marcado como "refeito"), porque ele pode já ter sido publicado."""
        data_txt = dia.isoformat()
        lista = self.dados.get(idioma, [])
        for e in lista:
            if e.get("data") == data_txt:
                e["refeito"] = True
        lista.append({
            "data": data_txt,
            "formato": conteudo.get("formato", ""),
            "tema": tema_do_conteudo(conteudo),
            "publico": conteudo.get("publico", ""),
            "titulo": rotulo_do_conteudo(conteudo),
            "chaves": [k for k in registro_de_publicacao(conteudo)[1:] if k],
        })
        self.dados[idioma] = lista
        self.salvar()
        log.info("[%s] Histórico atualizado com \"%s\"", idioma, rotulo_do_conteudo(conteudo))

    def palavras_proibidas(self, idioma: str) -> set[str]:
        """Frases e palavras do histórico + as já publicadas no TikTok."""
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


def checar_repeticao(conteudo: dict, usadas: set[str], temas_recentes: list[str]) -> list[str]:
    """Lista os problemas de repetição (vazia se estiver tudo certo)."""
    problemas = []
    vistas = set()
    for k in chaves_do_conteudo(conteudo):
        if not k:
            continue
        if k in usadas:
            problemas.append(f"A frase em inglês '{k}' já foi usada em outro dia. Escolha outra.")
        if k in vistas:
            problemas.append(f"A frase em inglês '{k}' aparece mais de uma vez no mesmo vídeo.")
        vistas.add(k)
    tema = normalizar(tema_do_conteudo(conteudo))
    if tema and tema in {normalizar(t) for t in temas_recentes}:
        rotulo = "A situação" if conteudo.get("formato") == "frases" else "O tema"
        problemas.append(f"{rotulo} '{tema_do_conteudo(conteudo)}' foi usado recentemente. Escolha outro.")
    return problemas
