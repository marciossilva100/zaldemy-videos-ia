"""Narração: ElevenLabs ou Google Cloud Text-to-Speech, sempre gravada em WAV."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import time
import wave
from pathlib import Path

import requests

log = logging.getLogger(__name__)

URL = "https://texttospeech.googleapis.com/v1/text:synthesize"
TAXA = 24000


class ErroTTS(Exception):
    pass


class ErroCota(ErroTTS):
    """Todas as chaves da ElevenLabs estão sem créditos."""


PAUSA_ELEVEN = Path(__file__).resolve().parent.parent / "data" / "elevenlabs_pausa.json"


def elevenlabs_pausada() -> dict | None:
    """{"ate": "AAAA-MM-DDTHH:MM", "motivo": ...} enquanto a ElevenLabs estiver pausada por falta de cota."""
    from datetime import datetime
    try:
        d = json.loads(PAUSA_ELEVEN.read_text(encoding="utf-8"))
        if datetime.fromisoformat(d["ate"]) > datetime.now():
            return d
    except (OSError, ValueError, KeyError):
        pass
    return None


def _reset_da_cota(chave: str) -> float | None:
    """Quando a cota desta chave volta (timestamp), se a chave puder ler a assinatura."""
    try:
        r = requests.get("https://api.elevenlabs.io/v1/user/subscription", headers={"xi-api-key": chave}, timeout=20)
        if r.status_code == 200:
            return r.json().get("next_character_count_reset_unix")
    except requests.RequestException:
        pass
    return None


def pausar_elevenlabs(motivo: str) -> dict:
    """Pausa a ElevenLabs até a cota voltar (data de renovação da assinatura; se não der para ler, 24 h)."""
    from datetime import datetime, timedelta
    agora = datetime.now().timestamp()
    resets = [r for r in (_reset_da_cota(k) for k in chaves_elevenlabs()) if r and r > agora + 60]
    if resets:
        ate = datetime.fromtimestamp(min(resets))
        origem = "renovação da cota"
    else:
        ate = datetime.now() + timedelta(hours=24)
        origem = "nova tentativa em 24 h (não consegui ler a data de renovação)"
    d = {"ate": ate.isoformat(timespec="minutes"), "motivo": motivo[:300], "origem": origem}
    PAUSA_ELEVEN.parent.mkdir(exist_ok=True)
    PAUSA_ELEVEN.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    log.warning("ElevenLabs sem cota: pausada até %s (%s). Até lá, a voz é a do Google.",
                ate.strftime("%d/%m %H:%M"), origem)
    return d


def despausar_elevenlabs() -> None:
    PAUSA_ELEVEN.unlink(missing_ok=True)


def duracao_wav(caminho: Path) -> float:
    with wave.open(str(caminho), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def _token_service_account(caminho: str) -> str:
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    cred = service_account.Credentials.from_service_account_file(
        caminho, scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    cred.refresh(Request())
    return cred.token


def nome_da_voz(cfg: dict, idioma: str, genero: str | None = None) -> str:
    """Voz do idioma conforme o gênero escolhido ("masculino" ou "feminino") no config.json.

    Aceita também o formato antigo, com um único campo "voz".
    """
    voz = cfg["tts"][idioma]
    genero = genero or cfg["tts"].get("genero", "masculino")
    return voz.get(genero) or voz.get("voz") or voz.get("masculino")


def texto_para_falar(cfg: dict, texto: str) -> str:
    """Aplica as pronúncias do config.json (ex.: Zaldemy -> Záldemy). Só muda o que é falado,
    não o que aparece nos banners e nas descrições."""
    for escrito, falado in cfg["tts"].get("pronuncia", {}).items():
        texto = re.sub(r"\b" + re.escape(escrito) + r"\b", falado, texto)
    return texto


class GoogleTTS:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.api_key = os.environ.get("GOOGLE_TTS_API_KEY", "").strip()
        self.sa = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
        self._token = None
        if not self.api_key and not self.sa:
            raise ErroTTS("Defina GOOGLE_TTS_API_KEY ou GOOGLE_APPLICATION_CREDENTIALS no .env")
        if not self.api_key and not os.path.exists(self.sa):
            raise ErroTTS(f"GOOGLE_APPLICATION_CREDENTIALS aponta para um arquivo que não existe: {self.sa}")

    def _cabecalhos_e_url(self) -> tuple[dict, str]:
        if self.api_key:
            # A chave vai no cabeçalho (não na URL), para nunca aparecer em logs e mensagens de erro.
            return {"Content-Type": "application/json; charset=utf-8", "X-Goog-Api-Key": self.api_key}, URL
        if not self._token:
            self._token = _token_service_account(self.sa)
        return {"Content-Type": "application/json; charset=utf-8", "Authorization": f"Bearer {self._token}"}, URL

    def sintetizar(self, texto: str, idioma: str, destino: Path, ingles: bool = False) -> float:
        voz = self.cfg["tts"][idioma]
        nome = nome_da_voz(self.cfg, idioma)
        codigo = voz["language_code"]
        if ingles:  # mesma voz (ex.: Chirp3-HD-Puck), falando inglês americano
            nome = re.sub(r"^[a-z]{2}-[A-Z]{2}", "en-US", nome)
            codigo = "en-US"
        corpo = {
            "input": {"text": texto if ingles else texto_para_falar(self.cfg, texto)},
            "voice": {"languageCode": codigo, "name": nome},
            "audioConfig": {
                "audioEncoding": "LINEAR16",
                "sampleRateHertz": TAXA,
                "speakingRate": voz.get("speaking_rate", self.cfg["tts"].get("speaking_rate", 1.0)),
            },
        }
        espera = 2
        for tentativa in range(1, 5):  # 1 chamada + até 3 retentativas
            cab, url = self._cabecalhos_e_url()
            try:
                r = requests.post(url, json=corpo, headers=cab, timeout=60)
            except requests.RequestException as e:
                if tentativa == 4:
                    raise ErroTTS(f"Falha de conexão com o Google TTS: {e}") from e
                log.warning("Google TTS: erro de conexão (%s); nova tentativa em %d s", e, espera)
                time.sleep(espera); espera *= 2
                continue
            if r.status_code == 200:
                audio = base64.b64decode(r.json()["audioContent"])
                destino.write_bytes(audio)
                return duracao_wav(destino)
            if r.status_code == 401 and self._token:
                self._token = None  # token expirado
            if (r.status_code == 429 or r.status_code >= 500) and tentativa < 4:
                log.warning("Google TTS respondeu %d; nova tentativa em %d s", r.status_code, espera)
                time.sleep(espera); espera *= 2
                continue
            raise ErroTTS(f"Google TTS respondeu {r.status_code}: {r.text[:300]}")
        raise ErroTTS("Google TTS falhou depois de 3 retentativas")


ELEVEN_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voz}"


def chaves_elevenlabs() -> list[str]:
    """Chaves do .env (ELEVENLABS_API_KEYS, separadas por vírgula; aceita também ELEVENLABS_API_KEY)."""
    bruto = os.environ.get("ELEVENLABS_API_KEYS", "") + "," + os.environ.get("ELEVENLABS_API_KEY", "")
    vistas = []
    for k in bruto.split(","):
        k = k.strip()
        if k and k not in vistas:
            vistas.append(k)
    return vistas


class ElevenLabsTTS:
    """Voz da ElevenLabs. Se uma chave acabar o limite (ou for recusada), passa para a próxima."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.el = cfg["tts"].get("elevenlabs", {})
        self.chaves = chaves_elevenlabs()
        self.atual = 0
        if not self.chaves:
            raise ErroTTS("Defina ELEVENLABS_API_KEYS no .env")
        if not self.el.get("voz"):
            raise ErroTTS('Defina "tts" > "elevenlabs" > "voz" (o código da voz) no config.json')

    def _corpo(self, texto: str, ingles: bool = False) -> dict:
        el = self.el
        corpo = {
            "text": texto if ingles else texto_para_falar(self.cfg, texto),
            "model_id": el.get("modelo_ingles", "eleven_turbo_v2_5") if ingles else el.get("modelo", "eleven_multilingual_v2"),
            "voice_settings": {
                "stability": el.get("stability", 0.4),
                "similarity_boost": el.get("similarity_boost", 0.8),
                "style": el.get("style", 0.3),
                "use_speaker_boost": el.get("use_speaker_boost", True),
                "speed": el.get("speed", 1.0),
            },
        }
        if ingles:
            corpo["language_code"] = "en"
        return corpo

    @staticmethod
    def _troca_de_chave(r: requests.Response) -> str | None:
        """Motivo para tentar a próxima chave, ou None se o erro não é da chave."""
        if r.status_code in (401, 402, 403):
            try:
                d = r.json().get("detail", {})
                motivo = d.get("status") or d.get("code") or ""
                msg = d.get("message", "")
            except Exception:
                motivo, msg = "", r.text[:200]
            return f"{r.status_code} {motivo}: {msg}".strip()
        if r.status_code == 429 and "quota" in r.text.lower():
            return "limite de créditos"
        return None

    @staticmethod
    def _e_cota(r: requests.Response) -> bool:
        t = r.text.lower()
        return "quota" in t or "credits" in t or "character_limit" in t

    def sintetizar(self, texto: str, idioma: str, destino: Path, ingles: bool = False) -> float:
        url = ELEVEN_URL.format(voz=self.el["voz"])
        params = {"output_format": "pcm_24000"}
        corpo = self._corpo(texto, ingles)
        problemas = []
        sem_cota = 0
        while self.atual < len(self.chaves):
            n_chave = self.atual + 1
            espera = 2
            for tentativa in range(1, 5):
                try:
                    r = requests.post(url, params=params, json=corpo, timeout=90,
                                      headers={"xi-api-key": self.chaves[self.atual], "Accept": "audio/pcm"})
                except requests.RequestException as e:
                    if tentativa == 4:
                        raise ErroTTS(f"Falha de conexão com a ElevenLabs: {e}") from e
                    log.warning("ElevenLabs: erro de conexão (%s); nova tentativa em %d s", e, espera)
                    time.sleep(espera); espera *= 2
                    continue
                if r.status_code == 200:
                    with wave.open(str(destino), "wb") as w:
                        w.setnchannels(1)
                        w.setsampwidth(2)
                        w.setframerate(TAXA)
                        w.writeframes(r.content)
                    return duracao_wav(destino)
                motivo = self._troca_de_chave(r)
                if motivo:
                    sem_cota += self._e_cota(r)
                    problemas.append(f"chave {n_chave}: {motivo}")
                    log.warning("ElevenLabs: chave %d recusada (%s)", n_chave, motivo)
                    break
                if (r.status_code == 429 or r.status_code >= 500) and tentativa < 4:
                    log.warning("ElevenLabs respondeu %d; nova tentativa em %d s", r.status_code, espera)
                    time.sleep(espera); espera *= 2
                    continue
                raise ErroTTS(f"ElevenLabs respondeu {r.status_code}: {r.text[:300]}")
            else:
                raise ErroTTS("ElevenLabs falhou depois de 3 retentativas")
            self.atual += 1
            if self.atual < len(self.chaves):
                log.info("ElevenLabs: passando para a chave %d", self.atual + 1)
        if problemas and sem_cota == len(problemas):
            raise ErroCota("Todas as chaves da ElevenLabs estão sem créditos: " + " | ".join(problemas))
        raise ErroTTS("Nenhuma chave da ElevenLabs funcionou: " + " | ".join(problemas))


def criar_tts(cfg: dict, provedor: str | None = None):
    provedor = (provedor or cfg["tts"].get("provedor", "google")).lower()
    if provedor == "elevenlabs":
        return ElevenLabsTTS(cfg)
    if provedor == "google":
        return GoogleTTS(cfg)
    raise ErroTTS(f'Provedor de voz desconhecido: "{provedor}" (use "elevenlabs" ou "google")')


def descricao_voz(cfg: dict, idioma: str = "pt") -> str:
    """Nome curto da voz em uso (para logs, painel e nome de amostras)."""
    if cfg["tts"].get("provedor", "google") == "elevenlabs":
        el = cfg["tts"].get("elevenlabs", {})
        return f"ElevenLabs-{el.get('voz', '?')}-{el.get('modelo', 'eleven_multilingual_v2')}"
    return nome_da_voz(cfg, idioma)


def wav_silencioso(texto: str, destino: Path, caracteres_por_s: float = 14.0) -> float:
    """WAV mudo com duração proporcional ao texto (para testar sem gastar a API).

    Conta só letras e números: espaços e pontuação quase não ocupam tempo de fala.
    """
    n = sum(1 for ch in texto if ch.isalnum())
    dur = max(1.0, n / caracteres_por_s)
    quadros = int(dur * TAXA)
    with wave.open(str(destino), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TAXA)
        w.writeframes(b"\x00\x00" * quadros)
    return quadros / TAXA


PASTA_FINAIS = Path(__file__).resolve().parent.parent / "assets" / "finais"


def _chave_final(cfg: dict, provedor: str, idioma: str, texto: str) -> str:
    """Identifica a gravação de um final: muda se mudar o texto, a voz ou o ajuste da voz."""
    if provedor == "elevenlabs":
        voz = cfg["tts"].get("elevenlabs", {})
    else:
        voz = {"nome": nome_da_voz(cfg, idioma),
               "rate": cfg["tts"][idioma].get("speaking_rate", cfg["tts"].get("speaking_rate", 1.0))}
    bruto = json.dumps([provedor, idioma, voz, texto_para_falar(cfg, texto)], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(bruto.encode("utf-8")).hexdigest()[:16]


def _finais_com(tts, provedor: str, cfg: dict, idioma: str, textos: dict[str, str]) -> dict[str, Path]:
    """Final de cada rede, gravado UMA vez e guardado em assets/finais (reaproveitado nos outros dias)."""
    PASTA_FINAIS.mkdir(parents=True, exist_ok=True)
    arquivos = {}
    for rede, texto in textos.items():
        destino = PASTA_FINAIS / f"{idioma}_{rede}_{provedor}_{_chave_final(cfg, provedor, idioma, texto)}.wav"
        if destino.exists():
            log.info("[%s] Final do %s: reaproveitado (%s)", idioma, rede, provedor)
        else:
            tmp = destino.with_suffix(".tmp.wav")
            dur = tts.sintetizar(texto, idioma, tmp)
            tmp.replace(destino)
            log.info("[%s] Final do %s gravado uma vez e guardado: %.2f s (%s)", idioma, rede, dur, provedor)
        arquivos[rede] = destino
    return arquivos


def juntar_wavs(partes: list[Path], destino: Path, pausa_s: float = 0.25) -> float:
    """Junta WAVs (mesmo formato) com uma pausa curta entre eles."""
    with wave.open(str(partes[0]), "rb") as w:
        params = w.getparams()
    quadros = []
    for i, p in enumerate(partes):
        with wave.open(str(p), "rb") as w:
            if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != \
                    (params.nchannels, params.sampwidth, params.framerate):
                raise ErroTTS(f"Formatos de áudio diferentes ao juntar {p.name}")
            if i:
                quadros.append(b"\x00" * int(params.framerate * pausa_s) * params.sampwidth * params.nchannels)
            quadros.append(w.readframes(w.getnframes()))
    with wave.open(str(destino), "wb") as w:
        w.setnchannels(params.nchannels)
        w.setsampwidth(params.sampwidth)
        w.setframerate(params.framerate)
        w.writeframes(b"".join(quadros))
    return duracao_wav(destino)


MARCA_INGLES = re.compile(r"⟦(.+?)⟧")
PASTA_INGLES = Path(__file__).resolve().parent.parent / "assets" / "ingles"
PONTUACAO = ".,;:!?…"


PAUSA_LONGA = "‖"   # marca de pausa na narração ("Errou? ‖ Volta amanhã.")
PAUSA_LONGA_S = 0.45


def sem_marcas(texto: str) -> str:
    """Narração para ler/mostrar (tira as marcas ⟦ ⟧ dos trechos em inglês e as de pausa)."""
    return re.sub(r"\s*" + PAUSA_LONGA + r"\s*", " ", MARCA_INGLES.sub(r"\1", texto)).strip()


def partes_da_narracao(texto: str) -> list[tuple[bool, str]]:
    """[(é_inglês, trecho), ...]. A pontuação logo depois de um trecho em inglês vai junto com ele,
    para a entonação sair certa ("O que é ⟦data⟧?" -> "O que é" + "data?")."""
    partes: list[tuple[bool, str]] = []
    pos = 0
    for m in MARCA_INGLES.finditer(texto):
        antes = texto[pos:m.start()]
        if antes.strip():
            partes.append((False, antes.strip()))
        en = m.group(1).strip()
        pos = m.end()
        pont = re.match(r"[" + re.escape(PONTUACAO) + r"]+", texto[pos:])
        if pont:
            en += pont.group(0)
            pos += pont.end()
        partes.append((True, en))
    resto = texto[pos:]
    if resto.strip(" " + PONTUACAO):
        partes.append((False, resto.strip()))
    return partes


def _aparar(origem: Path, destino: Path, margem_s: float = 0.03, limiar: int = 350) -> None:
    """Tira o silêncio do começo e do fim (para as emendas não ficarem com buracos)."""
    with wave.open(str(origem), "rb") as w:
        params, dados = w.getparams(), w.readframes(w.getnframes())
    import array
    amostras = array.array("h", dados)
    idx = [i for i in range(0, len(amostras), 24) if abs(amostras[i]) > limiar]
    if idx:
        m = int(TAXA * margem_s)
        ini, fim = max(0, idx[0] - m), min(len(amostras), idx[-1] + m)
        amostras = amostras[ini:fim]
    with wave.open(str(destino), "wb") as w:
        w.setparams(params)
        w.writeframes(amostras.tobytes())


def _chave_ingles(cfg: dict, provedor: str, idioma: str, texto: str) -> str:
    if provedor == "elevenlabs":
        voz = cfg["tts"].get("elevenlabs", {})
    else:
        voz = {"nome": nome_da_voz(cfg, idioma),
               "rate": cfg["tts"][idioma].get("speaking_rate", cfg["tts"].get("speaking_rate", 1.0))}
    bruto = json.dumps(["en", provedor, voz, texto], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(bruto.encode("utf-8")).hexdigest()[:16]


def _gravar_ingles(tts, provedor: str, cfg: dict, idioma: str, trecho: str, suspeitos: list | None) -> Path:
    """Grava (ou reaproveita) um trecho em inglês e confere com reconhecimento de fala que saiu em inglês.
    Se saiu em outro idioma, regrava até 2 vezes; se continuar, avisa em `suspeitos`."""
    from zaldemy.conferencia import conferir_ingles, esquecer
    guardado = PASTA_INGLES / f"{provedor}_{_chave_ingles(cfg, provedor, idioma, trecho)}.wav"
    for tentativa in range(1, 4):
        if not guardado.exists():
            tts.sintetizar(trecho, idioma, guardado.with_suffix(".tmp.wav"), ingles=True)
            guardado.with_suffix(".tmp.wav").replace(guardado)
        r = conferir_ingles(guardado, trecho)
        if r["ok"] is None:
            log.info("[%s] \"%s\": sem serviço para conferir a pronúncia", idioma, trecho)
            return guardado
        ouvido = "; ".join(f"{d['servico']}: {d['idioma'] or '?'} \"{d['texto']}\"" for d in r["detalhes"])
        if r["ok"]:
            log.info("[%s] \"%s\" conferido em inglês (%s)", idioma, trecho, ouvido)
            return guardado
        log.warning("[%s] \"%s\" NÃO saiu em inglês (%s)%s", idioma, trecho, ouvido,
                    "; regravando" if tentativa < 3 else "")
        if tentativa < 3:
            esquecer(guardado)
            guardado.unlink(missing_ok=True)
    if suspeitos is not None:
        suspeitos.append(trecho)
    return guardado


def sintetizar_narracao(tts, provedor: str, cfg: dict, idioma: str, texto: str, destino: Path,
                        suspeitos: list | None = None) -> float:
    """Grava a narração. Os trechos marcados ⟦assim⟧ são gravados à parte com o idioma travado em
    inglês (a voz em português lia "data" e "sympathetic" como português) e emendados no lugar."""
    partes: list[tuple[bool, str]] = []
    longa: list[bool] = []  # pausa longa antes deste trecho (marca ‖)
    for b, bloco in enumerate(p for p in texto.split(PAUSA_LONGA) if p.strip()):
        for j, parte in enumerate(partes_da_narracao(bloco)):
            partes.append(parte)
            longa.append(b > 0 and j == 0)
    if not any(en for en, _ in partes) and not any(longa):
        return tts.sintetizar(sem_marcas(texto), idioma, destino)
    PASTA_INGLES.mkdir(parents=True, exist_ok=True)
    temp = destino.parent / f"_{destino.stem}_partes"
    temp.mkdir(exist_ok=True)
    pedacos: list[Path] = []
    pausas: list[float] = []
    try:
        for i, (en, trecho) in enumerate(partes):
            bruto = temp / f"{i:02d}_bruto.wav"
            if en:
                bruto = _gravar_ingles(tts, provedor, cfg, idioma, trecho, suspeitos)
            else:
                tts.sintetizar(trecho, idioma, bruto)
            limpo = temp / f"{i:02d}.wav"
            _aparar(bruto, limpo)
            if pedacos:  # pausa antes deste trecho: maior se o anterior terminou com pontuação
                anterior = partes[i - 1][1]
                pausas.append(PAUSA_LONGA_S if longa[i] else 0.30 if anterior[-1:] in PONTUACAO else 0.07)
            pedacos.append(limpo)
        dur = _juntar_com_pausas(pedacos, pausas, destino)
        log.info("[%s] %s: %d trechos (%d em inglês)", idioma, destino.name, len(partes),
                 sum(1 for en, _ in partes if en))
        return dur
    finally:
        for f in temp.glob("*.wav"):
            f.unlink(missing_ok=True)
        temp.rmdir()


def _juntar_com_pausas(partes: list[Path], pausas: list[float], destino: Path) -> float:
    with wave.open(str(partes[0]), "rb") as w:
        params = w.getparams()
    quadros = []
    for i, p in enumerate(partes):
        with wave.open(str(p), "rb") as w:
            if i:
                quadros.append(b"\x00" * int(params.framerate * pausas[i - 1]) * params.sampwidth)
            quadros.append(w.readframes(w.getnframes()))
    with wave.open(str(destino), "wb") as w:
        w.setparams(params)
        w.writeframes(b"".join(quadros))
    return duracao_wav(destino)


def gerar_falas(cfg: dict, idioma: str, narracoes: list[str], pasta: Path, voz_teste: bool,
                info: dict | None = None, finais: dict[str, str] | None = None) -> list[Path]:
    """Gera fala1..3.wav. Com `finais` ({rede: texto}), grava também fala3_<rede>.wav = fala3 + final da rede
    (info["fala3"] = {rede: caminho}). O final de cada rede é gravado uma vez e reaproveitado.
    Se a voz principal falhar, refaz TUDO (falas e finais) na reserva, para não misturar vozes.
    Em info["provedor"] fica o provedor usado."""
    info = info if info is not None else {}
    finais = finais or {}
    if voz_teste:
        info["provedor"] = "teste"
        arquivos = []
        for i, texto in enumerate(narracoes, start=1):
            destino = pasta / f"fala{i}.wav"
            dur = wav_silencioso(sem_marcas(texto), destino, cfg.get("voz_teste_caracteres_por_s", 14))
            log.info("[%s] fala%d.wav: %.2f s (mudo)", idioma, i, dur)
            arquivos.append(destino)
        gravados = {}
        for rede, texto in finais.items():
            gravados[rede] = pasta / f"_final_{rede}.wav"
            wav_silencioso(texto, gravados[rede], cfg.get("voz_teste_caracteres_por_s", 14))
        _montar_fala3(arquivos, gravados, pasta, idioma, info)
        return arquivos

    provedor = cfg["tts"].get("provedor", "google")
    reserva = (cfg["tts"].get("fallback") or "").strip()
    pausa = elevenlabs_pausada() if provedor == "elevenlabs" else None
    if pausa and reserva and reserva != provedor:
        log.info("[%s] ElevenLabs pausada até %s (sem cota): usando %s direto", idioma,
                 pausa["ate"].replace("T", " "), reserva)
        provedor, reserva = reserva, ""
    try:
        tts = criar_tts(cfg, provedor)
        arquivos = _falas_com(tts, provedor, cfg, idioma, narracoes, pasta)
        gravados = _finais_com(tts, provedor, cfg, idioma, finais)
        info["provedor"] = provedor
    except ErroTTS as e:
        if isinstance(e, ErroCota):
            pausar_elevenlabs(str(e))
        if not reserva or reserva == provedor:
            raise
        # Refaz as 3 falas e os finais no provedor reserva, para o vídeo não misturar duas vozes.
        log.warning("[%s] Voz %s falhou (%s). Usando a reserva: %s", idioma, provedor, e, reserva)
        tts = criar_tts(cfg, reserva)
        arquivos = _falas_com(tts, reserva, cfg, idioma, narracoes, pasta)
        gravados = _finais_com(tts, reserva, cfg, idioma, finais)
        info["provedor"] = reserva
    _montar_fala3(arquivos, gravados, pasta, idioma, info)
    return arquivos


def _montar_fala3(arquivos: list[Path], gravados: dict[str, Path], pasta: Path, idioma: str, info: dict) -> None:
    info["fala3"] = {}
    for rede, final in gravados.items():
        destino = pasta / f"fala3_{rede}.wav"
        dur = juntar_wavs([arquivos[2], final], destino)
        info["fala3"][rede] = destino
        log.info("[%s] fala3_%s.wav: %.2f s", idioma, rede, dur)


def _falas_com(tts, provedor: str, cfg: dict, idioma: str, narracoes: list[str], pasta: Path) -> list[Path]:
    arquivos = []
    suspeitos: list[str] = []
    for i, texto in enumerate(narracoes, start=1):
        destino = pasta / f"fala{i}.wav"
        dur = sintetizar_narracao(tts, provedor, cfg, idioma, texto, destino, suspeitos)
        log.info("[%s] fala%d.wav: %.2f s (%s)", idioma, i, dur, provedor)
        arquivos.append(destino)
    aviso = pasta / "pronuncia_suspeita.json"
    if suspeitos:
        aviso.write_text(json.dumps(suspeitos, ensure_ascii=False), encoding="utf-8")
        log.warning("[%s] Confira a pronúncia de: %s", idioma, ", ".join(suspeitos))
    else:
        aviso.unlink(missing_ok=True)
    return arquivos
