"""Descrições de TikTok, Instagram e Facebook, montadas a partir do conteúdo e dos textos fixos do config.json."""
from __future__ import annotations

from .historico import limpar_destaque

NUMEROS = ("1️⃣", "2️⃣", "3️⃣")


def credito_da_voz(cfg: dict, idioma: str, provedor_voz: str | None) -> str:
    """Crédito exigido pelo plano grátis da ElevenLabs; vazio se a voz foi de outro provedor."""
    if provedor_voz != "elevenlabs":
        return ""
    return cfg["textos"][idioma]["descricao"].get("credito_elevenlabs", "")


def _corpo(conteudo: dict) -> str:
    """O miolo da legenda: as 3 frases (formato "frases") ou o problema e a virada (formato "metodo")."""
    if conteudo.get("formato") == "frases":
        return "\n".join(f"{n} {f['en']} = {f['traducao']}"
                         for n, f in zip(NUMEROS, conteudo.get("frases", [])))
    cf = conteudo.get("como_funciona") or {}
    linhas = [f"{conteudo.get('apoio', '')} {conteudo.get('conclusao', '')}".strip()]
    linhas += [f"{'❌' if p.get('icone') == 'erro' else '✅'} {limpar_destaque(p.get('texto', ''))}"
               for p in cf.get("passos", [])]
    return "\n".join(linhas)


def montar_descricoes(conteudo: dict, idioma: str, cfg: dict, provedor_voz: str | None = None) -> dict[str, str]:
    d = cfg["textos"][idioma]["descricao"]
    formato = conteudo.get("formato", "frases")
    credito = credito_da_voz(cfg, idioma, provedor_voz)
    tags = f"{credito}\n\n{d['hashtags']}" if credito else d["hashtags"]
    frase_recurso = d["frase_recurso"].get(formato) or next(iter(d["frase_recurso"].values()))
    comente = d["comente"].get(formato, "") if isinstance(d["comente"], dict) else d["comente"]

    topo = (f"{limpar_destaque(conteudo['gancho_descricao'])} {conteudo['emoji_descricao']}\n\n"
            f"{_corpo(conteudo)}\n\n{comente}")
    tiktok = f"{topo}\n\n{d['salve_tiktok']}\n\n{frase_recurso}. {d['gratis']} {d['procure']}\n\n{tags}"
    instagram = f"{topo}\n\n{d['salve_instagram']}\n\n{frase_recurso}. {d['gratis']} {d['link_bio']}\n\n{tags}"
    facebook = (f"{topo}\n\n{d['salve_tiktok']}\n\n"
                f"{frase_recurso}. {d['gratis']} {d['link_descricao']}\n\n{d['links_facebook']}\n\n{tags}")
    return {"tiktok": tiktok, "instagram": instagram, "facebook": facebook}


def texto_arquivo(conteudo: dict, idioma: str, cfg: dict, provedor_voz: str | None = None) -> str:
    desc = montar_descricoes(conteudo, idioma, cfg, provedor_voz)
    linhas = ["=== NARRAÇÃO ==="]
    for i, n in enumerate(conteudo["narracao"], start=1):
        linhas.append(f"Banner {i}: {n.replace('⟦', '').replace('⟧', '').replace(' ‖ ', ' … ')}")
    for rede, fim in cfg["textos"][idioma].get("finais", {}).items():
        linhas.append(f"Final no {rede}: {fim['fala']}")
    linhas += ["", "=== TIKTOK ===", desc["tiktok"], "", "=== INSTAGRAM ===", desc["instagram"], "",
               "=== FACEBOOK ===", desc["facebook"], ""]
    return "\n".join(linhas)
