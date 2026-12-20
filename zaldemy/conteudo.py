"""Conteúdo do dia pelo Claude (Claude Code `claude -p` ou API da Anthropic), validação e retentativas.

Dois formatos, revezados um por dia (ver `planejar`):
- "frases": "3 frases em inglês que toda mulher / todo homem deve saber <situação>". Banner 1 = título + frase 1;
  banner 2 = frases 2 e 3 + chamada para salvar.
- "metodo": como aprender. Banner 1 = o problema (ex.: "Você esquece o que aprendeu em poucos dias?");
  banner 2 = "Como funciona" (cartão frente/verso + errou/acertou).
O banner 3 é sempre a apresentação do Zaldemy (título e uma etiqueta ligados ao tema).
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from datetime import date
from pathlib import Path

from .historico import Historico, checar_repeticao, limpar_destaque, normalizar, rotulo_do_conteudo

log = logging.getLogger(__name__)

MAX_TENTATIVAS = 4
FORMATOS = ("frases", "metodo")
# Ciclo do público no formato "frases" (os vídeos que deram resultado foram para "toda mulher").
PUBLICOS = ("mulher", "homem", "mulher", "homem", "todos")
ICONES_PROMO = ("som", "livro", "cartao")
ICONES_PASSOS = ("erro", "acerto")
# Quantos temas recentes de cada formato não podem voltar.
JANELA_TEMAS = {"frases": 20, "metodo": 4}

# Tamanho máximo (em caracteres) de cada campo de texto.
LIMITES = {
    "frases": {
        "situacao": 40, "etiqueta": 26, "titulo": 80, "frases.en": 34, "frases.traducao": 34,
        "frases.dica": 52, "chamada": 44,
    },
    "metodo": {
        "tema": 40, "etiqueta": 26, "titulo": 60, "palavras": 14, "apoio": 40, "conclusao": 44,
        "como_funciona.titulo": 40, "como_funciona.frente": 22, "como_funciona.verso": 22, "passos.texto": 36,
    },
    "comum": {"promo.titulo": 64, "promo.etiqueta": 20, "gancho_descricao": 140, "emoji_descricao": 8},
}

SISTEMA = (
    "Você é redator de conteúdo para redes sociais de um app de idiomas. "
    "Responda somente com o objeto JSON pedido, sem markdown, sem comentários e sem texto antes ou depois."
)

PASTA_PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
PASTA_EXEMPLOS = Path(__file__).resolve().parent.parent / "exemplos"


def ler_prompt(nome: str) -> str:
    """Lê prompts/<nome>.txt (editável pelo painel); se faltar, usa prompts/padrao/<nome>.txt."""
    for pasta in (PASTA_PROMPTS, PASTA_PROMPTS / "padrao"):
        arq = pasta / f"{nome}.txt"
        if arq.exists():
            texto = arq.read_text(encoding="utf-8").strip()
            if texto:
                return texto
    return ""


class ErroProvedor(Exception):
    """Falha ao obter resposta do provedor de texto."""


class LimiteDeUso(ErroProvedor):
    """O plano do Claude atingiu o limite de uso."""


# --------------------------------------------------------------------------- plano do dia

def planejar(historico: Historico, idioma: str, dia: date) -> dict:
    """Formato do dia (reveza com o último vídeo), público (formato "frases") e o que não pode repetir."""
    ultimo = historico.ultimo_formato(idioma, dia.isoformat())
    if ultimo in FORMATOS:
        formato = FORMATOS[(FORMATOS.index(ultimo) + 1) % len(FORMATOS)]
    else:
        formato = FORMATOS[dia.toordinal() % len(FORMATOS)]
    plano = {
        "formato": formato,
        "temas_recentes": historico.temas_recentes(idioma, formato, JANELA_TEMAS[formato]),
        "usadas": historico.palavras_proibidas(idioma),
    }
    if formato == "frases":
        plano["publico"] = PUBLICOS[historico.contar_formato(idioma, "frases", dia.isoformat()) % len(PUBLICOS)]
    return plano


# --------------------------------------------------------------------------- prompt

def _regras_frases(t: dict, plano: dict) -> str:
    alvo = t["publico"][plano["publico"]]
    return f"""- "formato" = "frases" e "publico" = "{plano['publico']}".
- "titulo": começa com "3 frases" e fala com "{alvo}" (ex.: "3 frases em inglês que **{alvo}** deve saber no restaurante"). Ponha "{alvo}" entre ** ** (é a parte destacada em amarelo); não use ** em outro lugar do título.
- "situacao": a situação do vídeo, curta (ex.: "no restaurante", "ao conhecer alguém", "antes de uma entrevista"). Ela aparece no título.
- "etiqueta": o assunto em 2 a 4 palavras (ex.: "Viagem e segurança", "Restaurante", "Primeiro encontro").
- "frases": exatamente 3. Cada uma com "en" (a frase em inglês, natural, curta, terminando com pontuação), "traducao" (a tradução) e "dica" (quando ou como usar, frase curta).
- "chamada": convite curto para salvar, ligado à situação (ex.: "Salve antes da sua próxima viagem.").
- Só o "en" de cada frase é em inglês. Etiqueta, título, tradução, dica e chamada vão no idioma do vídeo."""


def _regras_metodo(t: dict, plano: dict) -> str:
    return f"""- "formato" = "metodo".
- "tema": o tema do vídeo, curto (ex.: "esquecer o que estudou", "travar na hora de falar").
- Banner 1 (o problema): "etiqueta" (2 a 4 palavras, ex.: "Estudo de inglês"), "titulo" (uma pergunta que faz a pessoa se reconhecer, com a parte final entre ** **), "palavras" (exatamente 3 palavras ou expressões curtas em inglês que a pessoa estudou; no banner elas vão sumindo), "apoio" (frase curta que derruba o jeito errado de estudar) e "conclusao" (a virada: o que funciona).
- Banner 2 ("{t['como_funciona']}"): "como_funciona.titulo" (instrução curta, com uma parte entre ** **), "como_funciona.frente" (uma frase curta no idioma do vídeo, sem aspas) e "como_funciona.verso" (a mesma frase em inglês) do cartão, e "como_funciona.passos" (exatamente 2: o primeiro com "icone": "erro", o segundo com "icone": "acerto"; cada "texto" tem uma pergunta curta e a resposta entre ** **, ex.: "Errou? **Volta amanhã.**").
- Só "palavras" e "como_funciona.verso" são em inglês. Todo o resto vai no idioma do vídeo."""


def montar_prompt(cfg: dict, idioma: str, dia: date, plano: dict, pedido_extra: str = "") -> str:
    """Prompt = instruções editáveis (prompts/*.txt) + regras técnicas fixas que o código confere."""
    t = cfg["textos"][idioma]
    formato = plano["formato"]
    maxn = cfg.get("narracao_max_caracteres", [420, 420, 260])
    lim = {**LIMITES[formato], **LIMITES["comum"]}
    limites = "\n".join(f"- {k}: até {v} caracteres" for k, v in lim.items())
    proibidas = ", ".join(sorted(plano["usadas"])) or "(nenhuma)"
    temas = "; ".join(plano["temas_recentes"]) or "(nenhum)"
    rotulo_tema = "Situações" if formato == "frases" else "Temas"
    regras = _regras_frases(t, plano) if formato == "frases" else _regras_metodo(t, plano)
    nome_formato = "FRASES PARA UMA SITUAÇÃO" if formato == "frases" else "COMO APRENDER (MÉTODO)"
    extra = ""
    if pedido_extra and pedido_extra.strip():
        extra = ("\n\nPEDIDO ESPECIAL PARA ESTE VÍDEO (siga, desde que não quebre as regras técnicas):\n"
                 + pedido_extra.strip())
    return f"""Crie o conteúdo do vídeo do dia {dia.isoformat()} para TikTok, Reels, Facebook e YouTube Shorts do app Zaldemy.
O formato DESTE vídeo é: {nome_formato} ("{formato}").

{ler_prompt("idioma_" + idioma)}

{ler_prompt("instrucoes")}{extra}

REGRAS TÉCNICAS (obrigatórias; o sistema confere cada uma)
{regras}
- "promo" (banner 3, apresentação do Zaldemy): "promo.titulo" com 2 ou 3 linhas curtas ligadas ao tema do vídeo, com a parte final entre ** ** (ex.: "Na hora do aperto, a frase tem que **sair natural.**"); "promo.etiqueta" com "icone" ("som" = alto-falante, "livro" = caderno, "cartao" = flashcard) e "texto" curto sobre um recurso real do app ligado ao tema (ex.: "Ouça a pronúncia", "Suas frases").
- Não cite Zaldemy nos banners 1 e 2 nem no promo.titulo (o logo já aparece).
- Use ** ** só onde foi pedido.
- "narracao": mande uma lista vazia ([]). O sistema monta a narração lendo em voz alta o texto dos banners. Por isso tudo precisa soar natural quando lido em voz alta. Narração máxima por banner: {maxn[0]}, {maxn[1]} e {maxn[2]} caracteres.
- "gancho_descricao": primeira linha da legenda, no idioma do vídeo, sem ** (pode ser o título). "emoji_descricao": um emoji ligado ao tema.

SEM REPETIÇÃO
- Frases e palavras em inglês PROIBIDAS (já usadas): {proibidas}
- {rotulo_tema} usados recentemente (escolha um diferente): {temas}
- As frases em inglês do vídeo precisam ser diferentes entre si.

TAMANHOS MÁXIMOS
{limites}

Responda só com o JSON, exatamente neste esquema (o exemplo é ilustrativo: NÃO repita o tema nem as frases dele):
{exemplo_json(idioma, formato)}"""


def exemplo_json(idioma: str, formato: str) -> str:
    """Exemplo do esquema no idioma e no formato do vídeo (exemplos/<formato>_<idioma>.json)."""
    arq = PASTA_EXEMPLOS / f"{formato}_{idioma}.json"
    if not arq.exists():
        arq = PASTA_EXEMPLOS / f"{formato}_pt.json"
    c = json.loads(arq.read_text(encoding="utf-8"))
    c["narracao"] = []  # a narração é montada pelo sistema
    return json.dumps(c, ensure_ascii=False, indent=2)


# --------------------------------------------------------------------------- narração

FALA = {
    "pt": {"ia": "inteligência artificial"},
    "es": {"ia": "inteligencia artificial"},
}


def texto_falado(t: str, idioma: str = "pt") -> str:
    """Texto de banner pronto para a voz: sem negrito (**), aspas, emojis e com "IA" por extenso."""
    import unicodedata

    t = str(t or "").replace("**", "")
    t = re.sub(r"[“”\"«»]", "", t)
    t = "".join(ch for ch in t if unicodedata.category(ch) not in ("So", "Sk", "Cs", "Co")
                and ch not in "\ufe0f\u200d")
    t = re.sub(r"\bIA\b", FALA.get(idioma, FALA["pt"])["ia"], t)
    return re.sub(r"\s+", " ", t).strip()


def _frase(t: str) -> str:
    """Garante pontuação no fim, para a voz fazer a pausa."""
    t = t.strip()
    return t if not t or t[-1] in ".!?:;…" else t + "."


REDES = ("tiktok", "instagram", "facebook")


def finais(cfg: dict, idioma: str) -> dict[str, dict]:
    """Final do banner 3 e da narração de cada rede: {"tiktok": {"banner": ..., "fala": ...}, ...}."""
    return cfg["textos"][idioma]["finais"]


PAUSA_LONGA = "‖"  # na narração: a voz para um instante aqui (ver tts.sintetizar_narracao)


def _en(texto: str) -> str:
    """Marca um trecho em inglês: a voz grava esse pedaço com o idioma travado em inglês (ver tts)."""
    texto = texto.strip()
    return f"⟦{texto}⟧" if texto else ""


def montar_narracao(c: dict, cfg: dict, idioma: str) -> None:
    """A narração lê o que está escrito em cada banner (nada de resumo).

    "frases": título e frase 1 / frases 2 e 3 e a chamada (cada frase: número, inglês, tradução e dica).
    "metodo": título, apoio e conclusão / "Como funciona", título, frente e verso do cartão e os 2 passos.
    Banner 3: título e as duas etiquetas. O final ("Grátis. Procure Zaldemy no Google Play", "Link na bio"...)
    muda por rede e é juntado depois (ver tts.gerar_falas).
    Ficam de fora só os enfeites: etiquetas de assunto e as palavras que somem no formato "metodo".
    """
    t = cfg["textos"][idioma]
    falar = lambda x: _frase(texto_falado(x, idioma))  # noqa: E731
    promo = c.get("promo") if isinstance(c.get("promo"), dict) else {}
    etq = promo.get("etiqueta") if isinstance(promo.get("etiqueta"), dict) else {}
    n3 = [falar(promo.get("titulo", "")), falar(etq.get("texto", "")), falar(t["promo_etiqueta2"])]

    if c.get("formato") == "metodo":
        cf = c.get("como_funciona") if isinstance(c.get("como_funciona"), dict) else {}
        n1 = [falar(c.get("titulo", "")), falar(c.get("apoio", "")), falar(c.get("conclusao", ""))]
        n2 = [falar(t["como_funciona"]), falar(cf.get("titulo", "")),
              f"{t['frente'].capitalize()}: {falar(cf.get('frente', ''))}",
              f"{t['verso'].capitalize()}: {_en(falar(cf.get('verso', '')))}"]
        for passo in cf.get("passos", []) or []:
            texto = passo.get("texto", "") if isinstance(passo, dict) else str(passo)
            pergunta, _, resposta = texto.partition("**")
            if pergunta.strip() and resposta.strip():  # "Errou?" (pausa) "Volta amanhã."
                n2.append(f"{falar(pergunta)} {PAUSA_LONGA} {falar(resposta)}")
            else:
                n2.append(falar(texto))
    else:
        nums = t["numeros"]
        frases = [f for f in c.get("frases", []) or [] if isinstance(f, dict)]

        def item(i: int) -> list[str]:
            if i >= len(frases):
                return []
            f = frases[i]
            return [f"{nums[i]}: {_en(falar(f.get('en', '')))}", falar(f.get("traducao", "")),
                    falar(f.get("dica", ""))]

        n1 = [falar(c.get("titulo", ""))] + item(0)
        n2 = item(1) + item(2) + [falar(c.get("chamada", ""))]

    c["narracao"] = [_marcar_emprestimos(" ".join(p for p in partes if p.strip(" ."))) for partes in (n1, n2, n3)]


# Palavras inglesas usadas no meio do português/espanhol: também são gravadas com a voz em inglês.
EMPRESTIMOS_INGLES = re.compile(r"(?<![\w⟦])(flashcards?|feedback|app)(?![\w⟧])", re.IGNORECASE)


def _marcar_emprestimos(texto: str) -> str:
    """Marca com ⟦ ⟧ as palavras de EMPRESTIMOS_INGLES que estão fora de um trecho já marcado."""
    partes = re.split(r"(⟦[^⟧]*⟧)", texto)
    return "".join(p if p.startswith("⟦") else EMPRESTIMOS_INGLES.sub(lambda m: _en(m.group(1)), p) for p in partes)


# --------------------------------------------------------------------------- validação

def _texto(c: dict, caminho: str):
    atual = c
    for parte in caminho.split("."):
        if not isinstance(atual, dict):
            return None
        atual = atual.get(parte)
    return atual


def textos_dos_banners(c: dict) -> list[str]:
    """Todos os textos que aparecem nos banners."""
    textos = [c.get("etiqueta", ""), c.get("titulo", ""), c.get("chamada", ""), c.get("apoio", ""),
              c.get("conclusao", "")]
    for f in c.get("frases") or []:
        if isinstance(f, dict):
            textos += [f.get("en", ""), f.get("traducao", ""), f.get("dica", "")]
    textos += [p for p in c.get("palavras") or [] if isinstance(p, str)]
    cf = c.get("como_funciona") if isinstance(c.get("como_funciona"), dict) else {}
    textos += [cf.get("titulo", ""), cf.get("frente", ""), cf.get("verso", "")]
    textos += [p.get("texto", "") for p in cf.get("passos") or [] if isinstance(p, dict)]
    promo = c.get("promo") if isinstance(c.get("promo"), dict) else {}
    textos.append(promo.get("titulo", ""))
    if isinstance(promo.get("etiqueta"), dict):
        textos.append(promo["etiqueta"].get("texto", ""))
    return [t for t in textos if isinstance(t, str) and t]


def _checar_texto(erros: list[str], c: dict, caminho: str, limite: int, nome: str | None = None) -> str | None:
    v = _texto(c, caminho)
    nome = nome or caminho
    if not isinstance(v, str) or not v.strip():
        erros.append(f"Campo obrigatório ausente ou vazio: {nome}")
        return None
    if len(v) > limite:
        erros.append(f"'{nome}' tem {len(v)} caracteres; o máximo é {limite}.")
    return v


def _um_destaque(erros: list[str], texto: str | None, nome: str) -> None:
    if texto is not None and (texto.count("**") != 2 or not re.search(r"\*\*\S.*?\*\*", texto)):
        erros.append(f"'{nome}' precisa de exatamente uma parte entre ** ** (o destaque colorido).")


def _sem_destaque(erros: list[str], texto: str | None, nome: str) -> None:
    if texto and "**" in texto:
        erros.append(f"'{nome}' não pode ter ** **.")


def validar(c: dict, idioma: str, cfg: dict, formato_esperado: str | None = None,
            publico_esperado: str | None = None) -> list[str]:
    """Retorna a lista de erros do conteúdo (vazia se estiver válido)."""
    if not isinstance(c, dict):
        return ["A resposta não é um objeto JSON."]
    erros: list[str] = []
    t = cfg["textos"][idioma]
    formato = c.get("formato")
    if formato not in FORMATOS:
        return [f"'formato' deve ser um destes: {', '.join(FORMATOS)}."]
    if formato_esperado and formato != formato_esperado:
        return [f"O formato deste vídeo deve ser \"{formato_esperado}\"."]
    lim = LIMITES[formato]

    etiqueta = _checar_texto(erros, c, "etiqueta", lim["etiqueta"])
    _sem_destaque(erros, etiqueta, "etiqueta")
    titulo = _checar_texto(erros, c, "titulo", lim["titulo"])
    _um_destaque(erros, titulo, "titulo")

    if formato == "frases":
        _checar_texto(erros, c, "situacao", lim["situacao"])
        _sem_destaque(erros, _checar_texto(erros, c, "chamada", lim["chamada"]), "chamada")
        publico = c.get("publico")
        if publico not in t["publico"]:
            erros.append(f"'publico' deve ser um destes: {', '.join(t['publico'])}.")
        elif publico_esperado and publico != publico_esperado:
            erros.append(f"O público deste vídeo deve ser \"{publico_esperado}\".")
        if titulo:
            if not normalizar(titulo).startswith("3 frases"):
                erros.append("O 'titulo' deve começar com \"3 frases\".")
            alvo = t["publico"].get(publico_esperado or publico or "", "")
            if alvo and normalizar(alvo) not in normalizar(titulo):
                erros.append(f"O 'titulo' precisa falar com \"{alvo}\".")
        frases = c.get("frases")
        if not isinstance(frases, list) or len(frases) != 3:
            erros.append("'frases' deve ter exatamente 3 itens.")
        else:
            for i, f in enumerate(frases):
                if not isinstance(f, dict):
                    erros.append(f"frases[{i}] deve ser um objeto.")
                    continue
                for k in ("en", "traducao", "dica"):
                    v = _checar_texto(erros, f, k, lim[f"frases.{k}"], f"frases[{i}].{k}")
                    _sem_destaque(erros, v, f"frases[{i}].{k}")
    else:
        _checar_texto(erros, c, "tema", lim["tema"])
        for k in ("apoio", "conclusao"):
            _sem_destaque(erros, _checar_texto(erros, c, k, lim[k]), k)
        palavras = c.get("palavras")
        if not isinstance(palavras, list) or len(palavras) != 3:
            erros.append("'palavras' deve ter exatamente 3 itens.")
        else:
            for i, w in enumerate(palavras):
                if not isinstance(w, str) or not w.strip():
                    erros.append(f"palavras[{i}] está vazio.")
                elif len(w) > lim["palavras"]:
                    erros.append(f"palavras[{i}] tem {len(w)} caracteres; o máximo é {lim['palavras']}.")
        cf = c.get("como_funciona")
        if not isinstance(cf, dict):
            erros.append("'como_funciona' ausente.")
        else:
            _um_destaque(erros, _checar_texto(erros, c, "como_funciona.titulo", lim["como_funciona.titulo"]),
                         "como_funciona.titulo")
            for k in ("frente", "verso"):
                v = _checar_texto(erros, c, f"como_funciona.{k}", lim[f"como_funciona.{k}"])
                _sem_destaque(erros, v, f"como_funciona.{k}")
            passos = cf.get("passos")
            if not isinstance(passos, list) or len(passos) != 2:
                erros.append("'como_funciona.passos' deve ter exatamente 2 itens.")
            else:
                for i, (passo, icone) in enumerate(zip(passos, ICONES_PASSOS)):
                    if not isinstance(passo, dict) or passo.get("icone") != icone:
                        erros.append(f"como_funciona.passos[{i}].icone deve ser \"{icone}\".")
                        continue
                    v = _checar_texto(erros, passo, "texto", lim["passos.texto"], f"como_funciona.passos[{i}].texto")
                    _um_destaque(erros, v, f"como_funciona.passos[{i}].texto")

    promo = c.get("promo")
    if not isinstance(promo, dict):
        erros.append("'promo' ausente.")
    else:
        pt = _checar_texto(erros, c, "promo.titulo", LIMITES["comum"]["promo.titulo"])
        _um_destaque(erros, pt, "promo.titulo")
        etq = promo.get("etiqueta")
        if not isinstance(etq, dict) or etq.get("icone") not in ICONES_PROMO:
            erros.append(f"promo.etiqueta.icone deve ser um destes: {', '.join(ICONES_PROMO)}.")
        else:
            _sem_destaque(erros, _checar_texto(erros, c, "promo.etiqueta.texto", LIMITES["comum"]["promo.etiqueta"]),
                          "promo.etiqueta.texto")
    for k in ("gancho_descricao", "emoji_descricao"):
        _checar_texto(erros, c, k, LIMITES["comum"][k])

    # O Zaldemy aparece só pelo logo e pelo rodapé do banner 3.
    for texto in textos_dos_banners(c):
        if "zaldemy" in texto.lower():
            erros.append(f"Não cite Zaldemy no texto dos banners (trecho: \"{texto}\").")
            break
    # Espanhol: nada de "IA" nos banners
    if idioma == "es":
        for texto in textos_dos_banners(c):
            if re.search(r"\bIA\b", texto):
                erros.append(f"Em espanhol não use \"IA\" nos banners (trecho: \"{texto}\"). "
                             "Use \"inteligencia artificial\" ou reformule.")
                break

    narr = c.get("narracao")
    maxn = cfg.get("narracao_max_caracteres", [420, 420, 260])
    if not isinstance(narr, list) or len(narr) != 3 or not all(isinstance(n, str) and n.strip() for n in narr):
        erros.append("'narracao' deve ter exatamente 3 textos não vazios.")
    else:
        for i, n in enumerate(narr):
            if re.search(r"\bIA\b|\bI\.A\.", n):
                erros.append(f"narracao[{i}] usa \"IA\": escreva por extenso.")
            if len(n) > maxn[i]:
                erros.append(f"O texto lido no banner {i + 1} tem {len(n)} caracteres; o máximo é {maxn[i]}. "
                             "Encurte os textos desse banner.")
    return erros


# --------------------------------------------------------------------------- provedores

_RE_LIMITE = re.compile(
    r"usage limit|limit reached|limite de uso|hit your limit|out of usage|rate.?limit|quota|"
    r"5-hour limit|weekly limit|credit balance",
    re.IGNORECASE,
)


def _caminho_claude(cfg: dict) -> str:
    fixo = (cfg.get("claude_code_path") or "").strip()
    if fixo:
        if os.path.exists(fixo):
            return fixo
        log.warning("claude_code_path '%s' não existe; procurando no PATH", fixo)
    for nome in ("claude", "claude.cmd", "claude.exe"):
        achado = shutil.which(nome)
        if achado:
            return achado
    # Locais comuns fora do PATH: instalador nativo e extensão do VS Code (a mais nova).
    casa = Path.home()
    candidatos = [casa / ".local" / "bin" / "claude.exe", casa / ".local" / "bin" / "claude"]
    candidatos += sorted(casa.glob(".vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude.exe"),
                         key=lambda p: p.stat().st_mtime, reverse=True)
    for c in candidatos:
        if c.exists():
            log.info("Claude Code fora do PATH; usando %s", c)
            return str(c)
    raise ErroProvedor("Claude Code não encontrado. Instale e faça login com claude uma vez")


def chamar_claude_code(cfg: dict, prompt: str) -> str:
    exe = _caminho_claude(cfg)
    cmd = [exe, "-p", "--output-format", "json", "--max-turns", "1", "--tools", "",
           "--strict-mcp-config", "--no-session-persistence", "--system-prompt", SISTEMA]
    if cfg.get("claude_code_modelo"):
        cmd += ["--model", cfg["claude_code_modelo"]]
    # Sem ANTHROPIC_API_KEY, o Claude Code usa a assinatura logada em vez de cobrar pela API.
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    # Conta própria do sistema (login feito pelo "Entrar no Claude (conta do sistema).bat"). Sem esse login,
    # usa a conta do Claude Code do PC.
    conta_sistema = Path(__file__).resolve().parent.parent / "secrets" / "claude_conta_sistema"
    if (conta_sistema / ".credentials.json").exists():
        env["CLAUDE_CONFIG_DIR"] = str(conta_sistema)
    timeout = cfg.get("claude_code_timeout_s", 180)
    try:
        proc = subprocess.run(cmd, input=prompt, capture_output=True, encoding="utf-8", errors="replace",
                              env=env, timeout=timeout, cwd=tempfile.gettempdir())
    except subprocess.TimeoutExpired as e:
        raise ErroProvedor(f"Claude Code passou de {timeout} s sem responder") from e
    saida, erro = (proc.stdout or "").strip(), (proc.stderr or "").strip()
    try:
        dados = json.loads(saida)
    except json.JSONDecodeError:
        trecho = (saida or erro)[:400]
        if _RE_LIMITE.search(saida + " " + erro):
            raise LimiteDeUso(f"Limite de uso do plano do Claude atingido: {trecho}")
        raise ErroProvedor(f"Saída do Claude Code não é JSON (código {proc.returncode}): {trecho}")
    if isinstance(dados, list):  # formato antigo: lista de eventos
        dados = next((d for d in reversed(dados) if isinstance(d, dict) and d.get("type") == "result"), {})
    resultado = dados.get("result") or ""
    if dados.get("is_error") or proc.returncode != 0:
        texto = f"{resultado} {dados.get('subtype', '')} {erro}"
        if _RE_LIMITE.search(texto):
            raise LimiteDeUso(f"Limite de uso do plano do Claude atingido: {texto.strip()[:400]}")
        raise ErroProvedor(f"Claude Code retornou erro (código {proc.returncode}): {texto.strip()[:400]}")
    if not resultado.strip():
        raise ErroProvedor("Claude Code respondeu sem texto")
    return resultado


_MODELOS_COM_FALLBACK = ("claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5")


def chamar_anthropic_api(cfg: dict, prompt: str) -> str:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise ErroProvedor("ANTHROPIC_API_KEY não definida no .env (necessária para o provedor anthropic_api)")
    import anthropic

    modelo = cfg.get("anthropic_modelo", "claude-opus-5-5")
    cliente = anthropic.Anthropic()
    params = dict(
        model=modelo,
        max_tokens=16000,
        system=SISTEMA,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": cfg.get("anthropic_esforco", "medium")},
    )
    try:
        if modelo in _MODELOS_COM_FALLBACK:
            # Se o modelo recusar por política, a API refaz o pedido num modelo de fallback.
            resposta = cliente.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **params)
        else:
            resposta = cliente.messages.create(**params)
    except anthropic.RateLimitError as e:
        raise ErroProvedor(f"API da Anthropic: limite de requisições ({e.message})") from e
    except anthropic.AuthenticationError as e:
        raise ErroProvedor("API da Anthropic: chave inválida") from e
    except anthropic.APIStatusError as e:
        raise ErroProvedor(f"API da Anthropic: erro {e.status_code} ({e.message})") from e
    except anthropic.APIConnectionError as e:
        raise ErroProvedor("API da Anthropic: falha de conexão") from e
    if resposta.stop_reason == "refusal":
        raise ErroProvedor("API da Anthropic recusou o pedido")
    texto = "".join(b.text for b in resposta.content if getattr(b, "type", "") == "text")
    if not texto.strip():
        raise ErroProvedor("API da Anthropic respondeu sem texto")
    return texto


def extrair_json(texto: str) -> dict:
    """Pega do primeiro '{' ao último '}' e faz o parse."""
    ini, fim = texto.find("{"), texto.rfind("}")
    if ini < 0 or fim <= ini:
        raise ValueError("Não encontrei um objeto JSON na resposta.")
    return json.loads(texto[ini:fim + 1])


class GeradorTexto:
    """Escolhe o provedor, faz as retentativas de rede e o fallback por limite de uso."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.provedor = cfg.get("provedor_texto", "claude_code")
        if self.provedor not in ("claude_code", "anthropic_api"):
            raise ErroProvedor(f"provedor_texto inválido: {self.provedor}")

    def _chamar(self, provedor: str, prompt: str) -> str:
        if provedor == "claude_code":
            return chamar_claude_code(self.cfg, prompt)
        return chamar_anthropic_api(self.cfg, prompt)

    def gerar(self, prompt: str) -> str:
        ultimo = None
        for tentativa in range(1, 4):
            try:
                return self._chamar(self.provedor, prompt)
            except LimiteDeUso as e:
                log.error("%s", e)
                fallback = self.cfg.get("fallback_texto") or ""
                if self.provedor == "claude_code" and fallback == "anthropic_api" and os.environ.get("ANTHROPIC_API_KEY"):
                    log.warning("Usando o fallback anthropic_api (cobrado por créditos de API)")
                    self.provedor = "anthropic_api"
                    continue
                raise
            except ErroProvedor as e:
                if "não encontrado" in str(e):
                    raise
                ultimo = e
                log.warning("Tentativa %d/3 do provedor %s falhou: %s", tentativa, self.provedor, e)
        raise ErroProvedor(f"O provedor {self.provedor} falhou 3 vezes: {ultimo}")


# --------------------------------------------------------------------------- orquestração

def gerar_conteudo(cfg: dict, idioma: str, dia: date, historico: Historico,
                   gerador: GeradorTexto | None = None, pedido_extra: str = "") -> dict:
    gerador = gerador or GeradorTexto(cfg)
    # Sem excluir a data de hoje: se o dia está sendo refeito, o vídeo anterior também não pode voltar.
    plano = planejar(historico, idioma, dia)
    base = montar_prompt(cfg, idioma, dia, plano, pedido_extra)
    log.info("[%s] Pedindo o conteúdo ao Claude (%s): formato=%s%s, %d frases proibidas",
             idioma, gerador.provedor, plano["formato"],
             f", público={plano['publico']}" if plano.get("publico") else "", len(plano["usadas"]))

    prompt = base
    for tentativa in range(1, MAX_TENTATIVAS + 1):
        texto = gerador.gerar(prompt)
        try:
            conteudo = extrair_json(texto)
            montar_narracao(conteudo, cfg, idioma)
            erros = validar(conteudo, idioma, cfg, plano["formato"], plano.get("publico"))
            if not erros:
                erros = checar_repeticao(conteudo, plano["usadas"], plano["temas_recentes"])
        except (ValueError, json.JSONDecodeError, AttributeError, TypeError) as e:
            conteudo, erros = None, [f"JSON inválido: {e}"]
        if not erros:
            log.info("[%s] Conteúdo aceito na tentativa %d: \"%s\"", idioma, tentativa, rotulo_do_conteudo(conteudo))
            return conteudo
        log.warning("[%s] Tentativa %d/%d rejeitada: %s", idioma, tentativa, MAX_TENTATIVAS, " | ".join(erros))
        anterior = json.dumps(conteudo, ensure_ascii=False) if conteudo else texto[:3000]
        prompt = (base + "\n\nSUA RESPOSTA ANTERIOR FOI REJEITADA. Corrija estes problemas e responda de novo com o JSON completo:\n- "
                  + "\n- ".join(erros) + "\n\nResposta anterior:\n" + anterior)
    raise ErroProvedor(f"[{idioma}] Nenhum conteúdo válido em {MAX_TENTATIVAS} tentativas")
