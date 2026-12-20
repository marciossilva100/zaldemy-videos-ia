"""Robô que publica o vídeo do dia como REEL na Página Zaldemy (Facebook) e no Instagram @zaldemy,
pelo criador de Reels do Meta Business Suite (Playwright + Chrome do robô, já logado).

Baseado na inspeção de 08/12/2026 (prompt_robo_facebook.md). Regra de ouro: qualquer sinal de Página
ou Instagram diferente do Zaldemy -> para SEM publicar. O robô nunca troca de Página.

Uso:
  python facebook/facebook_reels.py [--data AAAA-MM-DD] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import subprocess
import sys
import time
import tomllib
import unicodedata
from datetime import date, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import Error as ErroPlaywright
from playwright.sync_api import Locator, Page, sync_playwright
from playwright.sync_api import TimeoutError as TempoEsgotado

PASTA = Path(__file__).resolve().parent
RAIZ = PASTA.parent
sys.path.insert(0, str(RAIZ / "tiktok"))
sys.path.insert(0, str(PASTA))
import humano  # noqa: E402
from tiktok_poster import idioma_publicacao  # noqa: E402
from tiktok_poster import (ENTRADA_INVALIDA, ERRO, OK, PRECISA_DE_VOCE, ErroRobo,  # noqa: E402
                           PrecisaDeVoce, configurar_log, normalizar, sha256)

REGISTRO = PASTA / "posted.json"
URL_CRIADOR = "https://business.facebook.com/latest/reels_composer?asset_id={page}&business_id={biz}"
URL_PUBLICADOS = "https://business.facebook.com/latest/posts/published_posts/?business_id={biz}&asset_id={page}"
LIMITE_IG_CARACTERES = 2200
LIMITE_IG_HASHTAGS = 5
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
         "outubro", "novembro", "dezembro"]

log = logging.getLogger("tiktok")  # mesmo logger do robô do TikTok (vai para o mesmo registro)

COLAR_JS = """(el, text) => {
  el.focus();
  const dt = new DataTransfer();
  dt.setData('text/plain', text);
  el.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true}));
}"""
LER_JS = """(el) => [...el.querySelectorAll('[data-block]')].map(b => b.innerText.replace(/\\n$/, '')).join('\\n')"""
SURFACES_JS = """() => [...new Set([...document.querySelectorAll('[data-surface*="business_scope:"]')]
  .map(e => e.getAttribute('data-surface')))]"""


# ---------------------------------------------------------------- registro e entradas
def carregar_cfg() -> dict:
    return tomllib.loads((PASTA / "config.toml").read_text(encoding="utf-8"))


def ativo() -> bool:
    try:
        return bool(carregar_cfg().get("ativo", False))
    except (OSError, tomllib.TOMLDecodeError):
        return False


def ler_registro() -> dict:
    if REGISTRO.exists():
        return json.loads(REGISTRO.read_text(encoding="utf-8"))
    return {}


def gravar_registro(hash_video: str, dados: dict) -> None:
    reg = ler_registro()
    reg[hash_video] = {**reg.get(hash_video, {}), **dados}
    tmp = REGISTRO.with_suffix(".tmp")
    tmp.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(REGISTRO)


def ja_publicado(hash_video: str) -> dict | None:
    """Já cliquei em Compartilhar com este vídeo? (Mesmo sem confirmação: nunca publica 2 vezes.)"""
    item = ler_registro().get(hash_video)
    return item if item and item.get("clicado") else None


def secao(arquivo: Path, nome: str) -> str:
    texto = arquivo.read_text(encoding="utf-8")
    m = re.search(rf"^=== {nome} ===\s*\n(.*?)(?=^=== |\Z)", texto, re.S | re.M)
    return m.group(1).strip() if m else ""


def textos_meta(pasta: Path) -> tuple[str, str]:
    """(descrição do Facebook, legenda do Instagram) do descricoes.txt do dia."""
    arq = pasta / "descricoes.txt"
    if not arq.exists():
        return "", ""
    return secao(arq, "FACEBOOK"), secao(arq, "INSTAGRAM")


def duracao_video(video: Path) -> float | None:
    try:
        import imageio_ffmpeg
        r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(video)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", r.stderr)
        if m:
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    except Exception as e:  # noqa: BLE001
        log.warning("Não consegui ler a duração do vídeo: %s", e)
    return None


def linhas(texto: str) -> list[str]:
    t = unicodedata.normalize("NFC", texto).replace("​", "").replace("﻿", "").replace("\r\n", "\n")
    return [l.rstrip() for l in t.strip().split("\n")]


# ---------------------------------------------------------------- robô
class RoboReels:
    def __init__(self, cfg: dict, page: Page, pasta_log: Path, dry_run: bool, rede: str):
        self.cfg = cfg
        self.rede = rede  # "facebook" ou "instagram": cada rede tem o seu vídeo, enviado separado
        self.page = page
        self.pasta_log = pasta_log
        self.dry_run = dry_run
        self.n_captura = 0
        self.limpando = False
        page.on("dialog", self._dialogo_nativo)

    # -------------------------------------------- utilidades
    def _dialogo_nativo(self, d) -> None:
        log.info("Diálogo do navegador (%s): %s", d.type, d.message)
        d.accept() if self.limpando else d.dismiss()

    def captura(self, nome: str) -> None:
        self.n_captura += 1
        try:
            self.page.screenshot(path=str(self.pasta_log / f"fb_{self.n_captura:02d}_{nome}.png"))
        except ErroPlaywright as e:
            log.warning("Não consegui tirar a captura %s: %s", nome, e)

    def salvar_html(self, nome: str) -> None:
        try:
            (self.pasta_log / f"fb_{nome}.html").write_text(self.page.content(), encoding="utf-8")
        except ErroPlaywright:
            pass

    def ms(self, chave: str) -> int:
        return int(self.cfg[chave] * 1000)

    def botao(self, nome: str) -> Locator:
        return self.page.get_by_role("button", name=nome, exact=True)

    def habilitado(self, loc: Locator) -> bool:
        try:
            return loc.is_visible() and loc.get_attribute("aria-disabled") != "true"
        except ErroPlaywright:
            return False

    def mais_embaixo(self, loc: Locator) -> Locator | None:
        """Entre vários elementos iguais, o mais baixo na tela (o do rodapé)."""
        melhor, y = None, -1.0
        for i in range(loc.count()):
            el = loc.nth(i)
            try:
                caixa = el.bounding_box() if el.is_visible() else None
            except ErroPlaywright:
                caixa = None
            if caixa and caixa["y"] > y:
                melhor, y = el, caixa["y"]
        return melhor

    def checar_sessao(self) -> None:
        url = self.page.url.lower()
        if any(s in url for s in ("/login", "/checkpoint", "two_step_verification", "/recover")):
            self.captura("login")
            raise PrecisaDeVoce("O Facebook pediu login ou verificação: clique em \"Entrar no Facebook\" no painel.")
        sinais = re.compile(r"Confirme sua identidade|Insira o código|Digite a sua senha|Não sou um robô|"
                            r"Confirm your identity|Enter the code|I'm not a robot", re.I)
        try:
            if self.page.locator('iframe[src*="captcha" i]').count() or \
                    self.page.get_by_text(sinais).first.is_visible():
                self.captura("verificacao")
                raise PrecisaDeVoce("O Facebook pediu verificação (captcha ou código): resolva pelo painel, "
                                    "em \"Entrar no Facebook\".")
        except ErroPlaywright:
            pass

    def checar_alerta(self) -> None:
        alertas = self.page.locator('[role="alert"]')
        for i in range(min(alertas.count(), 5)):
            try:
                el = alertas.nth(i)
                texto = normalizar(el.inner_text()) if el.is_visible() else ""
            except ErroPlaywright:
                continue
            if re.search(r"direitos autorais|copyright|não foi possível|couldn't|\berro\b|\berror\b|falhou|failed",
                         texto, re.I):
                self.captura("alerta")
                raise ErroRobo(f"O Facebook mostrou um alerta, parei sem publicar: \"{texto[:200]}\"")

    # -------------------------------------------- Página certa
    def conferir_destinos(self, momento: str) -> None:
        """URL + data-surface: só o portfólio, a Página e o Instagram do Zaldemy. Qualquer outra coisa: aborta."""
        c, rede = self.cfg, self.rede
        u = urlparse(self.page.url)
        q = parse_qs(u.query)
        problemas = []
        if not u.path.startswith("/latest/reels_composer"):
            problemas.append(f"página não é o criador de Reels ({u.path})")
        if q.get("asset_id", [""])[0] != c["page_id"]:
            problemas.append(f"asset_id da URL é {q.get('asset_id', ['?'])[0]}")
        if q.get("business_id", [""])[0] != c["business_id"]:
            problemas.append(f"business_id da URL é {q.get('business_id', ['?'])[0]}")

        superficies = self.page.evaluate(SURFACES_JS)
        achados: dict[str, set] = {"business": set(), "page": set(), "instagram_business_asset": set()}
        nomes = set()
        for s in superficies:
            for tipo, ident, nome in re.findall(
                    r"business_scope:(business|page|instagram_business_asset):(\d+):([^/]+)", s):
                achados[tipo].add(ident)
                nomes.add(nome)
        proibidas = (achados["page"] | achados["business"]) & set(c["paginas_proibidas"])
        if proibidas:
            problemas.append(f"apareceu Página proibida {sorted(proibidas)}")
        if nomes & set(c["nomes_proibidos"]):
            problemas.append(f"apareceu nome proibido {sorted(nomes & set(c['nomes_proibidos']))}")
        if achados["business"] != {c["business_id"]}:
            problemas.append(f"portfólios na tela: {sorted(achados['business']) or 'nenhum'}")
        # Nenhum ID diferente do Zaldemy pode aparecer; o da rede de destino precisa aparecer.
        if not achados["page"] <= {c["page_id"]} or (rede == "facebook" and achados["page"] != {c["page_id"]}):
            problemas.append(f"Páginas na tela: {sorted(achados['page']) or 'nenhuma'}")
        ig = achados["instagram_business_asset"]
        if not ig <= {c["ig_asset_id"]} or (rede == "instagram" and ig != {c["ig_asset_id"]}):
            problemas.append(f"Instagram na tela: {sorted(ig) or 'nenhum'}")
        if problemas:
            self.captura(f"destino_errado_{momento}")
            raise ErroRobo("Página/Instagram não conferem (" + momento + "), parei SEM publicar: " + "; ".join(problemas))
        log.info("Destinos conferidos (%s): %s", momento,
                 f"Página {c['page_id']}" if rede == "facebook" else f"Instagram {c['ig_asset_id']}")

    def conferir_postar_em(self) -> None:
        """Campo "Postar em": deixa marcada SÓ a conta da rede deste envio (cada rede tem o seu vídeo).
        Só aceita as duas contas do Zaldemy na lista; qualquer outra -> aborta. Nunca "Salvar preferência"."""
        p, c = self.page, self.cfg
        alvo = c["page_name"] if self.rede == "facebook" else c["ig_handle"]
        combo = p.locator('[role="combobox"][aria-haspopup="listbox"]').first
        combo.wait_for(state="visible", timeout=self.ms("timeout_pagina_s"))
        for tentativa in range(3):
            combo.click()
            lista = p.get_by_role("listbox").last
            lista.wait_for(state="visible", timeout=10000)
            opcoes = lista.get_by_role("option")
            vistas = []
            for i in range(opcoes.count()):
                op = opcoes.nth(i)
                texto = normalizar(op.inner_text())
                if re.search(r"Salvar preferência|Save preference", texto, re.I):
                    continue
                vistas.append((op, texto, op.get_attribute("aria-selected") == "true"))
            log.info("Postar em: %s", [(t, "marcado" if s else "desmarcado") for _, t, s in vistas])
            # nomes comparados com maiúsculas/minúsculas: "Zaldemy" = Facebook, "zaldemy" = Instagram
            estranhas = [t for _, t, _ in vistas if t not in (c["page_name"], c["ig_handle"])]
            if estranhas or len(vistas) != 2:
                p.keyboard.press("Escape")
                self.captura("postar_em_estranho")
                raise ErroRobo(f"\"Postar em\" tem contas inesperadas {estranhas or [t for _, t, _ in vistas]}: "
                               "parei SEM publicar.")
            # primeiro marca o alvo, depois desmarca a outra (nunca fica sem destino)
            mudar = [(op, t) for op, t, s in vistas if (t == alvo) != s]
            mudar.sort(key=lambda x: x[1] != alvo)
            if not mudar:
                p.keyboard.press("Escape")
                break
            if tentativa == 2:
                p.keyboard.press("Escape")
                raise ErroRobo(f"Não consegui deixar só \"{alvo}\" marcado em \"Postar em\".")
            op, t = mudar[0]
            log.info("%s %s em \"Postar em\"", "Marcando" if t == alvo else "Desmarcando", t)
            op.click()
            p.wait_for_timeout(700)
            p.keyboard.press("Escape")
            p.wait_for_timeout(700)
        texto = normalizar(combo.inner_text())
        if texto != alvo:
            self.captura("postar_em_texto")
            raise ErroRobo(f"\"Postar em\" mostra \"{texto}\" (esperado só \"{alvo}\"): parei SEM publicar.")
        log.info("Postar em: só %s", texto)

    # -------------------------------------------- passos
    def abrir_criador(self) -> None:
        p, c = self.page, self.cfg
        p.goto(URL_CRIADOR.format(page=c["page_id"], biz=c["business_id"]), wait_until="domcontentloaded")
        self.checar_sessao()
        try:
            p.get_by_role("heading", name=re.compile(r"^\s*(Criar reel|Create reel)\s*$", re.I)).first.wait_for(
                state="visible", timeout=self.ms("timeout_pagina_s"))
            self.botao("Adicionar vídeo").wait_for(state="visible", timeout=15000)
        except TempoEsgotado:
            self.checar_sessao()
            self.captura("sem_criador")
            self.salvar_html("sem_criador")
            raise PrecisaDeVoce("O criador de Reels não abriu (login expirado?): clique em \"Entrar no Facebook\".")
        p.wait_for_timeout(1500)
        self.conferir_destinos("ao abrir")
        self.conferir_postar_em()
        self.captura("criador")

    def enviar_video(self, video: Path, duracao: float | None) -> None:
        p = self.page
        with p.expect_file_chooser(timeout=15000) as escolha:
            self.botao("Adicionar vídeo").click()
        escolha.value.set_files(str(video))
        log.info("Vídeo enviado: %s", video.name)
        fim = time.time() + self.cfg["timeout_upload_s"]
        avancar = self.botao("Avançar")
        ultimo = None
        while True:
            self.checar_sessao()
            self.checar_alerta()
            valores = []
            barras = p.get_by_role("progressbar")
            for i in range(barras.count()):
                try:
                    valores.append(barras.nth(i).get_attribute("aria-valuenow"))
                except ErroPlaywright:
                    pass
            corpo = p.locator("body").inner_text()
            m = re.search(r"Reels\s*[·•]\s*(\d+)\s*(?:seconds?|segundos?)", corpo, re.I)
            if valores != ultimo:
                log.info("Upload: barras %s", valores)
                ultimo = valores
            pronto = "100" in valores and self.habilitado(avancar.last)
            if pronto and m:
                segundos = int(m.group(1))
                if duracao and abs(segundos - duracao) > 1.5:
                    raise ErroRobo(f"A prévia mostra Reel de {segundos} s, mas o vídeo tem {duracao:.1f} s.")
                if not re.search(r"1080\s*[x×]\s*1920", corpo):
                    log.warning("Não vi \"1080 x 1920\" na tela")
                log.info("Upload concluído: prévia \"Reels · %d seconds\" (é Reel)", segundos)
                break
            if pronto and self.rede == "instagram":
                # a prévia do Instagram pode não mostrar "Reels · N seconds"; espera um pouco e segue
                if not hasattr(self, "_pronto_desde"):
                    self._pronto_desde = time.time()
                elif time.time() - self._pronto_desde > 8:
                    log.info("Upload concluído (Instagram; prévia sem \"Reels · N seconds\")")
                    break
            if time.time() > fim:
                self.captura("upload_travado")
                raise ErroRobo(f"O upload não terminou em {self.cfg['timeout_upload_s']} s.")
            p.wait_for_timeout(1000)
        self.conferir_destinos("depois do upload")
        self.captura("upload")

    def editor(self) -> Locator:
        p = self.page
        alvo = p.locator('[role="textbox"][contenteditable="true"][aria-label^="Escreva"]')
        if not alvo.count():
            alvo = p.locator('[role="textbox"][contenteditable="true"]')
        for i in range(alvo.count()):
            if alvo.nth(i).is_visible():
                return alvo.nth(i)
        raise ErroRobo("Não achei o campo de texto do Reel.")

    def _fechar_sugestoes(self) -> None:
        p = self.page
        p.wait_for_timeout(600)
        listas = p.get_by_role("listbox")
        for i in range(listas.count()):
            if listas.nth(i).is_visible():
                p.keyboard.press("Escape")
                p.wait_for_timeout(300)
                break

    def _ler(self) -> str:
        return self.editor().evaluate(LER_JS)

    def _conferir_texto(self, esperado: str) -> bool:
        obtido = self._ler()
        if linhas(obtido) == linhas(esperado):
            return True
        if normalizar(obtido) == normalizar(esperado):
            log.warning("Texto confere, mas as quebras de linha ficaram um pouco diferentes")
            return True
        return False

    def _aba(self, nome: str) -> None:
        aba = self.page.get_by_role("tab", name=nome, exact=True)
        aba.click()
        fim = time.time() + 5
        while aba.get_attribute("aria-selected") != "true":
            if time.time() > fim:
                raise ErroRobo(f"Não consegui abrir a aba {nome}.")
            self.page.wait_for_timeout(200)
        self.page.wait_for_timeout(300)

    def _colar(self, texto: str, nome: str) -> None:
        p = self.page
        for tentativa in range(2):
            ed = self.editor()
            ed.click()
            p.keyboard.press("Control+A")
            p.keyboard.press("Delete")
            p.wait_for_timeout(200)
            if self._ler().strip():
                log.warning("O campo do %s não ficou vazio ao limpar", nome)
            if tentativa == 0:
                self.editor().click()
                humano.digitar(p, texto)
            else:
                self.editor().evaluate(COLAR_JS, texto)
            self._fechar_sugestoes()
            if self._conferir_texto(texto):
                log.info("Texto do %s %s e conferido (%d caracteres)", nome,
                         "digitado" if tentativa == 0 else "colado", len(texto))
                return
            log.warning("Texto do %s ficou diferente (tentativa %d)", nome, tentativa + 1)
        self.captura(f"texto_{nome}_diferente")
        raise ErroRobo(f"O texto do {nome} ficou diferente do esperado: parei sem publicar.")

    def preencher_texto(self, texto: str) -> None:
        """Com um destino só, há um campo de texto (sem as abas Facebook/Instagram)."""
        p = self.page
        chave = p.get_by_role("switch", name="Personalizar post para o Facebook e o Instagram")
        if chave.count() and chave.first.is_visible():
            raise ErroRobo("Apareceu \"Personalizar post para o Facebook e o Instagram\": "
                           "o envio deveria ter um destino só. Parei sem publicar.")
        nome = "Facebook" if self.rede == "facebook" else "Instagram"
        self._colar(texto, nome)
        p.wait_for_timeout(500)
        if not self._conferir_texto(texto):
            raise ErroRobo(f"O texto do {nome} mudou depois de colar.")
        self.captura("texto")

    ROTULO_IA = re.compile(r"gerad[oa] (com|por) IA|feito com IA|informações de IA|rótulo de IA|rotular como IA|"
                           r"conteúdo de IA|AI[- ]generated|made with AI|AI info|AI label", re.I)

    def rotulo_ia(self) -> bool:
        """Liga o rótulo de IA se ele existir nesta tela. Nunca trava a publicação. Devolve True se ficou ligado."""
        p = self.page
        if getattr(self, "ia_ligado", False):
            return True
        try:
            for papel in ("switch", "checkbox"):
                chave = p.get_by_role(papel, name=self.ROTULO_IA)
                for i in range(chave.count()):
                    c = chave.nth(i)
                    if not c.is_visible():
                        continue
                    if not c.is_checked():
                        c.click()
                        p.wait_for_timeout(800)
                    if c.is_checked():
                        log.info("Rótulo de IA: ligado")
                        self.ia_ligado = True
                        return True
        except (ErroPlaywright, TempoEsgotado) as e:
            log.warning("Não consegui ligar o rótulo de IA (%s)", str(e).splitlines()[0][:150])
        return False

    def definir_capa(self, imagem: Path) -> None:
        """Miniatura (capa) = banner 1 do dia, por "Escolher miniatura → Carregar imagem"."""
        p = self.page
        if not imagem.exists():
            raise ErroRobo(f"Não achei a imagem da capa: {imagem.name}")
        botao = self.botao("Carregar imagem")
        fim = time.time() + 30  # a seção Miniatura aparece alguns segundos depois do upload
        while not botao.count() and time.time() < fim:
            p.mouse.wheel(0, 400)
            p.wait_for_timeout(1000)
        if not botao.count():
            self.captura("sem_carregar_imagem")
            raise ErroRobo("Não achei \"Carregar imagem\" na Miniatura: parei sem publicar.")
        # 1º "Carregar imagem" = aba; 2º (link azul à direita, dentro do quadro) = abre o seletor de arquivo
        botao.first.scroll_into_view_if_needed()
        botao.first.click()
        p.wait_for_timeout(800)
        link, x = None, -1.0
        textos = p.get_by_text("Carregar imagem", exact=True)
        for i in range(textos.count()):
            el = textos.nth(i)
            try:
                caixa = el.bounding_box() if el.is_visible() else None
            except ErroPlaywright:
                caixa = None
            if caixa and caixa["x"] > x:
                link, x = el, caixa["x"]
        if not link:
            self.captura("sem_link_carregar_imagem")
            raise ErroRobo("Não achei o link \"Carregar imagem\" da Miniatura: parei sem publicar.")
        with p.expect_file_chooser(timeout=15000) as escolha:
            link.click()
        escolha.value.set_files(str(imagem))
        p.wait_for_timeout(2500)
        # se abrir uma janela de recorte/confirmação, confirma
        for nome in ("Salvar", "Aplicar", "Concluir", "Save", "Apply", "Done"):
            dlg_btn = p.get_by_role("dialog").get_by_role("button", name=nome, exact=True)
            if dlg_btn.count() and dlg_btn.first.is_visible():
                log.info("Capa: confirmando a janela (%s)", nome)
                dlg_btn.first.click()
                p.wait_for_timeout(1500)
                break
        self.checar_alerta()
        # prova de que a capa entrou: o link vira "Alterar imagem"
        try:
            p.get_by_text(re.compile(r"^\s*(Alterar imagem|Change image)\s*$", re.I)).first.wait_for(
                state="visible", timeout=20000)
        except TempoEsgotado:
            self.captura("capa_nao_entrou")
            raise ErroRobo("A capa (banner 1) não foi aceita: parei sem publicar.")
        log.info("Capa: %s enviada como miniatura", imagem.name)
        self.captura("capa")

    def na_etapa_compartilhar(self) -> bool:
        try:
            return self.botao("Compartilhar agora").first.is_visible()
        except ErroPlaywright:
            return False

    def avancar_ate_compartilhar(self) -> None:
        """Avançar até a etapa Compartilhar. No Facebook passa por Editar; no Instagram a etapa Editar
        pode vir desativada (aí vai direto). Se a tela não mudar, tenta o Avançar de novo."""
        p = self.page
        for _ in range(6):
            if self.na_etapa_compartilhar():
                p.wait_for_timeout(800)
                self.checar_alerta()
                return
            botao = self.mais_embaixo(self.botao("Avançar"))
            if not botao or not self.habilitado(botao):
                p.wait_for_timeout(2000)
                continue
            antes = p.locator("body").inner_text()[:3000]
            p.keyboard.press("Escape")  # fecha lista de hashtags que possa estar aberta
            botao.click()
            fim = time.time() + 15
            while time.time() < fim:
                p.wait_for_timeout(500)
                if self.na_etapa_compartilhar() or p.locator("body").inner_text()[:3000] != antes:
                    break
            log.info("Avançar → %s", "Compartilhar" if self.na_etapa_compartilhar() else "próxima etapa")
            self.checar_alerta()
        self.captura("nao_avancou")
        raise ErroRobo("Não consegui chegar à etapa Compartilhar.")

    def opcoes_compartilhar(self) -> None:
        p = self.page
        agora = self.botao("Compartilhar agora")
        if agora.get_attribute("aria-pressed") != "true":
            agora.click()
            p.wait_for_timeout(400)
        if agora.get_attribute("aria-pressed") != "true":
            raise ErroRobo("Não consegui deixar \"Compartilhar agora\" selecionado.")
        publico = p.get_by_role("radio", name=re.compile(r"^\s*(Público|Public)\b", re.I))
        if not publico.count():
            raise ErroRobo("Não achei \"Quem pode ver isso? → Público\": parei sem publicar.")
        radio = publico.first
        if not radio.is_checked():
            radio.scroll_into_view_if_needed()
            try:
                radio.click()
            except ErroPlaywright:
                radio.click(force=True)
            p.wait_for_timeout(500)
        if not radio.is_checked():
            self.captura("publico")
            raise ErroRobo("Não consegui marcar \"Público\": parei sem publicar.")
        log.info("Quem pode ver isso: Público")
        for nome in ("Adicionar à playlist", "Compartilhar no story do Facebook", "Adicionar uma enquete"):
            sw = p.get_by_role("switch", name=nome)
            if sw.count() and sw.first.is_checked():
                sw.first.click()
                p.wait_for_timeout(300)
                if sw.first.is_checked():
                    raise ErroRobo(f"Não consegui desligar \"{nome}\".")
                log.info("%s: desliguei", nome)
        log.info("Opções: Compartilhar agora, Público, sem playlist/story/enquete")
        self.captura("opcoes")

    def checagem_final(self, duracao: float | None) -> Locator:
        p = self.page
        self.checar_sessao()
        self.checar_alerta()
        self.conferir_destinos("antes de publicar")
        corpo = p.locator("body").inner_text()
        m = re.search(r"Reels\s*[·•]\s*(\d+)\s*(?:seconds?|segundos?)", corpo, re.I)
        if m:
            if duracao and abs(int(m.group(1)) - duracao) > 1.5:
                raise ErroRobo("A duração da prévia não bate com o vídeo.")
        elif self.rede == "facebook":
            self.captura("sem_prova_de_reel")
            raise ErroRobo("Na etapa final não vi a prévia \"Reels · N seconds\": parei sem publicar.")
        else:
            log.warning("Prévia do Instagram sem \"Reels · N seconds\" (o criador é só de Reels)")
        nome = self.cfg["page_name"] if self.rede == "facebook" else self.cfg["ig_handle"]
        if nome not in corpo:
            raise ErroRobo(f"Não vi o nome \"{nome}\" na prévia.")
        if self.botao("Compartilhar agora").get_attribute("aria-pressed") != "true":
            raise ErroRobo("\"Compartilhar agora\" não está selecionado.")
        # o botão fica desabilitado por alguns segundos (verificação de direitos autorais etc.)
        fim = time.time() + 120
        while True:
            botao = self.mais_embaixo(self.botao("Compartilhar"))
            if botao and self.habilitado(botao):
                break
            if time.time() > fim:
                self.captura("compartilhar_desabilitado")
                raise ErroRobo("O botão final Compartilhar ficou desabilitado por 2 minutos.")
            self.checar_alerta()
            p.wait_for_timeout(2000)
        voltar = self.mais_embaixo(self.botao("Voltar"))
        if voltar:
            b1, b2 = botao.bounding_box(), voltar.bounding_box()
            if b1 and b2 and abs(b1["y"] - b2["y"]) > 30:
                raise ErroRobo("Não tenho certeza de qual é o botão Compartilhar do rodapé.")
        log.info("Checagem final ok")
        self.captura("antes_de_compartilhar")
        return botao

    def descartar(self) -> None:
        p = self.page
        self.limpando = True
        try:
            for _ in range(4):
                cancelar = self.botao("Cancelar")
                if cancelar.count() and cancelar.last.is_visible():
                    cancelar.last.click()
                    break
                voltar = self.mais_embaixo(self.botao("Voltar"))
                if not voltar:
                    break
                voltar.click()
                p.wait_for_timeout(1200)
            dialogo = p.get_by_role("dialog", name=re.compile(r"Sair da página|Leave page", re.I))
            try:
                dialogo.wait_for(state="visible", timeout=8000)
                dialogo.get_by_role("button", name=re.compile(r"^\s*(Descartar alterações|Discard changes)\s*$",
                                                              re.I)).click()
            except TempoEsgotado:
                log.info("O aviso \"Sair da página?\" não apareceu")
            p.wait_for_timeout(2000)
            log.info("Rascunho do Reel descartado (%s)", urlparse(p.url).path)
            self.captura("descartado")
        finally:
            self.limpando = False

    def confirmar(self, texto: str) -> bool:
        """Procura na lista de publicados uma linha "Reel" desta rede com o começo do texto do dia."""
        p, c = self.page, self.cfg
        p.wait_for_timeout(5000)
        self.captura("depois_de_compartilhar")
        primeira = normalizar(texto.split("\n")[0])[:25].lower()
        # cada linha da tabela traz no data-surface "post:FB_PAGE_POST:<id>" ou "post:IG_POST:<id>"
        icone = '[data-surface*="FB_PAGE_POST"]' if self.rede == "facebook" else '[data-surface*="IG_POST"]'
        fim = time.time() + c["confirmacao_s"]
        while True:
            p.goto(URL_PUBLICADOS.format(page=c["page_id"], biz=c["business_id"]), wait_until="domcontentloaded")
            self.checar_sessao()
            try:
                p.get_by_role("row").nth(1).wait_for(state="visible", timeout=self.ms("timeout_pagina_s"))
            except TempoEsgotado:
                pass
            p.wait_for_timeout(2000)
            achou = False
            linhas_tab = p.get_by_role("row")
            for i in range(min(linhas_tab.count(), 15)):
                linha = linhas_tab.nth(i)
                try:
                    t = normalizar(linha.inner_text()).lower()
                except ErroPlaywright:
                    continue
                if primeira in t and "reel" in t and linha.locator(icone).count():
                    achou = True
                    break
            log.info("Confirmação no %s: %s (procurando \"%s...\")", self.rede, "sim" if achou else "ainda não", primeira)
            if achou:
                self.captura("confirmado")
                return True
            if time.time() > fim:
                self.captura("nao_confirmado")
                self.salvar_html("publicados")
                return False
            p.wait_for_timeout(c["intervalo_verificacao_s"] * 1000)


def publicar(video: Path, texto: str, rede: str, dry_run: bool = False, palavras: list[str] | None = None) -> int:
    """Publica UM Reel numa rede ("facebook" = Página Zaldemy, "instagram" = @zaldemy)."""
    cfg = carregar_cfg()
    pasta_log = RAIZ / "logs" / "facebook" / f"{datetime.now():%Y-%m-%d_%H%M%S}_{rede}"
    pasta_log.mkdir(parents=True, exist_ok=True)
    arquivo_log = logging.FileHandler(pasta_log / "robo.log", encoding="utf-8")
    arquivo_log.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S"))
    log.addHandler(arquivo_log)
    try:
        log.info("=== Robô Reels · %s: %s · modo %s ===", rede.upper(), video.name,
                 "TESTE (sem publicar)" if dry_run else "PÚBLICO")
        if not video.exists() or not texto.strip():
            log.error("Faltou o vídeo (%s) ou o texto do %s", video.name, rede)
            return ENTRADA_INVALIDA
        if not humano.legenda_ok(texto, rede):
            return ENTRADA_INVALIDA
        if rede == "instagram":
            if len(texto) > LIMITE_IG_CARACTERES:
                log.error("Legenda do Instagram com %d caracteres (limite %d)", len(texto), LIMITE_IG_CARACTERES)
                return ENTRADA_INVALIDA
            n_tags = len(re.findall(r"(?<!\w)#\w+", texto))
            if n_tags > LIMITE_IG_HASHTAGS:
                log.error("Legenda do Instagram com %d hashtags (o Instagram aceita %d)", n_tags, LIMITE_IG_HASHTAGS)
                return ENTRADA_INVALIDA
        hash_video = sha256(video)
        anterior = ja_publicado(hash_video)
        if anterior and not dry_run:
            log.info("Este vídeo já foi enviado ao %s em %s. Nada a fazer.", rede, anterior.get("quando"))
            return OK
        duracao = duracao_video(video)
        perfil = (RAIZ / cfg["perfil_chrome"]).resolve()
        if not perfil.exists():
            log.error("O Chrome do robô ainda não existe: clique em \"Entrar no Facebook\" no painel.")
            return PRECISA_DE_VOCE

        with sync_playwright() as pw:
            try:
                ctx = pw.chromium.launch_persistent_context(
                    user_data_dir=str(perfil), channel="chrome", headless=False,
                    viewport={"width": cfg["largura_janela"], "height": cfg["altura_janela"]},
                    args=humano.ARGS_CHROME, ignore_default_args=humano.IGNORAR_ARGS_CHROME, locale="pt-BR")
            except ErroPlaywright as e:
                log.error("Não consegui abrir o Chrome do robô (está aberto em outra janela?): %s",
                          str(e).splitlines()[0][:200])
                return PRECISA_DE_VOCE
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.set_default_timeout(30000)
            robo = RoboReels(cfg, page, pasta_log, dry_run, rede)
            try:
                inicio = time.time()
                robo.abrir_criador()
                robo.enviar_video(video, duracao)
                humano.pausa(page=page)
                robo.preencher_texto(texto)
                humano.pausa(page=page)
                robo.definir_capa(video.parent / "banner1.png")
                humano.pausa(page=page)
                robo.rotulo_ia()
                robo.avancar_ate_compartilhar()
                humano.pausa(page=page)
                robo.opcoes_compartilhar()
                if not robo.rotulo_ia():
                    log.warning("Não achei o rótulo de IA no criador do %s: publicando sem ele", rede)
                humano.pausa(page=page)
                botao = robo.checagem_final(duracao)
                humano.pausa(page=page)
                if dry_run:
                    log.info("Modo teste: NÃO cliquei em Compartilhar. Descartando.")
                    robo.descartar()
                    log.info("=== Teste do %s concluído: tudo pronto para publicar ===", rede)
                    return OK
                # registra ANTES de clicar: se algo der errado depois, nunca publica de novo sozinho
                gravar_registro(hash_video, {"quando": datetime.now().isoformat(timespec="seconds"), "rede": rede,
                                             "video": str(video), "palavras": palavras or [], "clicado": True})
                botao.click()
                log.info("Cliquei em Compartilhar")
                try:
                    ok = robo.confirmar(texto)
                except (ErroPlaywright, TempoEsgotado) as e:
                    log.warning("O navegador fechou ou travou enquanto eu conferia (%s)", str(e).splitlines()[0])
                    ok = False
                if not ok and rede == "facebook":
                    ok = _confirmar_pela_api(texto, inicio)
                gravar_registro(hash_video, {"confirmado": ok})
                if ok:
                    log.info("=== Reel publicado e confirmado no %s ===", rede)
                    return OK
                log.error("Cliquei em Compartilhar, mas não confirmei o Reel no %s. Confira no Business Suite "
                          "(não vou publicar de novo sozinho).", rede)
                return ERRO
            except ErroRobo as e:
                log.error("%s", e)
                robo.captura("erro")
                robo.salvar_html("erro")
                return e.codigo
            except (ErroPlaywright, TempoEsgotado) as e:
                log.exception("Erro do navegador: %s", e)
                robo.captura("erro")
                robo.salvar_html("erro")
                return ERRO
            finally:
                ctx.close()
    finally:
        log.info("Log e capturas em %s", pasta_log)
        log.removeHandler(arquivo_log)
        arquivo_log.close()


def _confirmar_pela_api(texto: str, desde: float) -> bool:
    """Plano B (só leitura): procura o Reel na Página Zaldemy pela Graph API, por até ~2 minutos."""
    try:
        import meta_api
        if not meta_api.configurado():
            return False
        api = meta_api.Meta()
        trecho = normalizar(texto.strip().splitlines()[0])[:60]
        for _ in range(5):
            if api.reel_na_pagina(trecho, desde):
                log.info("Confirmado pela API: o Reel está na Página Zaldemy")
                return True
            time.sleep(25)
    except Exception as e:  # noqa: BLE001
        log.warning("Não consegui conferir pela API: %s", e)
    return False


class _JaPublicou(Exception):
    pass


def publicar_api(video: Path, texto: str, rede: str, dry_run: bool, palavras: list[str] | None) -> int | None:
    """Publica pela Graph API. Devolve o código, ou None se falhou ANTES de publicar (pode tentar o navegador)."""
    import meta_api
    pasta_log = RAIZ / "logs" / "facebook" / f"{datetime.now():%Y-%m-%d_%H%M%S}_{rede}_api"
    pasta_log.mkdir(parents=True, exist_ok=True)
    arquivo_log = logging.FileHandler(pasta_log / "robo.log", encoding="utf-8")
    arquivo_log.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S"))
    log.addHandler(arquivo_log)
    publicou = False
    try:
        log.info("=== Reels pela API · %s: %s · modo %s ===", rede.upper(), video.name,
                 "TESTE (sem publicar)" if dry_run else "PÚBLICO")
        if not video.exists() or not texto.strip():
            log.error("Faltou o vídeo (%s) ou o texto do %s", video.name, rede)
            return ENTRADA_INVALIDA
        if not humano.legenda_ok(texto, rede):
            return ENTRADA_INVALIDA
        hash_video = sha256(video)
        anterior = ja_publicado(hash_video)
        if anterior and not dry_run:
            log.info("Este vídeo já foi enviado ao %s em %s. Nada a fazer.", rede, anterior.get("quando"))
            return OK
        m = meta_api.Meta()
        m.verificar()

        def registrar():
            nonlocal publicou
            publicou = True
            gravar_registro(hash_video, {"quando": datetime.now().isoformat(timespec="seconds"), "rede": rede,
                                         "video": str(video), "palavras": palavras or [], "clicado": True,
                                         "via": "api"})
        m.antes_de_publicar = registrar
        capa = video.parent / "banner1.png"
        r = (m.facebook if rede == "facebook" else m.instagram)(video, texto, capa, dry_run)
        if dry_run:
            log.info("=== Teste pela API do %s concluído: %s ===", rede, r)
            return OK
        gravar_registro(hash_video, {"confirmado": True, "link": r.get("link", "")})
        log.info("=== Reel publicado pela API no %s: %s ===", rede, r.get("link", ""))
        return OK
    except meta_api.ErroMeta as e:
        log.error("API do %s: %s", rede, e)
        if publicou:
            log.error("A publicação já tinha sido pedida: não vou tentar de novo (confira no %s).", rede)
            return ERRO
        return None
    finally:
        log.info("Log em %s", pasta_log)
        log.removeHandler(arquivo_log)
        arquivo_log.close()


def publicar_meta(pasta: Path, dry_run: bool = False, palavras: list[str] | None = None) -> dict[str, int]:
    """Facebook e Instagram do dia, cada um com o seu vídeo e o seu texto. Devolve {rede: código}.
    Cada rede usa o método do config ("metodo_facebook" / "metodo_instagram": "api" ou "navegador").
    Pela API, se ela falhar antes de publicar, usa o navegador."""
    import meta_api
    texto_fb, texto_ig = textos_meta(pasta)
    cfg = carregar_cfg()
    resultado = {}
    for rede, texto in (("facebook", texto_fb), ("instagram", texto_ig)):
        video = pasta / f"video_{rede}.mp4"
        humano.intervalo_entre_redes(rede, dry_run)
        usar_api = cfg.get(f"metodo_{rede}", cfg.get("metodo", "api")) == "api" and meta_api.configurado()
        log.info("%s: publicação pelo %s", rede.capitalize(), "API" if usar_api else "navegador")
        codigo = publicar_api(video, texto, rede, dry_run, palavras) if usar_api else None
        if codigo is None:
            if usar_api:
                log.warning("API do %s falhou antes de publicar: usando o navegador", rede)
            codigo = publicar(video, texto, rede, dry_run, palavras)
        resultado[rede] = codigo
    return resultado


def main(argv=None) -> int:
    configurar_log()
    a = argparse.ArgumentParser(description="Publica o Reel do dia na Página Zaldemy e no Instagram @zaldemy.")
    a.add_argument("--data", help="Data do vídeo (AAAA-MM-DD). Padrão: hoje.")
    a.add_argument("--dry-run", action="store_true", help="Faz tudo menos publicar, e descarta.")
    a.add_argument("--so", choices=["facebook", "instagram"], help="Só uma das redes.")
    a.add_argument("--pasta", help="Pasta com os vídeos e descricoes.txt (padrão: a do dia).")
    a.add_argument("--navegador", action="store_true", help="Com --so: usa o navegador em vez da API.")
    args = a.parse_args(argv)
    pasta = Path(args.pasta) if args.pasta else RAIZ / "output" / (args.data or date.today().isoformat()) / idioma_publicacao()
    palavras = []
    if (pasta / "conteudo.json").exists():
        c = json.loads((pasta / "conteudo.json").read_text(encoding="utf-8"))
        palavras = c.get("registro") or [c.get("palavra", "")] + [o.get("en", "") for o in c.get("outras", [])]
    if args.so:
        texto_fb, texto_ig = textos_meta(pasta)
        texto = texto_fb if args.so == "facebook" else texto_ig
        video = pasta / f"video_{args.so}.mp4"
        if args.navegador:
            return publicar(video, texto, args.so, args.dry_run, palavras)
        codigo = publicar_api(video, texto, args.so, args.dry_run, palavras)
        return publicar(video, texto, args.so, args.dry_run, palavras) if codigo is None else codigo
    codigos = publicar_meta(pasta, args.dry_run, palavras)
    return max(codigos.values())


if __name__ == "__main__":
    sys.exit(main())
