"""Publica o vídeo do dia como YouTube Short no canal do Zaldemy, pela YouTube Data API v3.

Sequência (ver youtube-shorts-zaldemy.md): confere o canal → envia PRIVADO → espera o processamento →
põe a capa (banner 1) → só então torna PÚBLICO → confere e guarda o link.
Usa o vídeo e a descrição do TikTok (o final "Procure Zaldemy no Google Play" serve para o YouTube).

Uso:
  python youtube/youtube_shorts.py --autorizar        (uma vez: abre o navegador para autorizar o canal)
  python youtube/youtube_shorts.py --dry-run          (faz tudo como privado, sem publicar, e apaga o teste)
  python youtube/youtube_shorts.py [--data AAAA-MM-DD] (publica o vídeo do dia)
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
import tomllib
from datetime import date, datetime
from pathlib import Path

PASTA = Path(__file__).resolve().parent
RAIZ = PASTA.parent
sys.path.insert(0, str(RAIZ / "tiktok"))
sys.path.insert(0, str(RAIZ / "facebook"))
import humano  # noqa: E402


def _conta_youtube() -> str:
    import os
    try:
        from dotenv import load_dotenv
        load_dotenv(RAIZ / ".env", override=False)
    except Exception:  # noqa: BLE001
        pass
    return os.environ.get("YOUTUBE_EMAIL", "").strip()
from tiktok_poster import ENTRADA_INVALIDA, ERRO, OK, PRECISA_DE_VOCE, idioma_publicacao, sha256  # noqa: E402

log = logging.getLogger("tiktok")  # mesmo registro dos outros robôs
REGISTRO = PASTA / "posted.json"
ESCOPOS = ["https://www.googleapis.com/auth/youtube.upload",
           "https://www.googleapis.com/auth/youtube.force-ssl"]


class ErroYouTube(Exception):
    def __init__(self, msg: str, codigo: int = ERRO):
        super().__init__(msg)
        self.codigo = codigo


def carregar_cfg() -> dict:
    with open(PASTA / "config.toml", "rb") as f:
        return tomllib.load(f)


def ativo() -> bool:
    try:
        return bool(carregar_cfg().get("ativo"))
    except OSError:
        return False


def _caminho(cfg: dict, chave: str) -> Path:
    p = Path(cfg[chave])
    return p if p.is_absolute() else RAIZ / p


# ---------------------------------------------------------------- registro (não publicar 2 vezes)
def ler_registro() -> dict:
    try:
        return json.loads(REGISTRO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def gravar_registro(hash_video: str, dados: dict) -> None:
    reg = ler_registro()
    reg[hash_video] = {**reg.get(hash_video, {}), **dados}
    tmp = REGISTRO.with_suffix(".tmp")
    tmp.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(REGISTRO)


def ja_publicado(hash_video: str) -> dict | None:
    item = ler_registro().get(hash_video)
    return item if item and item.get("publico") else None


# ---------------------------------------------------------------- acesso
def _ssl() -> None:
    import truststore
    truststore.inject_into_ssl()


def credenciais(cfg: dict, interativo: bool = False, abrir_navegador: bool = True):
    """Credenciais do canal. Com interativo=True abre o navegador para autorizar (só na 1ª vez)."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    token = _caminho(cfg, "token")
    creds = Credentials.from_authorized_user_file(str(token), ESCOPOS) if token.exists() else None
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError as e:
            log.error("YouTube: a autorização venceu ou foi revogada (%s)", type(e).__name__)
            creds = None
    if not creds or not creds.valid:
        if not interativo:
            raise ErroYouTube("YouTube não autorizado: rode \"python youtube/youtube_shorts.py --autorizar\" "
                              "(ou o botão do painel) e escolha a conta do canal Zaldemy.", PRECISA_DE_VOCE)
        from google_auth_oauthlib.flow import InstalledAppFlow
        segredo = _caminho(cfg, "client_secret")
        if not segredo.exists():
            raise ErroYouTube(f"Falta o arquivo do cliente OAuth: {segredo}", PRECISA_DE_VOCE)
        flow = InstalledAppFlow.from_client_secrets_file(str(segredo), ESCOPOS)
        conta = _conta_youtube()  # e-mail da conta do canal, no .env (YOUTUBE_EMAIL); fica fora do Git
        extra = {"login_hint": conta} if conta else {}
        creds = flow.run_local_server(port=0, access_type="offline", prompt="consent", open_browser=abrir_navegador,
                                      authorization_prompt_message="Abra este link na janela logada na conta do "
                                      f"canal{' (' + conta + ')' if conta else ''}:\n{{url}}\n", **extra)
    token.parent.mkdir(parents=True, exist_ok=True)
    token.write_text(creds.to_json(), encoding="utf-8")
    return creds


def servico(cfg: dict, interativo: bool = False, abrir_navegador: bool = True):
    from googleapiclient.discovery import build
    return build("youtube", "v3", credentials=credenciais(cfg, interativo, abrir_navegador), cache_discovery=False)


def conferir_canal(yt, cfg: dict) -> str:
    r = yt.channels().list(part="id,snippet", mine=True).execute()
    itens = r.get("items", [])
    if not itens:
        raise ErroYouTube("A conta autorizada não tem canal no YouTube.", PRECISA_DE_VOCE)
    cid, nome = itens[0]["id"], itens[0]["snippet"].get("title", "")
    if cid != cfg["canal_id"]:
        raise ErroYouTube(f"Canal autorizado é \"{nome}\" ({cid}), não o do Zaldemy ({cfg['canal_id']}). "
                          "Parei sem enviar nada.", PRECISA_DE_VOCE)
    log.info("YouTube: canal conferido: %s (%s)", nome, cid)
    return nome


# ---------------------------------------------------------------- textos
def secao(arquivo: Path, nome: str) -> str:
    texto = arquivo.read_text(encoding="utf-8")
    m = re.search(rf"^=== {nome} ===\s*\n(.*?)(?=^=== |\Z)", texto, re.S | re.M)
    return m.group(1).strip() if m else ""


def montar_textos(pasta: Path) -> tuple[str, str, list[str], str]:
    """(título, descrição, tags, idioma) a partir do conteudo.json e da descrição do TikTok."""
    c = json.loads((pasta / "conteudo.json").read_text(encoding="utf-8"))
    idioma = pasta.name
    base = re.sub(r"\s+", " ", c.get("titulo", "").replace("**", "")).strip()
    if base:
        titulo = base + " 🇺🇸"
    else:  # vídeo antigo (quiz)
        sufixo = " Trampa del inglés 🇺🇸" if idioma == "es" else " Pegadinha do inglês 🇺🇸"
        titulo = c.get("pergunta", "").strip() + sufixo
    titulo = re.sub(r"[<>]", "", titulo)[:100]
    descricao = re.sub(r"[<>]", "", secao(pasta / "descricoes.txt", "TIKTOK"))[:5000]
    tags, total = [], 0
    for t in re.findall(r"#(\w+)", descricao) + ["zaldemy"]:
        t = t.strip()
        if t and t.lower() not in (x.lower() for x in tags) and total + len(t) + 1 <= 450:
            tags.append(t)
            total += len(t) + 1
    return titulo, descricao, tags, idioma


# ---------------------------------------------------------------- envio
def _status(cfg: dict, privacidade: str) -> dict:
    return {"privacyStatus": privacidade, "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": bool(cfg.get("conteudo_sintetico", True)), "embeddable": True}


def enviar(yt, cfg: dict, video: Path, titulo: str, descricao: str, tags: list[str], idioma: str) -> str:
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    lingua = "es-419" if idioma == "es" else "pt-BR"
    corpo = {"snippet": {"title": titulo, "description": descricao, "tags": tags,
                         "categoryId": str(cfg.get("categoria", "27")),
                         "defaultLanguage": lingua, "defaultAudioLanguage": lingua},
             "status": _status(cfg, "private"),
             "paidProductPlacementDetails": {"hasPaidProductPlacement": False}}
    partes = "snippet,status,paidProductPlacementDetails"
    for tentativa_partes in range(2):
        media = MediaFileUpload(str(video), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
        req = yt.videos().insert(part=partes, body=corpo, media_body=media)
        try:
            resp, espera, falhas = None, 2, 0
            while resp is None:
                try:
                    _, resp = req.next_chunk()
                except HttpError as e:
                    if e.resp.status in (500, 502, 503, 504) and falhas < 5:
                        falhas += 1
                        log.warning("YouTube: erro %s no envio; retomando em %d s", e.resp.status, espera)
                        time.sleep(espera)
                        espera *= 2
                        continue
                    raise
            return resp["id"]
        except HttpError as e:
            if tentativa_partes == 0 and "paidProductPlacementDetails" in str(e.content):
                log.warning("YouTube: o envio não aceitou paidProductPlacementDetails; mando sem essa parte")
                corpo.pop("paidProductPlacementDetails")
                partes = "snippet,status"
                continue
            raise
    raise ErroYouTube("Não consegui enviar o vídeo.")


def esperar_processamento(yt, cfg: dict, vid: str) -> None:
    fim = time.time() + cfg.get("processamento_max_s", 900)
    while True:
        r = yt.videos().list(part="status,processingDetails", id=vid).execute()
        itens = r.get("items", [])
        if itens:
            st = itens[0].get("status", {})
            proc = itens[0].get("processingDetails", {}).get("processingStatus", "")
            log.info("YouTube: processamento=%s envio=%s", proc or "?", st.get("uploadStatus"))
            if st.get("uploadStatus") in ("failed", "rejected") or proc == "failed":
                raise ErroYouTube(f"O YouTube recusou o vídeo: {st.get('failureReason') or st.get('rejectionReason')}")
            if proc == "succeeded" or st.get("uploadStatus") == "processed":
                return
        if time.time() > fim:
            raise ErroYouTube("O vídeo não terminou de processar a tempo; ficou privado no canal.")
        time.sleep(cfg.get("intervalo_verificacao_s", 20))


def por_capa(yt, vid: str, capa: Path) -> None:
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    try:
        r = yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(capa), mimetype="image/png")).execute()
    except HttpError as e:
        if e.resp.status == 403:
            raise ErroYouTube("O YouTube recusou a capa (403). Provavelmente falta verificar o canal por telefone "
                              "em youtube.com/verify. O vídeo ficou PRIVADO.")
        raise ErroYouTube(f"A capa não foi aceita ({e.resp.status}). O vídeo ficou PRIVADO.")
    item = (r.get("items") or [{}])[0]
    log.info("YouTube: capa (banner 1) aplicada%s", " (formato Shorts)" if "shortsAspectRatio" in json.dumps(item) else "")


def publicar(video: Path, dry_run: bool = False, palavras: list[str] | None = None) -> int:
    """Publica o Short do dia. Devolve OK, ERRO, PRECISA_DE_VOCE ou ENTRADA_INVALIDA."""
    cfg = carregar_cfg()
    pasta = video.parent
    pasta_log = RAIZ / "logs" / "youtube" / f"{datetime.now():%Y-%m-%d_%H%M%S}"
    pasta_log.mkdir(parents=True, exist_ok=True)
    arquivo_log = logging.FileHandler(pasta_log / "robo.log", encoding="utf-8")
    arquivo_log.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S"))
    log.addHandler(arquivo_log)
    vid = None
    try:
        log.info("=== YouTube Shorts: %s · modo %s ===", video, "TESTE (privado e apagado)" if dry_run else "PÚBLICO")
        capa = pasta / "banner1.png"
        if not video.exists() or not (pasta / "descricoes.txt").exists() or not (pasta / "conteudo.json").exists():
            log.error("Faltou o vídeo, a descrição ou o conteudo.json em %s", pasta)
            return ENTRADA_INVALIDA
        if cfg.get("exigir_capa", True) and not capa.exists():
            log.error("Faltou a capa (banner1.png)")
            return ENTRADA_INVALIDA
        titulo, descricao, tags, idioma = montar_textos(pasta)
        if not humano.legenda_ok(titulo + "\n" + descricao, "youtube"):
            return ENTRADA_INVALIDA
        h = sha256(video)
        anterior = ler_registro().get(h)
        if anterior and anterior.get("publico") and not dry_run:
            log.info("Este vídeo já foi publicado no YouTube em %s: %s", anterior.get("quando"), anterior.get("link"))
            return OK
        _ssl()
        yt = servico(cfg)
        conferir_canal(yt, cfg)
        if anterior and anterior.get("video_id") and not dry_run:
            vid = anterior["video_id"]  # envio anterior ficou privado (ex.: capa recusada): retoma
            log.info("YouTube: retomando o envio anterior %s (estava privado)", vid)
        else:
            log.info("YouTube: título: %s", titulo)
            vid = enviar(yt, cfg, video, titulo, descricao, tags, idioma)
            log.info("YouTube: vídeo enviado como privado: %s", vid)
            if not dry_run:
                gravar_registro(h, {"video_id": vid, "quando": datetime.now().isoformat(timespec="seconds"),
                                    "video": str(video), "palavras": palavras or [], "publico": False})
        esperar_processamento(yt, cfg, vid)
        if cfg.get("exigir_capa", True):
            por_capa(yt, vid, capa)
        if dry_run:
            log.info("Modo teste: NÃO tornei público. Apagando o vídeo de teste.")
            yt.videos().delete(id=vid).execute()
            vid = None
            log.info("=== Teste do YouTube concluído: tudo pronto para publicar ===")
            return OK
        yt.videos().update(part="status", body={"id": vid, "status": _status(cfg, "public")}).execute()
        r = yt.videos().list(part="status", id=vid).execute()
        priv = (r.get("items") or [{}])[0].get("status", {}).get("privacyStatus")
        if priv != "public":
            raise ErroYouTube(f"Pedi para tornar público, mas o vídeo está \"{priv}\". Confira as configurações do canal.")
        link = f"https://youtube.com/shorts/{vid}"
        gravar_registro(h, {"publico": True, "link": link, "publicado": datetime.now().isoformat(timespec="seconds")})
        log.info("=== Short publicado: %s ===", link)
        return OK
    except ErroYouTube as e:
        log.error("YouTube: %s", e)
        return e.codigo
    except Exception as e:  # noqa: BLE001 (erros da API do Google)
        log.exception("YouTube: erro inesperado: %s", e)
        return ERRO
    finally:
        if dry_run and vid:  # teste interrompido: não deixa vídeo de teste no canal
            try:
                yt.videos().delete(id=vid).execute()
                log.info("Vídeo de teste %s apagado", vid)
            except Exception:  # noqa: BLE001
                log.warning("Não consegui apagar o vídeo de teste %s: apague no YouTube Studio", vid)
        log.info("Log em %s", pasta_log)
        log.removeHandler(arquivo_log)
        arquivo_log.close()


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    a = argparse.ArgumentParser(description="Publica o vídeo do dia como YouTube Short.")
    a.add_argument("--autorizar", action="store_true", help="Abre o navegador para autorizar o canal (1ª vez).")
    a.add_argument("--so-link", action="store_true", help="Com --autorizar: só mostra o link (para abrir em outra janela).")
    a.add_argument("--data", help="Data do vídeo (AAAA-MM-DD). Padrão: hoje.")
    a.add_argument("--dry-run", action="store_true", help="Envia como privado, põe a capa e APAGA (não publica).")
    a.add_argument("--pasta", help="Pasta com video.mp4, banner1.png, descricoes.txt e conteudo.json.")
    args = a.parse_args(argv)
    cfg = carregar_cfg()
    if args.autorizar:
        _ssl()
        yt = servico(cfg, interativo=True, abrir_navegador=not args.so_link)
        try:
            nome = conferir_canal(yt, cfg)
        except ErroYouTube as e:
            _caminho(cfg, "token").unlink(missing_ok=True)  # autorizou o canal errado: não guarda
            log.error("%s", e)
            return e.codigo
        log.info("Autorizado: %s. O robô já pode publicar no YouTube.", nome)
        return OK
    pasta = Path(args.pasta) if args.pasta else RAIZ / "output" / (args.data or date.today().isoformat()) / idioma_publicacao()
    return publicar(pasta / "video.mp4", args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
