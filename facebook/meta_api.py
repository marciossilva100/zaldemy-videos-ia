"""Reels do Zaldemy pela Graph API oficial da Meta (Facebook + Instagram), com capa personalizada.

Baseado em META_API_ZALDEMY.md (08/12/2026). O token da Página fica no .env (META_PAGE_TOKEN) e
NUNCA vai para o log. Antes de qualquer envio, confere que o token é da Página Zaldemy e que o
Instagram ligado é o @zaldemy; qualquer outro ID -> para sem publicar.

Teste sem publicar: Facebook vira rascunho (DRAFT) e é apagado; Instagram cria o contêiner e não publica.
"""
from __future__ import annotations

import io
import logging
import os
import time
from pathlib import Path

import requests

try:  # certificados do Windows (a lista do requests não reconhece a cadeia desta rede)
    import truststore
    truststore.inject_into_ssl()
except Exception:
    pass

RAIZ = Path(__file__).resolve().parent.parent
log = logging.getLogger("tiktok")

PAGE_ID_ESPERADO = "1412949108571049"
IG_ID_ESPERADO = "17841409949374288"
IG_USUARIO_ESPERADO = "zaldemy"


class ErroMeta(Exception):
    def __init__(self, msg: str, codigo: int | None = None):
        super().__init__(msg)
        self.codigo = codigo


class TokenInvalido(ErroMeta):
    """Token ausente, inválido ou de outra Página: nada foi enviado."""


def _env() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(RAIZ / ".env", override=False)
    except Exception:
        pass


def configurado() -> bool:
    _env()
    return bool(os.environ.get("META_PAGE_TOKEN", "").strip())


class Meta:
    def __init__(self):
        _env()
        self.token = os.environ.get("META_PAGE_TOKEN", "").strip()
        self.versao = os.environ.get("META_GRAPH_VERSION", "v27.0").strip()
        self.page_id = os.environ.get("META_PAGE_ID", PAGE_ID_ESPERADO).strip()
        self.ig_id = os.environ.get("META_IG_USER_ID", IG_ID_ESPERADO).strip()
        if not self.token:
            raise TokenInvalido("META_PAGE_TOKEN não está no .env")
        if self.page_id != PAGE_ID_ESPERADO or self.ig_id != IG_ID_ESPERADO:
            raise TokenInvalido("Os IDs da Página/Instagram no .env não são os do Zaldemy. Parei.")
        self.s = requests.Session()
        self.antes_de_publicar = None  # chamado logo antes do passo que publica de verdade

    @property
    def graph(self) -> str:
        return f"https://graph.facebook.com/{self.versao}"

    def _limpo(self, texto: str) -> str:
        return texto.replace(self.token, "<TOKEN>") if self.token else texto

    def chamar(self, metodo: str, url: str, timeout: float = 60, **kw) -> dict:
        """Chamada à Graph API. Erros saem sem o token."""
        if url.startswith("/"):
            url = self.graph + url
        if "rupload.facebook.com" not in url:
            if "files" in kw or "data" in kw:
                kw.setdefault("data", {})["access_token"] = self.token
            else:
                kw.setdefault("params", {})["access_token"] = self.token
        for tentativa in range(4):
            try:
                r = self.s.request(metodo, url, timeout=timeout, **kw)
            except requests.RequestException as e:
                if tentativa == 3:
                    raise ErroMeta(f"Falha de conexão com a Meta ({type(e).__name__})") from None
                time.sleep(5 * (tentativa + 1))
                continue
            try:
                d = r.json()
            except ValueError:
                d = {"texto": r.text[:300]}
            erro = d.get("error") if isinstance(d, dict) else None
            if r.status_code < 400 and not erro:
                return d
            codigo = (erro or {}).get("code")
            msg = self._limpo(f"{r.status_code} {(erro or {}).get('message') or d}")
            if codigo == 190:
                raise TokenInvalido(f"Token da Meta inválido ou expirado: {msg}", codigo)
            if codigo in (4, 17, 32, 613, 80001) and tentativa < 3:
                log.warning("Meta: limite de chamadas (%s); esperando", codigo)
                time.sleep(30 * (tentativa + 1))
                continue
            raise ErroMeta(f"Meta respondeu {msg}", codigo)
        raise ErroMeta("Meta: tentativas esgotadas")

    # ------------------------------------------------------------ conferência
    def reel_na_pagina(self, trecho: str, desde: float) -> bool:
        """Só leitura: há um Reel na Página Zaldemy, criado depois de `desde` (unix), com esse trecho no texto?"""
        alvo = " ".join(trecho.lower().split())
        d = self.chamar("GET", f"/{PAGE_ID_ESPERADO}/video_reels",
                        params={"fields": "id,description,created_time", "limit": 10})
        for item in d.get("data", []):
            criado = time.mktime(time.strptime(item.get("created_time", "1970-01-01T00:00:00+0000")[:19],
                                               "%Y-%m-%dT%H:%M:%S")) - time.timezone
            texto = " ".join((item.get("description") or "").lower().split())
            if criado >= desde - 120 and alvo and alvo in texto:
                log.info("Meta: Reel %s encontrado na Página (criado %s)", item.get("id"), item.get("created_time"))
                return True
        return False

    def verificar(self) -> None:
        eu = self.chamar("GET", "/me", params={"fields": "id,name"})
        if eu.get("id") != PAGE_ID_ESPERADO:
            raise TokenInvalido(f"O token é de \"{eu.get('name')}\" ({eu.get('id')}), não da Página Zaldemy. Parei.")
        pag = self.chamar("GET", f"/{PAGE_ID_ESPERADO}",
                          params={"fields": "name,instagram_business_account{id,username}"})
        ig = pag.get("instagram_business_account") or {}
        if ig.get("id") != IG_ID_ESPERADO or ig.get("username") != IG_USUARIO_ESPERADO:
            raise TokenInvalido(f"O Instagram ligado à Página é {ig.get('username')} ({ig.get('id')}), "
                                "não o @zaldemy. Parei.")
        log.info("Meta: token da Página %s (%s) + Instagram @%s conferidos", pag.get("name"), eu.get("id"),
                 ig.get("username"))
        try:
            dbg = self.chamar("GET", "/debug_token", params={"input_token": self.token}).get("data", {})
            expira = dbg.get("expires_at")
            acesso = dbg.get("data_access_expires_at")
            log.info("Meta: token tipo %s, expira %s, acesso aos dados até %s", dbg.get("type"),
                     "nunca" if expira == 0 else time.strftime("%d/%m/%Y", time.localtime(expira or 0)),
                     time.strftime("%d/%m/%Y", time.localtime(acesso)) if acesso else "?")
            if expira and expira - time.time() < 10 * 86400:
                log.warning("Meta: o token vence em menos de 10 dias (%s). Gere um token novo.",
                            time.strftime("%d/%m/%Y", time.localtime(expira)))
            if acesso and acesso - time.time() < 10 * 86400:
                log.warning("Meta: o acesso aos dados do token vence em menos de 10 dias. Gere um token novo.")
        except ErroMeta as e:
            log.info("Meta: debug_token não disponível (%s)", e)

    # ------------------------------------------------------------ capa
    @staticmethod
    def jpeg(png: Path) -> bytes:
        from PIL import Image
        with Image.open(png) as im:
            buf = io.BytesIO()
            im.convert("RGB").save(buf, "JPEG", quality=92, optimize=True)
        dados = buf.getvalue()
        if len(dados) > 8 * 1024 * 1024:
            raise ErroMeta("Capa JPEG passou de 8 MB")
        return dados

    def _enviar_binario(self, url: str, video: Path) -> None:
        tamanho = video.stat().st_size
        with open(video, "rb") as f:
            r = self.s.post(url, data=f, timeout=600, headers={
                "Authorization": f"OAuth {self.token}", "offset": "0", "file_size": str(tamanho)})
        try:
            d = r.json()
        except ValueError:
            d = {"texto": r.text[:300]}
        if r.status_code >= 400 or not d.get("success"):
            raise ErroMeta(self._limpo(f"Upload do vídeo falhou: {r.status_code} {d}"))

    def _com_rotulo_ia(self, metodo: str, caminho: str, data: dict, rede: str) -> dict:
        """Chama com is_ai_generated=true (rótulo de IA, documentado para video_reels e /media).
        Se a Meta recusar justamente esse parâmetro, registra no log e repete sem ele."""
        try:
            r = self.chamar(metodo, caminho, data={**data, "is_ai_generated": "true"})
            log.info("%s API: rótulo de IA pedido (is_ai_generated)", rede)
            return r
        except ErroMeta as e:
            if "is_ai_generated" not in str(e):
                raise
            log.warning("%s API: a Meta recusou o rótulo de IA (%s); seguindo sem ele", rede, e)
            return self.chamar(metodo, caminho, data=data)

    # ------------------------------------------------------------ Facebook
    def facebook(self, video: Path, texto: str, capa_png: Path, teste: bool) -> dict:
        ini = self.chamar("POST", f"/{PAGE_ID_ESPERADO}/video_reels", json={"upload_phase": "start"})
        vid = ini["video_id"]
        log.info("Facebook API: sessão de upload %s", vid)
        try:
            self._enviar_binario(f"https://rupload.facebook.com/video-upload/{self.versao}/{vid}", video)
            log.info("Facebook API: vídeo enviado (%d MB)", video.stat().st_size // 1_000_000)
            capa = self.jpeg(capa_png)
            capa_ok = self._capa_fb(vid, capa, tentar_depois=False)
            if not teste and self.antes_de_publicar:
                self.antes_de_publicar()
            self._com_rotulo_ia("POST", f"/{PAGE_ID_ESPERADO}/video_reels", {
                "video_id": vid, "upload_phase": "finish",
                "video_state": "DRAFT" if teste else "PUBLISHED",
                "description": texto}, "Facebook")
            log.info("Facebook API: %s", "rascunho criado (teste)" if teste else "publicação pedida")
            status = self._esperar_fb(vid, teste)
            if not capa_ok:
                capa_ok = self._capa_fb(vid, capa, tentar_depois=True)
            if not capa_ok:
                raise ErroMeta("A capa (banner 1) não foi aceita no Facebook.")
            link = self.chamar("GET", f"/{vid}", params={"fields": "permalink_url"}).get("permalink_url", "")
            if link.startswith("/"):
                link = "https://www.facebook.com" + link
            return {"video_id": vid, "link": link, "status": status}
        finally:
            if teste:
                try:
                    self.chamar("DELETE", f"/{vid}")
                    log.info("Facebook API: rascunho de teste apagado")
                except ErroMeta as e:
                    log.warning("Facebook API: não consegui apagar o rascunho de teste (%s). "
                                "Apague pelo Business Suite.", e)

    def _capa_fb(self, vid: str, capa: bytes, tentar_depois: bool) -> bool:
        try:
            self.chamar("POST", f"/{vid}/thumbnails", data={"is_preferred": "true"},
                        files={"source": ("capa.jpg", capa, "image/jpeg")})
            lista = self.chamar("GET", f"/{vid}/thumbnails").get("data", [])
            ok = any(t.get("is_preferred") for t in lista)
            log.info("Facebook API: capa %s", "aplicada (banner 1)" if ok else "enviada, mas não ficou preferida")
            return ok
        except ErroMeta as e:
            log.info("Facebook API: capa %s não aceita (%s)%s", "depois do finish" if tentar_depois else "antes do finish",
                     e, "" if tentar_depois else "; tento de novo depois")
            return False

    def _esperar_fb(self, vid: str, teste: bool, limite_s: int = 600) -> dict:
        fim = time.time() + limite_s
        ultimo = None
        while True:
            st = self.chamar("GET", f"/{vid}", params={"fields": "status"}).get("status", {})
            resumo = (st.get("video_status"), (st.get("processing_phase") or {}).get("status"),
                      (st.get("publishing_phase") or {}).get("status"))
            if resumo != ultimo:
                log.info("Facebook API: status vídeo=%s processamento=%s publicação=%s", *resumo)
                ultimo = resumo
            erro = (st.get("processing_phase") or {}).get("error") or (st.get("uploading_phase") or {}).get("error")
            if erro or st.get("video_status") == "error":
                raise ErroMeta(f"Facebook: erro no processamento: {erro or st}")
            if teste and resumo[1] == "complete":
                return st
            if not teste and resumo[2] == "complete":
                return st
            if time.time() > fim:
                raise ErroMeta(f"Facebook: não terminou em {limite_s} s (status {resumo})")
            time.sleep(15)

    # ------------------------------------------------------------ Instagram
    def _capa_publica(self, capa: bytes) -> tuple[str, str]:
        """Sobe a capa como foto NÃO publicada da Página (não aparece em lugar nenhum) e devolve
        (url pública da imagem, id da foto) para usar em cover_url. A foto é apagada no fim."""
        foto = self.chamar("POST", f"/{PAGE_ID_ESPERADO}/photos", data={"published": "false", "temporary": "true"},
                           files={"source": ("capa.jpg", capa, "image/jpeg")})
        fid = foto["id"]
        imgs = self.chamar("GET", f"/{fid}", params={"fields": "images"}).get("images", [])
        if not imgs:
            raise ErroMeta("Não consegui o endereço da capa temporária")
        maior = max(imgs, key=lambda i: i.get("width", 0) * i.get("height", 0))
        return maior["source"], fid

    def instagram(self, video: Path, texto: str, capa_png: Path, teste: bool) -> dict:
        capa = self.jpeg(capa_png)
        foto_id = None
        try:
            try:
                cover_url, foto_id = self._capa_publica(capa)
                extra = {"cover_url": cover_url}
                log.info("Instagram API: capa (banner 1) disponível para a Meta")
            except ErroMeta as e:
                # plano B: quadro do vídeo no meio do banner 1
                log.warning("Instagram API: capa por imagem indisponível (%s); usando o quadro de 1 s", e)
                extra = {"thumb_offset": "1000"}
            tentativas = 3
            for tentativa in range(1, tentativas + 1):
                # cada tentativa usa um contêiner novo (um upload que falhou não pode ser reaproveitado)
                cont = self._com_rotulo_ia("POST", f"/{IG_ID_ESPERADO}/media", {
                    "media_type": "REELS", "upload_type": "resumable", "caption": texto,
                    "share_to_feed": "true", **extra}, "Instagram")
                cid = cont["id"]
                log.info("Instagram API: contêiner %s criado (tentativa %d de %d)", cid, tentativa, tentativas)
                try:
                    self._enviar_binario(
                        cont.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{self.versao}/{cid}", video)
                    break
                except ErroMeta as e:
                    try:
                        st = self.chamar("GET", f"/{cid}", params={"fields": "status_code,status"})
                        log.warning("Instagram API: envio falhou (%s); contêiner: %s / %s",
                                    e, st.get("status_code"), st.get("status"))
                    except ErroMeta:
                        log.warning("Instagram API: envio falhou (%s)", e)
                    if tentativa == tentativas:
                        raise
                    time.sleep(20)
            log.info("Instagram API: vídeo enviado")
            fim = time.time() + 600
            while True:
                st = self.chamar("GET", f"/{cid}", params={"fields": "status_code,status"})
                codigo = st.get("status_code")
                log.info("Instagram API: contêiner %s", codigo)
                if codigo == "FINISHED":
                    break
                if codigo in ("ERROR", "EXPIRED"):
                    raise ErroMeta(f"Instagram: contêiner {codigo}: {st.get('status')}")
                if time.time() > fim:
                    raise ErroMeta("Instagram: o vídeo não terminou de processar em 10 min")
                time.sleep(30)
            if teste:
                log.info("Instagram API: teste — contêiner pronto, NÃO publicado (expira sozinho em 24 h)")
                return {"container_id": cid, "capa": "imagem" if "cover_url" in extra else "quadro"}
            if self.antes_de_publicar:
                self.antes_de_publicar()
            pub = self.chamar("POST", f"/{IG_ID_ESPERADO}/media_publish", data={"creation_id": cid})
            mid = pub["id"]
            info = self.chamar("GET", f"/{mid}", params={"fields": "permalink,media_product_type"})
            log.info("Instagram API: publicado (%s) %s", info.get("media_product_type"), info.get("permalink", ""))
            return {"media_id": mid, "link": info.get("permalink", ""), "tipo": info.get("media_product_type")}
        finally:
            if foto_id:
                try:
                    self.chamar("DELETE", f"/{foto_id}")
                    log.info("Instagram API: capa temporária apagada")
                except ErroMeta as e:
                    log.warning("Instagram API: não consegui apagar a capa temporária (%s)", e)
