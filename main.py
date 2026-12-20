"""Sistema diário de banners e vídeos do Zaldemy.

Uso:
  python main.py [--data AAAA-MM-DD] [--idiomas pt,es] [--conteudo arquivo.json]
                 [--voz-teste] [--sem-video] [--forcar]
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

from zaldemy.config import RAIZ, carregar_config, carregar_env
from zaldemy.conteudo import GeradorTexto, finais, gerar_conteudo, montar_narracao, validar
from zaldemy.descricoes import texto_arquivo
from zaldemy.historico import Historico, checar_repeticao, registro_de_publicacao
from zaldemy.render import renderizar_banners
from zaldemy.tts import gerar_falas
from zaldemy.video import escolher_musica, montar_video

log = logging.getLogger("zaldemy")


def configurar_log() -> None:
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8")
        except Exception:
            pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )


def ler_argumentos(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Gera os banners, as narrações e os vídeos diários do Zaldemy.")
    p.add_argument("--data", help="Data do conteúdo (AAAA-MM-DD). Padrão: hoje.")
    p.add_argument("--idiomas", help="Idiomas separados por vírgula (pt,es). Padrão: os do config.json.")
    p.add_argument("--conteudo", help="JSON pronto (pula o LLM). Aceita {idioma} no caminho, ex.: exemplos/frases_{idioma}.json")
    p.add_argument("--voz-teste", action="store_true", help="Gera WAVs mudos em vez de chamar o Google TTS.")
    p.add_argument("--sem-video", action="store_true", help="Não monta o MP4 (nem grava no histórico).")
    p.add_argument("--sem-musica", action="store_true", help="Monta o vídeo sem música de fundo.")
    p.add_argument("--forcar", action="store_true", help="Refaz mesmo que a pasta do dia já exista.")
    p.add_argument("--pedido", default="", help="Pedido extra só para este quiz (ex.: \"tema de Natal\").")
    p.add_argument("--teste", action="store_true",
                   help="Execução de teste: salva em output/_testes/ e não grava no histórico.")
    return p.parse_args(argv)


def idiomas_da_execucao(args, cfg) -> list[str]:
    if args.idiomas:
        return [i.strip() for i in args.idiomas.split(",") if i.strip()]
    if args.conteudo and "{idioma}" not in args.conteudo:
        m = re.search(r"_(pt|es)\.json$", args.conteudo)
        return [m.group(1) if m else "pt"]
    return list(cfg.get("idiomas", ["pt", "es"]))


def carregar_conteudo_pronto(args, idioma: str, cfg: dict, historico: Historico, dia: date) -> dict:
    caminho = Path(args.conteudo.replace("{idioma}", idioma))
    if not caminho.is_absolute():
        caminho = (Path.cwd() / caminho) if (Path.cwd() / caminho).exists() else RAIZ / caminho
    with open(caminho, encoding="utf-8") as f:
        conteudo = json.load(f)
    montar_narracao(conteudo, cfg, idioma)
    erros = validar(conteudo, idioma, cfg)
    if erros:
        raise ValueError(f"{caminho.name} é inválido: " + " | ".join(erros))
    repet = checar_repeticao(conteudo, historico.palavras_usadas(idioma, dia.isoformat()),
                             historico.temas_recentes(idioma, conteudo.get("formato", ""), 10, dia.isoformat()))
    if repet:
        log.warning("[%s] Conteúdo pronto repete o histórico (seguindo mesmo assim): %s", idioma, " | ".join(repet))
    log.info("[%s] Usando conteúdo pronto de %s", idioma, caminho)
    return conteudo


def processar_idioma(idioma: str, dia: date, args, cfg: dict, historico: Historico, gerador) -> None:
    raiz_saida = RAIZ / "output" / "_testes" if args.teste else RAIZ / "output"
    pasta = raiz_saida / dia.isoformat() / idioma
    if pasta.exists():
        if not args.forcar:
            log.info("[%s] %s já existe: nada a fazer (use --forcar para refazer)", idioma, pasta)
            return
        shutil.rmtree(pasta)
    pasta.mkdir(parents=True, exist_ok=True)

    try:
        if args.conteudo:
            conteudo = carregar_conteudo_pronto(args, idioma, cfg, historico, dia)
        else:
            conteudo = gerar_conteudo(cfg, idioma, dia, historico, gerador, args.pedido)
        # "registro": o que os robôs gravam ao publicar (título + frases em inglês que não podem voltar).
        conteudo["registro"] = registro_de_publicacao(conteudo)
        (pasta / "conteudo.json").write_text(json.dumps(conteudo, ensure_ascii=False, indent=2), encoding="utf-8")

        pngs = renderizar_banners(cfg, idioma, conteudo, dia, pasta)
        info_voz: dict = {}
        fins = finais(cfg, idioma)
        wavs = gerar_falas(cfg, idioma, conteudo["narracao"], pasta, args.voz_teste, info_voz,
                           {rede: f["fala"] for rede, f in fins.items()})
        (pasta / "descricoes.txt").write_text(texto_arquivo(conteudo, idioma, cfg, info_voz.get("provedor")),
                                             encoding="utf-8")

        if args.sem_video:
            log.info("[%s] --sem-video: vídeo não gerado e histórico não atualizado", idioma)
            return
        musica = None if args.sem_musica else escolher_musica(cfg, dia)
        # Um vídeo por rede: muda só o fim (banner 3 e a última frase da narração).
        # video.mp4 = TikTok; video_instagram.mp4 e video_facebook.mp4 = Reels.
        for rede in fins:
            destino = pasta / ("video.mp4" if rede == "tiktok" else f"video_{rede}.mp4")
            b3 = pngs[2] if rede == "tiktok" else pasta / f"banner3_{rede}.png"
            montar_video([pngs[0], pngs[1], b3], [wavs[0], wavs[1], info_voz["fala3"][rede]], cfg,
                         destino, f"{idioma}/{rede}", musica)
        repete = checar_repeticao(conteudo, historico.palavras_usadas(idioma, dia.isoformat()), [])
        if args.teste:
            log.info("[%s] Execução de teste: histórico não atualizado", idioma)
        elif args.conteudo and repete:
            log.info("[%s] Conteúdo pronto já está no histórico: não registrado de novo", idioma)
        else:
            historico.registrar(idioma, dia, conteudo)
        log.info("[%s] Pronto: %s", idioma, pasta)
    except Exception:
        # Pasta incompleta é renomeada, para a próxima execução tentar de novo.
        falha = pasta.with_name(f"{idioma}_falhou")
        if falha.exists():
            shutil.rmtree(falha, ignore_errors=True)
        try:
            pasta.rename(falha)
            log.error("[%s] Arquivos parciais guardados em %s", idioma, falha)
        except OSError:
            pass
        raise


def usar_certificados_do_windows() -> None:
    """Faz o Python confiar nos mesmos certificados que o Windows.

    Necessário em redes que inspecionam HTTPS (escola, empresa, antivírus), onde o
    certificado da rede está instalado no Windows mas não no pacote certifi do Python.
    """
    try:
        import truststore

        truststore.inject_into_ssl()
    except Exception as e:  # pragma: no cover
        log.warning("Não consegui usar os certificados do Windows (truststore): %s", e)


def iniciar_aprovacao(dia: date) -> None:
    """Abre, em segundo plano, o processo que manda o vídeo pelo Telegram e publica quando aprovado."""
    python = RAIZ / ".venv" / "Scripts" / "python.exe"
    (RAIZ / "logs").mkdir(exist_ok=True)
    saida = open(RAIZ / "logs" / f"{date.today().isoformat()}_tiktok.log", "a", encoding="utf-8")
    cmd = [str(python if python.exists() else sys.executable), str(RAIZ / "tiktok" / "run_daily.py"),
           "--data", dia.isoformat(), "--aguardar"]
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    base = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    for flags in (base | 0x01000000, base):  # 0x01000000 = CREATE_BREAKAWAY_FROM_JOB (sobrevive à tarefa)
        try:
            subprocess.Popen(cmd, cwd=RAIZ, env=env, stdout=saida, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, creationflags=flags)
            log.info("Aprovação pelo Telegram: processo iniciado (log em logs/%s_tiktok.log)", date.today().isoformat())
            return
        except OSError:
            continue
    log.warning("Não consegui iniciar a aprovação pelo Telegram; a publicação agendada vai cuidar disso")


def main(argv=None) -> int:
    configurar_log()
    usar_certificados_do_windows()
    carregar_env()
    args = ler_argumentos(argv)
    cfg = carregar_config()
    try:
        dia = date.fromisoformat(args.data) if args.data else date.today()
    except ValueError:
        log.error("Data inválida: %s (use AAAA-MM-DD)", args.data)
        return 2
    idiomas = idiomas_da_execucao(args, cfg)
    log.info("=== Zaldemy banners: %s, idiomas %s%s ===", dia.isoformat(), ",".join(idiomas),
             " (voz de teste)" if args.voz_teste else "")

    historico = Historico()
    gerador = None
    if not args.conteudo:
        try:
            gerador = GeradorTexto(cfg)
        except Exception as e:
            log.error("%s", e)
            return 1

    falhas = []
    for idioma in idiomas:
        if idioma not in cfg["textos"]:
            log.error("Idioma sem configuração em config.json: %s", idioma)
            falhas.append(idioma)
            continue
        try:
            processar_idioma(idioma, dia, args, cfg, historico, gerador)
        except Exception as e:
            log.exception("[%s] FALHOU: %s", idioma, e)
            falhas.append(idioma)

    idioma_pub = "pt" if "pt" in idiomas else ("es" if "es" in idiomas else "")
    if (idioma_pub and idioma_pub not in falhas and not args.teste and not args.sem_video
            and not args.conteudo and not os.environ.get("ZALDEMY_SEM_AGUARDAR")):
        iniciar_aprovacao(dia)

    if falhas:
        log.error("=== Terminou com falha em: %s ===", ", ".join(falhas))
        return 1
    log.info("=== Concluído sem erros ===")
    return 0


if __name__ == "__main__":
    # Se a tarefa acordou o PC da suspensão, o Windows o põe para dormir de novo em ~2 min
    # sem uso. Isto mantém o PC acordado enquanto o programa roda (a tela pode apagar).
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)  # CONTINUOUS | SYSTEM_REQUIRED
    sys.exit(main())
