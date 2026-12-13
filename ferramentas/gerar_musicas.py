"""Gera músicas de fundo originais no estilo "assobio alegre" (assobio + ukulele + estalos).

Tudo é sintetizado aqui, nota por nota, então as músicas são suas e não têm direitos autorais de terceiros.
Uso: .venv\\Scripts\\python ferramentas\\gerar_musicas.py   (grava em assets/musica/)
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 44100
RAIZ = Path(__file__).resolve().parent.parent
DESTINO = RAIZ / "assets" / "musica"
ESCALA = [0, 2, 4, 5, 7, 9, 11]
rng = np.random.default_rng(7)


def grau(d: int) -> int:
    """Grau da escala maior (0 = tônica, pode ser negativo ou passar de 6) em semitons."""
    return 12 * (d // 7) + ESCALA[d % 7]


def hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


# ----------------------------------------------------------------------------- instrumentos
def assobio(notas, tonica: int, bpm: float, total: int) -> np.ndarray:
    """Assobio: seno puro com deslize entre notas, vibrato e um pouco de sopro."""
    beat = 60 / bpm
    f = np.zeros(total)
    amp = np.zeros(total)
    t = 0.0
    anterior = None
    for d, dur in notas:
        ini, n = int(t * SR), int(dur * beat * SR)
        t += dur * beat
        if d is None:
            anterior = None
            continue
        alvo = hz(tonica + grau(d))
        k = np.arange(n) / SR
        partida = anterior if anterior else alvo * 0.97
        glide = alvo + (partida - alvo) * np.exp(-k / 0.025)
        vib = 1 + 0.007 * np.sin(2 * np.pi * 5.6 * k) * np.clip((k - 0.12) / 0.1, 0, 1)
        fim = min(ini + n, total)
        f[ini:fim] = (glide * vib)[: fim - ini]
        soa = int(n * (0.9 if dur >= 1 else 0.8))
        env = np.zeros(n)
        a, r = int(0.025 * SR), int(0.05 * SR)
        env[:soa] = 1.0
        env[:a] = np.linspace(0, 1, a)
        env[max(soa - r, 0):soa] *= np.linspace(1, 0, min(r, soa))
        amp[ini:fim] = np.maximum(amp[ini:fim], env[: fim - ini] * (0.85 + 0.15 * (dur >= 1)))
        anterior = alvo
    f[f == 0] = 1000.0
    fase = 2 * np.pi * np.cumsum(f) / SR
    tom = np.sin(fase) + 0.025 * np.sin(2 * fase)
    sopro = rng.standard_normal(total) * np.sin(fase) * 0.06
    return (tom + sopro) * amp


_cache_corda: dict = {}


def corda(midi: int, dur: float = 1.4) -> np.ndarray:
    """Corda dedilhada (Karplus-Strong), som de ukulele."""
    if midi in _cache_corda:
        return _cache_corda[midi]
    n = int(dur * SR)
    p = int(round(SR / hz(midi)))
    y = np.zeros(n + p + 1)
    y[: p + 1] = rng.uniform(-1, 1, p + 1)
    y[: p + 1] -= y[: p + 1].mean()
    i = p + 1
    while i < len(y):
        j = min(i + p, len(y))
        y[i:j] = 0.497 * (y[i - p:j - p] + y[i - p - 1:j - p - 1])
        i = j
    s = y[p + 1:]
    s = np.convolve(s, [0.5, 0.5], mode="same")  # menos brilho
    _cache_corda[midi] = s
    return s


def acorde_ukulele(raiz_grau: int, tonica_uke: int) -> list[int]:
    notas = [tonica_uke + grau(raiz_grau + k) for k in (0, 2, 4)]
    return sorted(notas + [notas[0] + 12])


def soma(buf: np.ndarray, som: np.ndarray, ini: int, ganho: float) -> None:
    if ini >= len(buf):
        return
    fim = min(ini + len(som), len(buf))
    buf[ini:fim] += som[: fim - ini] * ganho


def ruido_curto(dur: float, decai: float, agudo: bool = True) -> np.ndarray:
    n = int(dur * SR)
    r = rng.standard_normal(n)
    if agudo:
        r = np.diff(r, prepend=0.0)
    return r * np.exp(-np.arange(n) / (decai * SR))


# ----------------------------------------------------------------------------- música
def musica(melodia, acordes, tonica: int, bpm: float, compassos: int = 16) -> np.ndarray:
    beat = 60 / bpm
    total = int(compassos * 4 * beat * SR) + int(1.5 * SR)
    for c in range(0, len(melodia), 1):
        assert abs(sum(d for _, d in melodia[c]) - 4) < 1e-9, f"compasso {c + 1} não soma 4 tempos"
    notas = [n for _ in range(compassos // len(melodia)) for comp in melodia for n in comp]

    voz = assobio(notas, tonica, bpm, total)

    uke = np.zeros(total)
    baixo = np.zeros(total)
    perc = np.zeros(total)
    tonica_uke = tonica - 24 if tonica - 24 >= 57 else tonica - 12  # região do ukulele (A3 a G#4)
    batida = [(0, "d", 1.0), (2, "d", 0.7), (3, "u", 0.55), (5, "u", 0.6), (6, "d", 0.8), (7, "u", 0.5)]
    for comp in range(compassos):
        raiz = acordes[comp % len(acordes)]
        cordas = acorde_ukulele(raiz, tonica_uke)
        ini_comp = comp * 4 * beat
        for colcheia, direcao, forca in batida:
            ordem = cordas if direcao == "d" else cordas[::-1]
            for k, m in enumerate(ordem):
                t = ini_comp + colcheia * beat / 2 + k * 0.011
                soma(uke, corda(m), int(t * SR), forca * 0.28)
        nota_baixo = tonica - 36 + grau(raiz) % 12
        for tempo, g in ((0, 1.0), (2, 0.8), (2.5, 0.5)):
            n = int(0.45 * SR)
            k = np.arange(n) / SR
            s = (np.sin(2 * np.pi * hz(nota_baixo) * k) + 0.2 * np.sin(4 * np.pi * hz(nota_baixo) * k))
            s *= np.exp(-k / 0.18) * np.clip(k / 0.005, 0, 1)
            soma(baixo, s, int((ini_comp + tempo * beat) * SR), 0.55 * g)
        for tempo in (1, 3):  # estalo de dedos no 2 e no 4
            soma(perc, ruido_curto(0.12, 0.018), int((ini_comp + tempo * beat) * SR), 0.35)
        for colcheia in range(8):  # chocalho bem leve
            soma(perc, ruido_curto(0.05, 0.008), int((ini_comp + colcheia * beat / 2) * SR),
                 0.06 if colcheia % 2 else 0.035)

    # eco curto no assobio, para não soar seco
    eco = np.zeros(total)
    atraso = int(beat * 0.75 * SR)
    eco[atraso:] = voz[:-atraso] * 0.22
    esq = 0.55 * (voz + eco) + 0.62 * uke + 0.55 * baixo + 0.5 * perc
    dir_ = 0.55 * (voz + eco * 0.8) + 0.5 * uke + 0.55 * baixo + 0.55 * perc
    st = np.stack([esq, dir_], axis=1)
    fim = int(compassos * 4 * beat * SR)
    st = st[: fim + int(0.8 * SR)]
    st[-int(0.8 * SR):] *= np.linspace(1, 0, int(0.8 * SR))[:, None]
    st /= np.max(np.abs(st)) / 0.89
    return st


def gravar(nome: str, st: np.ndarray) -> Path:
    DESTINO.mkdir(parents=True, exist_ok=True)
    caminho = DESTINO / nome
    pcm = (st * 32767).astype("<i2")
    with wave.open(str(caminho), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return caminho


I, II, III, IV, V, VI = 0, 1, 2, 3, 4, 5
MUSICAS = {
    "assobio_ensolarado.wav": dict(  # Dó maior, I-V-vi-IV
        tonica=84, bpm=116, acordes=[I, V, VI, IV],
        melodia=[
            [(-3, .5), (0, .5), (2, 1), (1, .5), (0, .5), (1, 1)],
            [(-1, .5), (1, .5), (4, 1.5), (2, .5), (1, 1)],
            [(0, .5), (2, .5), (5, 1), (4, .5), (2, .5), (0, 1)],
            [(-2, .5), (0, .5), (3, 1), (2, .5), (1, .5), (0, 1)],
            [(2, 1), (4, .5), (2, .5), (0, 1), (None, 1)],
            [(1, .5), (2, .5), (1, .5), (-1, .5), (-3, 1), (None, 1)],
            [(-2, .5), (0, .5), (2, .5), (5, .5), (4, 1), (2, 1)],
            [(3, .5), (2, .5), (1, 1.5), (0, 1.5)],
        ]),
    "assobio_saltitante.wav": dict(  # Fá maior, I-vi-IV-V
        tonica=77, bpm=104, acordes=[I, VI, IV, V],
        melodia=[
            [(0, .5), (None, .5), (0, .5), (2, .5), (4, 1), (2, 1)],
            [(5, .5), (4, .5), (2, .5), (0, .5), (2, 2)],
            [(3, .5), (None, .5), (3, .5), (5, .5), (7, 1), (5, 1)],
            [(4, .5), (3, .5), (2, .5), (1, .5), (4, 2)],
            [(0, .5), (None, .5), (0, .5), (2, .5), (4, 1), (7, 1)],
            [(5, 1), (4, .5), (2, .5), (0, 2)],
            [(3, .5), (2, .5), (3, .5), (5, .5), (4, 1), (3, 1)],
            [(2, .5), (1, .5), (-1, 1), (0, 2)],
        ]),
    "assobio_passeio.wav": dict(  # Sol maior, I-IV-I-V
        tonica=79, bpm=124, acordes=[I, IV, I, V],
        melodia=[
            [(4, .75), (2, .25), (0, .5), (2, .5), (4, 1), (4, 1)],
            [(5, .75), (3, .25), (0, .5), (3, .5), (5, 2)],
            [(4, .5), (5, .5), (4, .5), (2, .5), (0, 1), (2, 1)],
            [(1, .75), (-1, .25), (-3, 1), (1, 1), (None, 1)],
            [(4, .75), (2, .25), (0, .5), (2, .5), (4, .5), (7, .5), (7, 1)],
            [(8, .75), (7, .25), (5, .5), (3, .5), (5, 2)],
            [(4, .5), (2, .5), (0, .5), (2, .5), (4, .5), (2, .5), (1, 1)],
            [(1, .5), (2, .5), (1, .5), (-1, .5), (0, 2)],
        ]),
}


def main() -> None:
    for nome, m in MUSICAS.items():
        st = musica(m["melodia"], m["acordes"], m["tonica"], m["bpm"])
        c = gravar(nome, st)
        print(f"{c.relative_to(RAIZ)}: {len(st) / SR:.1f} s")


if __name__ == "__main__":
    main()
