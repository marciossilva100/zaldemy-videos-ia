"""Descrições de TikTok, Instagram e Facebook, montadas a partir dos textos fixos do config.json."""
from __future__ import annotations


def credito_da_voz(cfg: dict, idioma: str, provedor_voz: str | None) -> str:
    """Crédito exigido pelo plano grátis da ElevenLabs; vazio se a voz foi de outro provedor."""
    if provedor_voz != "elevenlabs":
        return ""
    return cfg["textos"][idioma]["descricao"].get("credito_elevenlabs", "")


def montar_descricoes(conteudo: dict, idioma: str, cfg: dict, provedor_voz: str | None = None) -> dict[str, str]:
    d = cfg["textos"][idioma]["descricao"]
    credito = credito_da_voz(cfg, idioma, provedor_voz)
    tags = f"{credito}\n\n{d['hashtags']}" if credito else d["hashtags"]
    visual = conteudo.get("banner3", {}).get("visual", "flashcard")
    frase_recurso = d["frase_recurso"].get(visual) or next(iter(d["frase_recurso"].values()))

    topo = (
        f"{conteudo['gancho_descricao']} {conteudo['emoji_descricao']} {conteudo['pergunta']}\n\n"
        f"🅰️ {conteudo['opcao_a']}\n"
        f"🅱️ {conteudo['opcao_b']}\n\n"
        f"{d['comente']}"
    )
    tiktok = (
        f"{topo}\n\n{d['salve_tiktok']}\n\n"
        f"{frase_recurso}. {d['gratis']} {d['procure']}\n\n{tags}"
    )
    instagram = (
        f"{topo}\n\n{d['salve_instagram']}\n\n"
        f"{frase_recurso}. {d['gratis']} {d['link_bio']}\n\n{tags}"
    )
    facebook = (
        f"{topo}\n\n{d['salve_tiktok']}\n\n"
        f"{frase_recurso}. {d['gratis']} {d['link_descricao']}\n\n{d['links_facebook']}\n\n{tags}"
    )
    return {"tiktok": tiktok, "instagram": instagram, "facebook": facebook}


def texto_arquivo(conteudo: dict, idioma: str, cfg: dict, provedor_voz: str | None = None) -> str:
    desc = montar_descricoes(conteudo, idioma, cfg, provedor_voz)
    linhas = ["=== NARRAÇÃO ==="]
    for i, n in enumerate(conteudo["narracao"], start=1):
        linhas.append(f"Banner {i}: {n.replace('⟦', '').replace('⟧', '')}")
    for rede, fim in cfg["textos"][idioma].get("finais", {}).items():
        linhas.append(f"Final no {rede}: {fim['fala']}")
    linhas += ["", "=== TIKTOK ===", desc["tiktok"], "", "=== INSTAGRAM ===", desc["instagram"], "",
               "=== FACEBOOK ===", desc["facebook"], ""]
    return "\n".join(linhas)
