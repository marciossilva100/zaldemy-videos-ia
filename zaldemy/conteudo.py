"""Geração do quiz pelo Claude (Claude Code `claude -p` ou API da Anthropic), validação e retentativas."""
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

from .historico import Historico, checar_repeticao, normalizar

log = logging.getLogger(__name__)

MAX_TENTATIVAS = 4

# Tamanho máximo (em caracteres) de cada campo de texto.
LIMITES = {
    "palavra": 24, "cenario": 40, "contexto": 48, "frase": 44, "pergunta": 34,
    "opcao_a": 20, "opcao_b": 20, "resposta_titulo": 24, "correcao": 70,
    "outras.en": 14, "outras.errado": 18, "outras.certo": 18,
    "banner3.titulo_1": 20, "banner3.titulo_2": 20,
    "flashcard.frente": 12, "flashcard.verso": 12, "chat.texto": 56, "destaques.texto": 22,
    "gancho_descricao": 140, "emoji_descricao": 8,
}

SISTEMA = (
    "Você é redator de conteúdo para redes sociais de um app de idiomas. "
    "Responda somente com o objeto JSON pedido, sem markdown, sem comentários e sem texto antes ou depois."
)

PASTA_PROMPTS = Path(__file__).resolve().parent.parent / "prompts"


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


# --------------------------------------------------------------------------- prompt

def montar_prompt(cfg: dict, idioma: str, dia: date, usadas: set[str], cenarios: list[str],
                  visual: str, correta: str, pedido_extra: str = "") -> str:
    """Prompt = instruções editáveis (prompts/*.txt) + regras técnicas fixas que o código confere."""
    telas = ", ".join(cfg.get("telas_disponiveis", ["treino"]))
    maxn = cfg.get("narracao_max_caracteres", [400, 400, 400])
    limites = "\n".join(f"- {k}: até {v} caracteres" for k, v in LIMITES.items())
    proibidas = ", ".join(sorted(usadas)) or "(nenhuma)"
    cen = "; ".join(cenarios) or "(nenhum)"
    inicio_resp = "Respuesta" if idioma == "es" else "Resposta"
    extra = ""
    if pedido_extra and pedido_extra.strip():
        extra = ("\n\nPEDIDO ESPECIAL PARA ESTE QUIZ (siga, desde que não quebre as regras técnicas):\n"
                 + pedido_extra.strip())
    return f"""Crie o quiz de inglês do dia {dia.isoformat()} para TikTok, Reels e Facebook do app Zaldemy.

{ler_prompt("idioma_" + idioma)}

{ler_prompt("instrucoes")}{extra}

REGRAS TÉCNICAS (obrigatórias; o sistema confere cada uma)
- A opção correta DESTE quiz é a letra {correta}. Coloque a tradução certa em opcao_{correta.lower()} e o falso cognato na outra. "correta" = "{correta}".
- O "visual" do banner 3 DESTE quiz é "{visual}".
  - "flashcard": preencha flashcard.frente com a palavra em inglês e flashcard.verso com a tradução certa; "chat" = [].
  - "chat": 2 ou 3 balões curtos de conversa entre o usuário e a IA do app sobre o tema, cada um {{"autor": "usuario" | "ia", "texto": "..."}}; o primeiro é do usuário. Deixe flashcard com frente e verso vazios.
- "destaques": exatamente 2, cada um com "icone" ("som" = alto-falante ou "mic" = microfone) e "texto".
- "tela": escolha uma destas, conforme o recurso mostrado: {telas}.
- A palavra ("palavra") aparece exatamente na "frase" e também na "pergunta". Não cite Zaldemy no banner 1.
- "narracao": mande uma lista vazia ([]). O sistema monta a narração lendo em voz alta exatamente o texto de cada banner (contexto, frase, pergunta, opções, resposta, correção, outras, títulos e destaques). Por isso todos esses textos precisam soar naturais quando lidos em voz alta.
- Nunca escreva "IA" na narração.
- Na "correcao", toda palavra inglesa vai entre ** ** e nenhuma palavra portuguesa vai entre ** ** (a voz lê em inglês o que está em negrito). Fora da "frase", da "pergunta", da "correcao" e das "outras", não use palavras em inglês (contexto, opções, resposta, títulos e destaques são só em português).

SEM REPETIÇÃO
- Palavras inglesas PROIBIDAS (já usadas; não podem ser a palavra principal nem as "outras"): {proibidas}
- Cenários usados recentemente (escolha um diferente): {cen}
- As 3 palavras inglesas do quiz (palavra + 2 outras) precisam ser diferentes entre si.

TAMANHOS MÁXIMOS
{limites}

Responda só com o JSON, exatamente neste esquema (o exemplo é ilustrativo, NÃO reutilize as palavras dele):
{exemplo_json(idioma, visual)}"""


def exemplo_json(idioma: str, visual: str) -> str:
    """Exemplo do esquema no idioma do quiz (exemplos/fabric_<idioma>.json). O visual pedido vem nas regras."""
    pasta = Path(__file__).resolve().parent.parent / "exemplos"
    arq = pasta / f"fabric_{idioma}.json"
    if not arq.exists():
        arq = pasta / "fabric_pt.json"
    c = json.loads(arq.read_text(encoding="utf-8"))
    c["narracao"] = []  # a narração é montada pelo sistema
    return json.dumps(c, ensure_ascii=False, indent=2)


# --------------------------------------------------------------------------- validação

def _texto(c: dict, caminho: str):
    atual = c
    for parte in caminho.split("."):
        if not isinstance(atual, dict):
            return None
        atual = atual.get(parte)
    return atual


FALA = {
    "pt": {"ou": "ou", "nao_e": "não é", "e": "é", "ia": "inteligência artificial"},
    "es": {"ou": "o", "nao_e": "no es", "e": "es", "ia": "inteligencia artificial"},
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


def palavras_inglesas_soltas(c: dict) -> list[str]:
    """Palavras inglesas que a voz lê no meio de frases em português (gravadas em inglês)."""
    ws = [c.get("palavra", "")]
    ws += [o.get("en", "") for o in c.get("outras", []) or [] if isinstance(o, dict)]
    ws += re.findall(r"\*\*(.+?)\*\*", c.get("correcao", "") or "")
    vistas, saida = set(), []
    for w in ws:
        w = str(w or "").strip()
        if w and w.lower() not in vistas:
            vistas.add(w.lower())
            saida.append(w)
    return saida


def _en(texto: str) -> str:
    """Marca um trecho em inglês: a voz grava esse pedaço com o idioma travado em inglês (ver tts)."""
    texto = texto.strip()
    return f"⟦{texto}⟧" if texto else ""


def montar_narracao(c: dict, cfg: dict, idioma: str) -> None:
    """A narração lê o que está escrito em cada banner (nada de resumo).

    Banner 1: etiqueta, contexto, frase, pergunta, opções e o convite para comentar.
    Banner 2: resposta, correção, as outras que enganam e o "salve".
    Banner 3: título, destaques e linha dos idiomas. O final ("Procure Zaldemy no Google Play",
    "Link na bio", "Link na descrição") muda por rede e é juntado depois (ver tts.gerar_falas).
    Ficam de fora só os enfeites: emojis, o cartão FRENTE/VERSO e as conversas de exemplo.
    """
    t = cfg["textos"][idioma]
    f = FALA.get(idioma, FALA["pt"])
    falar = lambda x: texto_falado(x, idioma)  # noqa: E731
    b3 = c.get("banner3") if isinstance(c.get("banner3"), dict) else {}
    palavra = (c.get("palavra") or "").strip()
    pergunta = falar(c.get("pergunta", ""))
    if palavra:  # na pergunta (em português) a palavra inglesa é lida em inglês
        pergunta = re.sub(r"(?<!\w)" + re.escape(palavra) + r"(?!\w)", lambda m: _en(m.group(0)),
                          pergunta, flags=re.IGNORECASE)
    correcao = re.sub(r"\*\*(.+?)\*\*", lambda m: _en(m.group(1)), c.get("correcao", "") or "")

    etiqueta = falar(t["etiqueta_quiz"]).rstrip(".!")
    n1 = [("¡" if idioma == "es" else "") + etiqueta + "!", falar(c.get("contexto", "")),
          _en(_frase(falar(c.get("frase", "")))), _frase(pergunta),
          f"A: {falar(c.get('opcao_a', ''))}. {f['ou'].capitalize()} B: {falar(c.get('opcao_b', ''))}?",
          _frase(falar(t["comente_ab"]))]

    resposta = falar(c.get("resposta_titulo", ""))
    resposta = re.sub(r"^([AB])\)\s*", r"\1, ", resposta)
    n2 = [falar(t["resposta_label"]) + " " + _frase(resposta), _frase(falar(correcao))]
    outras = [o for o in c.get("outras", []) or [] if isinstance(o, dict)]
    if outras:
        n2.append(falar(t["outras_label"]))
        for o in outras:
            n2.append(f"{_en(falar(o.get('en', '')))} {f['nao_e']} {falar(o.get('errado', '')).lower()}, "
                      f"{f['e']} {_frase(falar(o.get('certo', '')).lower())}")
    n2.append(_frase(falar(t["salve"])))

    n3 = [_frase(falar(b3.get("titulo_1", ""))), _frase(falar(b3.get("titulo_2", "")))]
    for d in b3.get("destaques", []) or []:
        texto = d.get("texto", "") if isinstance(d, dict) else str(d)
        n3.append(_frase(falar(texto)))
    n3.append(_frase(falar(t["linha_idiomas"])))

    c["narracao"] = [" ".join(p for p in partes if p) for partes in (n1, n2, n3)]


# Nome antigo, mantido para quem ainda chama.
narracao_do_banner3 = montar_narracao


def textos_dos_banners(c: dict) -> list[str]:
    b3 = c.get("banner3") or {}
    textos = [c.get(k, "") for k in ("contexto", "frase", "pergunta", "opcao_a", "opcao_b", "resposta_titulo", "correcao")]
    for o in c.get("outras") or []:
        textos += [o.get("en", ""), o.get("errado", ""), o.get("certo", "")]
    textos += [b3.get("titulo_1", ""), b3.get("titulo_2", "")]
    fc = b3.get("flashcard") or {}
    textos += [fc.get("frente", ""), fc.get("verso", "")]
    textos += [m.get("texto", "") for m in b3.get("chat") or [] if isinstance(m, dict)]
    textos += [d.get("texto", "") for d in b3.get("destaques") or [] if isinstance(d, dict)]
    return [t for t in textos if isinstance(t, str)]


def validar(c: dict, idioma: str, cfg: dict, correta_esperada: str | None = None,
            visual_esperado: str | None = None) -> list[str]:
    """Retorna a lista de erros do quiz (vazia se estiver válido)."""
    erros: list[str] = []
    if not isinstance(c, dict):
        return ["A resposta não é um objeto JSON."]

    obrigatorios = ["palavra", "cenario", "contexto", "frase", "pergunta", "opcao_a", "opcao_b", "correta",
                    "resposta_titulo", "correcao", "gancho_descricao", "emoji_descricao"]
    for campo in obrigatorios:
        if not isinstance(c.get(campo), str) or not c.get(campo).strip():
            erros.append(f"Campo obrigatório ausente ou vazio: {campo}")
    if erros:
        return erros

    for campo in ("palavra", "cenario", "contexto", "frase", "pergunta", "opcao_a", "opcao_b",
                  "resposta_titulo", "correcao", "gancho_descricao", "emoji_descricao"):
        if len(c[campo]) > LIMITES[campo]:
            erros.append(f"'{campo}' tem {len(c[campo])} caracteres; o máximo é {LIMITES[campo]}.")

    correta = c["correta"].strip().upper()
    if correta not in ("A", "B"):
        erros.append("'correta' deve ser \"A\" ou \"B\".")
    elif correta_esperada and correta != correta_esperada:
        erros.append(f"A opção correta deste quiz deve ser a letra {correta_esperada}.")
    if not c["resposta_titulo"].strip().upper().startswith(f"{correta})"):
        erros.append(f"'resposta_titulo' deve começar com \"{correta})\".")

    palavra = c["palavra"].strip()
    if not re.search(r"(?<!\w)" + re.escape(palavra) + r"(?!\w)", c["frase"], re.IGNORECASE):
        erros.append(f"A palavra '{palavra}' precisa aparecer exatamente na 'frase'.")
    if palavra.lower() not in c["pergunta"].lower():
        erros.append(f"A palavra '{palavra}' precisa aparecer na 'pergunta'.")

    outras = c.get("outras")
    if not isinstance(outras, list) or len(outras) != 2:
        erros.append("'outras' deve ter exatamente 2 itens.")
    else:
        for i, o in enumerate(outras):
            if not isinstance(o, dict):
                erros.append(f"outras[{i}] deve ser um objeto.")
                continue
            for k in ("en", "errado", "certo"):
                v = o.get(k)
                if not isinstance(v, str) or not v.strip():
                    erros.append(f"outras[{i}].{k} está vazio.")
                elif len(v) > LIMITES[f"outras.{k}"]:
                    erros.append(f"outras[{i}].{k} tem {len(v)} caracteres; o máximo é {LIMITES['outras.' + k]}.")

    b3 = c.get("banner3")
    if not isinstance(b3, dict):
        erros.append("'banner3' ausente.")
    else:
        visual = b3.get("visual")
        if visual not in ("flashcard", "chat"):
            erros.append("banner3.visual deve ser \"flashcard\" ou \"chat\".")
        elif visual_esperado and visual != visual_esperado:
            erros.append(f"banner3.visual deste quiz deve ser \"{visual_esperado}\".")
        for k in ("titulo_1", "titulo_2"):
            v = b3.get(k)
            if not isinstance(v, str) or not v.strip():
                erros.append(f"banner3.{k} está vazio.")
            elif len(v) > LIMITES[f"banner3.{k}"]:
                erros.append(f"banner3.{k} tem {len(v)} caracteres; o máximo é {LIMITES['banner3.' + k]}.")
        if visual == "flashcard":
            fc = b3.get("flashcard") or {}
            for k in ("frente", "verso"):
                v = fc.get(k)
                if not isinstance(v, str) or not v.strip():
                    erros.append(f"banner3.flashcard.{k} está vazio.")
                elif len(v) > LIMITES[f"flashcard.{k}"]:
                    erros.append(f"banner3.flashcard.{k} tem {len(v)} caracteres; o máximo é {LIMITES['flashcard.' + k]}.")
        if visual == "chat":
            chat = b3.get("chat")
            if not isinstance(chat, list) or not 2 <= len(chat) <= 3:
                erros.append("banner3.chat deve ter 2 ou 3 balões.")
            else:
                for i, m in enumerate(chat):
                    if not isinstance(m, dict) or m.get("autor") not in ("usuario", "ia"):
                        erros.append(f"banner3.chat[{i}].autor deve ser \"usuario\" ou \"ia\".")
                    elif not isinstance(m.get("texto"), str) or not m["texto"].strip():
                        erros.append(f"banner3.chat[{i}].texto está vazio.")
                    elif len(m["texto"]) > LIMITES["chat.texto"]:
                        erros.append(f"banner3.chat[{i}].texto tem {len(m['texto'])} caracteres; o máximo é {LIMITES['chat.texto']}.")
        dest = b3.get("destaques")
        if not isinstance(dest, list) or len(dest) != 2:
            erros.append("banner3.destaques deve ter exatamente 2 itens.")
        else:
            for i, d in enumerate(dest):
                if not isinstance(d, dict) or d.get("icone") not in ("som", "mic"):
                    erros.append(f"banner3.destaques[{i}].icone deve ser \"som\" ou \"mic\".")
                elif not isinstance(d.get("texto"), str) or not d["texto"].strip():
                    erros.append(f"banner3.destaques[{i}].texto está vazio.")
                elif len(d["texto"]) > LIMITES["destaques.texto"]:
                    erros.append(f"banner3.destaques[{i}].texto tem {len(d['texto'])} caracteres; o máximo é {LIMITES['destaques.texto']}.")
        if b3.get("tela") not in cfg.get("telas_disponiveis", ["treino"]):
            erros.append(f"banner3.tela deve ser uma destas: {', '.join(cfg.get('telas_disponiveis', ['treino']))}.")

    # Banner 1 sem cara de propaganda
    for campo in ("contexto", "frase", "pergunta", "opcao_a", "opcao_b"):
        if "zaldemy" in c[campo].lower():
            erros.append(f"O banner 1 não pode citar Zaldemy (campo '{campo}').")

    # Espanhol: nada de "IA" nos banners
    if idioma == "es":
        for t in textos_dos_banners(c):
            if re.search(r"\bIA\b", t):
                erros.append(f"Em espanhol não use \"IA\" nos banners (trecho: \"{t}\"). Use \"inteligencia artificial\" ou reformule.")
                break

    narr = c.get("narracao")
    maxn = cfg.get("narracao_max_caracteres", [400, 400, 400])
    if not isinstance(narr, list) or len(narr) != 3 or not all(isinstance(n, str) and n.strip() for n in narr):
        erros.append("'narracao' deve ter exatamente 3 textos não vazios.")
    else:
        for i, n in enumerate(narr):
            if re.search(r"\bIA\b|\bI\.A\.", n):
                erros.append(f"narracao[{i}] usa \"IA\": escreva por extenso.")
            if len(n) > maxn[i]:
                erros.append(f"narracao[{i}] tem {len(n)} caracteres; o máximo é {maxn[i]}. Encurte.")
        inicio = "respuesta" if idioma == "es" else "resposta"
        if not normalizar(narr[1]).startswith(inicio):
            erros.append(f"narracao[1] deve começar com \"{inicio.capitalize()}:\".")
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

def escolher_correta(dia: date, idioma: str) -> str:
    """Alterna A/B por dia (e desencontra os idiomas), para a resposta não ser sempre B."""
    return "AB"[(dia.toordinal() + (1 if idioma == "es" else 0)) % 2]


def escolher_visual(historico: Historico, idioma: str, dia: date) -> str:
    ultimo = historico.ultimo_visual(idioma, dia.isoformat())
    if ultimo == "flashcard":
        return "chat"
    if ultimo == "chat":
        return "flashcard"
    return "flashcard" if dia.toordinal() % 2 == 0 else "chat"


def gerar_conteudo(cfg: dict, idioma: str, dia: date, historico: Historico,
                   gerador: GeradorTexto | None = None, pedido_extra: str = "") -> dict:
    gerador = gerador or GeradorTexto(cfg)
    # Sem excluir a data de hoje: se o dia está sendo refeito, o quiz anterior também não pode voltar.
    usadas = historico.palavras_proibidas(idioma)
    cenarios = historico.cenarios_recentes(idioma, 10)
    correta = escolher_correta(dia, idioma)
    visual = escolher_visual(historico, idioma, dia)
    base = montar_prompt(cfg, idioma, dia, usadas, cenarios, visual, correta, pedido_extra)
    log.info("[%s] Pedindo o quiz ao Claude (%s): correta=%s, visual=%s, %d palavras proibidas",
             idioma, gerador.provedor, correta, visual, len(usadas))

    prompt = base
    for tentativa in range(1, MAX_TENTATIVAS + 1):
        texto = gerador.gerar(prompt)
        try:
            conteudo = extrair_json(texto)
            montar_narracao(conteudo, cfg, idioma)
            erros = validar(conteudo, idioma, cfg, correta, visual)
            if not erros:
                erros = checar_repeticao(conteudo, usadas, cenarios)
        except (ValueError, json.JSONDecodeError) as e:
            conteudo, erros = None, [f"JSON inválido: {e}"]
        if not erros:
            conteudo["correta"] = conteudo["correta"].strip().upper()
            log.info("[%s] Quiz aceito na tentativa %d: '%s'", idioma, tentativa, conteudo["palavra"])
            return conteudo
        log.warning("[%s] Tentativa %d/%d rejeitada: %s", idioma, tentativa, MAX_TENTATIVAS, " | ".join(erros))
        anterior = json.dumps(conteudo, ensure_ascii=False) if conteudo else texto[:3000]
        prompt = (base + "\n\nSUA RESPOSTA ANTERIOR FOI REJEITADA. Corrija estes problemas e responda de novo com o JSON completo:\n- "
                  + "\n- ".join(erros) + "\n\nResposta anterior:\n" + anterior)
    raise ErroProvedor(f"[{idioma}] Nenhum quiz válido em {MAX_TENTATIVAS} tentativas")
