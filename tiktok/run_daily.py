"""Publica no TikTok o vídeo do dia gerado pelo sistema de banners.

Pega output/AAAA-MM-DD/<idioma>/video.mp4 e a seção "=== TIKTOK ===" de descricoes.txt.
Com "exigir_aprovacao = true" no config.toml (e o bot do Telegram configurado), só publica
depois que você aprovar pelo Telegram.

Uso:
  python tiktok/run_daily.py [--data AAAA-MM-DD] [--dry-run] [--private] [--gerar-se-faltar] [--aguardar]
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tiktok_poster import (ENTRADA_INVALIDA, RAIZ, carregar_cfg, configurar_log,  # noqa: E402
                           log, publicar)


def descricao_tiktok(arquivo: Path) -> str:
    texto = arquivo.read_text(encoding="utf-8")
    m = re.search(r"^=== TIKTOK ===\s*\n(.*?)(?=^=== |\Z)", texto, re.S | re.M)
    return m.group(1).strip() if m else ""


def garantir_video_do_dia(pasta: Path, dia: date, cfg: dict) -> None:
    """Se a geração do dia está rodando, espera por ela; se nem começou (ou falhou), gera agora."""
    video = pasta / "video.mp4"
    if video.exists():
        return
    if pasta.exists():
        log.info("A pasta do dia existe mas o vídeo ainda não: esperando a geração terminar (até 40 min)")
        fim = time.time() + 40 * 60
        while time.time() < fim and pasta.exists() and not video.exists():
            time.sleep(30)
        if video.exists():
            return
    log.info("Vídeo de %s não existe: gerando o conteúdo do dia agora", dia.isoformat())
    python = RAIZ / ".venv" / "Scripts" / "python.exe"
    import os
    env = dict(os.environ, ZALDEMY_SEM_AGUARDAR="1")
    r = subprocess.run([str(python if python.exists() else sys.executable), str(RAIZ / "main.py"),
                        "--data", dia.isoformat()], cwd=RAIZ, env=env)
    log.info("Geração terminou com código %d", r.returncode)


def preparar(pasta: Path):
    """(video, descrição do TikTok, palavras do quiz) ou None se faltar algo."""
    video, desc = pasta / "video.mp4", pasta / "descricoes.txt"
    if not video.exists() or not desc.exists():
        log.error("Não achei o vídeo e a descrição em %s (gere o conteúdo do dia primeiro)", pasta)
        return None
    texto = descricao_tiktok(desc)
    if not texto:
        log.error("O arquivo %s não tem a seção === TIKTOK ===", desc)
        return None
    palavras = []
    quiz = pasta / "conteudo.json"
    if quiz.exists():
        c = json.loads(quiz.read_text(encoding="utf-8"))
        palavras = c.get("registro") or [c.get("palavra", "")] + [o.get("en", "") for o in c.get("outras", [])]
    return video, texto, palavras


def main(argv=None) -> int:
    configurar_log()
    a = argparse.ArgumentParser(description="Publica no TikTok o vídeo do dia.")
    a.add_argument("--data", help="Data do vídeo (AAAA-MM-DD). Padrão: hoje.")
    a.add_argument("--dry-run", action="store_true", help="Faz tudo menos publicar, e descarta o rascunho.")
    a.add_argument("--private", action="store_true", help="Publica como \"Somente você\" (primeiro teste real).")
    a.add_argument("--pasta", help="Pasta com video.mp4 e descricoes.txt (padrão: a do dia).")
    a.add_argument("--gerar-se-faltar", action="store_true",
                   help="Se o vídeo do dia não existir, gera o conteúdo antes (ou espera a geração em andamento).")
    a.add_argument("--aguardar", action="store_true",
                   help="Só manda para aprovação e aguarda (usado logo depois da geração).")
    args = a.parse_args(argv)

    cfg = carregar_cfg()
    dia = date.fromisoformat(args.data) if args.data else date.today()
    from tiktok_poster import idioma_publicacao
    idioma = idioma_publicacao()
    pasta = Path(args.pasta).resolve() if args.pasta else RAIZ / cfg["pasta_saida"] / dia.isoformat() / idioma
    if not args.pasta:
        log.info("Idioma do vídeo a publicar: %s", "espanhol" if idioma == "es" else "português")

    import telegram_bot
    com_aprovacao = (cfg.get("exigir_aprovacao", False) and telegram_bot.configurado()
                     and not args.dry_run and not args.private and not args.pasta)
    if com_aprovacao:
        from aprovacao import aguardar_e_publicar
        garantir = (lambda: garantir_video_do_dia(pasta, dia, cfg)) if args.gerar_se_faltar else None
        return aguardar_e_publicar(dia, cfg, lambda: preparar(pasta), garantir)
    if args.aguardar:
        log.info("Aprovação pelo Telegram desligada: a publicação fica para o horário agendado.")
        return 0

    if args.gerar_se_faltar and not args.pasta:
        garantir_video_do_dia(pasta, dia, cfg)
    dados = preparar(pasta)
    if not dados:
        return ENTRADA_INVALIDA
    video, texto, palavras = dados
    codigo = publicar(video, texto, cfg, args.dry_run, args.private, palavras)
    sys.path.insert(0, str(RAIZ / "facebook"))
    import facebook_reels as meta
    if meta.ativo() and not args.private and not args.pasta:
        codigos = meta.publicar_meta(video.parent, args.dry_run, palavras)
        codigo = max([codigo, *codigos.values()])
    sys.path.insert(0, str(RAIZ / "youtube"))
    import youtube_shorts
    if youtube_shorts.ativo() and not args.private and not args.pasta:
        import humano
        humano.intervalo_entre_redes("youtube", args.dry_run)
        codigo = max(codigo, youtube_shorts.publicar(video, args.dry_run, palavras))
    return codigo


if __name__ == "__main__":
    # Se a tarefa acordou o PC da suspensão, o Windows o põe para dormir de novo em ~2 min
    # sem uso. Isto mantém o PC acordado enquanto o programa roda (a tela pode apagar).
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)  # CONTINUOUS | SYSTEM_REQUIRED
    sys.exit(main())
