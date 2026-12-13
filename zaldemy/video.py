"""Montagem do vídeo com ffmpeg: banners fixos, transição em fade e uma fala por banner."""
from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

from .config import RAIZ
from .tts import duracao_wav

log = logging.getLogger(__name__)


class ErroVideo(Exception):
    pass


def caminho_ffmpeg() -> str:
    no_path = shutil.which("ffmpeg")
    if no_path:
        return no_path
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


PASTA_MUSICA = RAIZ / "assets" / "musica"
FORMATOS_MUSICA = (".wav", ".mp3", ".m4a", ".ogg", ".aac", ".flac")
VOLUMES_MUSICA = {"muito_baixo": 0.06, "baixo": 0.10, "medio": 0.16}


def listar_musicas() -> list[Path]:
    if not PASTA_MUSICA.exists():
        return []
    return sorted(p for p in PASTA_MUSICA.iterdir() if p.suffix.lower() in FORMATOS_MUSICA)


def escolher_musica(cfg: dict, dia) -> Path | None:
    """Música de fundo do dia conforme config.json ("arquivo": nome, "alternar" ou "" para nenhuma)."""
    arquivo = (cfg.get("musica", {}).get("arquivo") or "").strip()
    if not arquivo or arquivo.lower() == "nenhuma":
        return None
    if arquivo.lower() == "alternar":
        lista = listar_musicas()
        return lista[dia.toordinal() % len(lista)] if lista else None
    caminho = PASTA_MUSICA / arquivo
    if not caminho.exists():
        log.warning("Música de fundo não encontrada: %s (vídeo sai sem música)", caminho)
        return None
    return caminho


def volume_musica(cfg: dict) -> float:
    v = cfg.get("musica", {}).get("volume", "baixo")
    return float(VOLUMES_MUSICA.get(v, v)) if not isinstance(v, (int, float)) else float(v)


def filtro_musica(entrada: str, saida: str, total: float, falas: list[tuple[float, float]], cfg: dict) -> str:
    """Filtro do ffmpeg para a música: volume baixo, ainda mais baixo durante as falas, fade no início e no fim."""
    base = volume_musica(cfg)
    abaixar = float(cfg.get("musica", {}).get("abaixar_na_fala", 0.4))
    r = 0.25  # rampa (s) para abaixar e voltar
    partes = [f"clip(min((t-{ini - r:.3f})/{r},({ini + dur + r:.3f}-t)/{r}),0,1)" for ini, dur in falas]
    fala = partes[0] if partes else "0"
    for p in partes[1:]:
        fala = f"max({fala},{p})"
    expr = f"{base:.4f}*(1-{1 - abaixar:.3f}*{fala})"
    fade_out = max(total - 1.2, 0)
    return (f"[{entrada}]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{total:.3f},asetpts=PTS-STARTPTS,"
            f"volume=volume='{expr}':eval=frame,afade=t=in:d=0.4,afade=t=out:st={fade_out:.3f}:d=1.2[{saida}]")


def calcular_tempos(duracoes_fala: list[float], cfg_video: dict) -> dict:
    """Durações de cada banner, offsets do xfade e início de cada fala."""
    atraso = cfg_video["atraso_inicial"]
    pausas = cfg_video["pausas"]
    T = cfg_video["transicao"]
    for p in pausas:
        if p <= T:
            raise ErroVideo(f"Cada pausa ({p} s) precisa ser maior que a transição ({T} s)")
    d = [atraso + fala + pausas[i] for i, fala in enumerate(duracoes_fala)]
    offsets = []
    acumulado = 0.0
    for i in range(len(d) - 1):
        acumulado += d[i]
        offsets.append(acumulado - (i + 1) * T)  # offset_1 = d0 - T, offset_2 = d0 + d1 - 2T
    inicios = []
    for i in range(len(d)):
        inicios.append(sum(d[j] - T for j in range(i)) + atraso)
    total = sum(d) - (len(d) - 1) * T
    return {"duracoes": d, "offsets": offsets, "inicios": inicios, "total": total, "T": T}


def montar_video(pngs: list[Path], wavs: list[Path], cfg: dict, destino: Path, idioma: str = "",
                 musica: Path | None = None) -> float:
    cv = cfg["video"]
    fps = cv.get("fps", 30)
    duracoes_fala = [duracao_wav(w) for w in wavs]
    tempos = calcular_tempos(duracoes_fala, cv)
    d, T = tempos["duracoes"], tempos["T"]

    cmd = [caminho_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error"]
    for png, dur in zip(pngs, d):
        cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.3f}", "-i", str(png)]
    for wav in wavs:
        cmd += ["-i", str(wav)]
    if musica:
        cmd += ["-stream_loop", "-1", "-i", str(musica)]

    n = len(pngs)
    filtros = []
    for i in range(n):
        filtros.append(f"[{i}:v]scale=1080:1920,setsar=1,fps={fps},format=yuv420p[v{i}]")
    anterior = "v0"
    for i in range(1, n):
        saida = "vout" if i == n - 1 else f"x{i}"
        filtros.append(f"[{anterior}][v{i}]xfade=transition=fade:duration={T}:offset={tempos['offsets'][i - 1]:.3f}[{saida}]")
        anterior = saida
    rotulos_audio = []
    for i in range(n):
        ms = int(round(tempos["inicios"][i] * 1000))
        filtros.append(f"[{n + i}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={ms}:all=1[a{i}]")
        rotulos_audio.append(f"[a{i}]")
    total = tempos["total"]
    filtros.append(
        f"{''.join(rotulos_audio)}amix=inputs={n}:normalize=0:duration=longest,apad,atrim=0:{total:.3f}"
        + ("[voz]" if musica else "[aout]")
    )
    if musica:
        falas = list(zip(tempos["inicios"], duracoes_fala))
        filtros.append(filtro_musica(f"{2 * n}:a", "mus", total, falas, cfg))
        filtros.append("[voz][mus]amix=inputs=2:normalize=0:duration=first[aout]")
    cmd += [
        "-filter_complex", ";".join(filtros),
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(fps),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-t", f"{total:.3f}", "-movflags", "+faststart", str(destino),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise ErroVideo(f"ffmpeg falhou: {proc.stderr.strip()[-800:]}")

    if musica:
        log.info("[%s] Música de fundo: %s (volume %s)", idioma, musica.name, cfg.get("musica", {}).get("volume", "baixo"))
    log.info("[%s] Vídeo gerado: %s (%.2f s; banners %s; offsets %s)", idioma, destino.name, total,
             ", ".join(f"{x:.2f}" for x in d), ", ".join(f"{x:.2f}" for x in tempos["offsets"]))
    if total > cv.get("aviso_duracao_max", 20):
        log.warning("[%s] O vídeo tem %.1f s, acima de %s s. Encurte a narração.", idioma, total, cv.get("aviso_duracao_max", 20))
    return total
