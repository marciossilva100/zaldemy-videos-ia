"""Robô que publica um vídeo no TikTok pelo TikTok Studio (Playwright + Chrome com perfil já logado).

Fluxo baseado na inspeção do TikTok Studio em pt-BR (08/12/2026). Onde o comportamento não foi
confirmado, o robô age de forma defensiva e registra no log o que encontrou.

Uso direto (normalmente quem chama é o run_daily.py):
  python tiktok/tiktok_poster.py --video caminho.mp4 --descricao caminho.txt [--dry-run] [--private]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import sys
import time
import tomllib
from datetime import date, datetime
from pathlib import Path

from playwright.sync_api import Error as ErroPlaywright
from playwright.sync_api import Locator, Page, sync_playwright
from playwright.sync_api import TimeoutError as TempoEsgotado

sys.path.insert(0, str(Path(__file__).resolve().parent))
import humano  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
PASTA = Path(__file__).resolve().parent
URL_ENVIO = "https://www.tiktok.com/tiktokstudio/upload"
URL_CONTEUDO = "https://www.tiktok.com/tiktokstudio/content"
REGISTRO = PASTA / "posted.json"

# Códigos de saída
OK, ERRO, PRECISA_DE_VOCE, ENTRADA_INVALIDA = 0, 1, 2, 3

log = logging.getLogger("tiktok")

COLAR_TEXTO_JS = """(el, text) => {
  el.focus();
  const s = getSelection(); s.selectAllChildren(el); s.collapseToEnd();
  const dt = new DataTransfer(); dt.setData('text/plain', text);
  el.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true}));
}"""

MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


def idioma_publicacao() -> str:
    """Idioma do vídeo publicado: o marcado no painel (config.json "idiomas"). Se os dois estiverem
    marcados, publica o português."""
    try:
        idiomas = json.loads((RAIZ / "config.json").read_text(encoding="utf-8")).get("idiomas") or ["pt"]
    except (OSError, json.JSONDecodeError):
        idiomas = ["pt"]
    return "pt" if "pt" in idiomas else idiomas[0]


def rx(*textos: str, inteiro: bool = True) -> re.Pattern:
    """Regex que aceita qualquer um dos textos (PT/EN), sem diferenciar maiúsculas."""
    corpo = "|".join(re.escape(t) for t in textos)
    return re.compile(rf"^\s*({corpo})\s*$" if inteiro else rf"({corpo})", re.I)


class ErroRobo(Exception):
    codigo = ERRO


class PrecisaDeVoce(ErroRobo):
    """Sessão expirada, captcha ou verificação: alguém precisa agir no navegador."""
    codigo = PRECISA_DE_VOCE


def normalizar(texto: str) -> str:
    texto = texto.replace("​", "").replace("﻿", "").replace("\r\n", "\n")
    return re.sub(r"\s+", " ", texto).strip()


def tamanho_utf16(texto: str) -> int:
    return len(texto.encode("utf-16-le")) // 2


def sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def ler_registro() -> dict:
    if REGISTRO.exists():
        return json.loads(REGISTRO.read_text(encoding="utf-8"))
    return {}


def gravar_registro(hash_video: str, dados: dict) -> None:
    reg = ler_registro()
    reg[hash_video] = dados
    tmp = REGISTRO.with_suffix(".tmp")
    tmp.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(REGISTRO)


def _norm_palavra(p: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", (p or "").lower()).strip()


def palavra_ja_publicada(palavras: list[str]) -> str | None:
    """Alguma palavra deste quiz já saiu em outra publicação (pública)? Devolve qual."""
    novas = {_norm_palavra(p) for p in palavras if p}
    for item in ler_registro().values():
        if item.get("privado"):
            continue
        usadas = {_norm_palavra(p) for p in item.get("palavras", [])}
        repetida = novas & usadas
        if repetida:
            return sorted(repetida)[0]
    return None


def ja_publicado(hash_video: str) -> dict | None:
    """Publicação pública já registrada deste vídeo (as de teste com --private não contam)."""
    item = ler_registro().get(hash_video)
    if item and not item.get("privado"):
        return item
    return None


class Robo:
    def __init__(self, cfg: dict, page: Page, pasta_log: Path, dry_run: bool, privado: bool):
        self.cfg = cfg
        self.page = page
        self.pasta_log = pasta_log
        self.dry_run = dry_run
        self.privado = privado
        self.n_captura = 0
        self.limpando = False
        page.on("dialog", self._dialogo_nativo)

    # ------------------------------------------------------------------ utilidades
    def _dialogo_nativo(self, d) -> None:
        """Diálogos do navegador (ex.: "Sair do site?"). Só aceita durante a limpeza."""
        log.info("Diálogo do navegador (%s): %s", d.type, d.message)
        if self.limpando:
            d.accept()
        else:
            d.dismiss()

    def captura(self, nome: str) -> None:
        self.n_captura += 1
        try:
            self.page.screenshot(path=str(self.pasta_log / f"{self.n_captura:02d}_{nome}.png"), full_page=False)
        except ErroPlaywright as e:
            log.warning("Não consegui tirar a captura %s: %s", nome, e)

    def salvar_html(self, nome: str = "pagina") -> None:
        try:
            (self.pasta_log / f"{nome}.html").write_text(self.page.content(), encoding="utf-8")
        except ErroPlaywright as e:
            log.warning("Não consegui salvar o HTML: %s", e)

    def ms(self, chave: str) -> int:
        return int(self.cfg[chave] * 1000)

    def primeiro_existente(self, *seletores: str) -> Locator:
        for s in seletores:
            loc = self.page.locator(s)
            if loc.count():
                return loc.first
        return self.page.locator(seletores[0]).first

    def checar_captcha(self) -> None:
        p = self.page
        sinais = [
            p.locator('iframe[src*="captcha" i]'),
            p.locator('[id*="captcha" i]:visible, [class*="captcha" i]:visible'),
            p.get_by_text(re.compile(r"Arraste o controle deslizante|Drag the slider|Verifique para continuar|"
                                     r"Verify to continue|verificação em duas etapas|2-step verification", re.I)),
        ]
        for s in sinais:
            try:
                if s.count() and s.first.is_visible():
                    self.captura("captcha")
                    raise PrecisaDeVoce("Apareceu captcha ou verificação. Resolva no navegador com "
                                        "\"Entrar no TikTok.bat\" e tente de novo.")
            except ErroPlaywright:
                continue

    def clicar_controle(self, entrada: Locator) -> None:
        """Clica no rótulo ou no trilho visível de um switch/checkbox/radio (o input é escondido)."""
        for alvo in (entrada.locator("xpath=ancestor::label[1]"), entrada.locator("xpath=..")):
            try:
                if alvo.count() and alvo.first.is_visible():
                    alvo.first.click()
                    return
            except ErroPlaywright:
                continue
        entrada.click(force=True)

    def esperar_estado(self, entrada: Locator, marcado: bool, segundos: float = 5) -> bool:
        fim = time.time() + segundos
        while time.time() < fim:
            try:
                if entrada.is_checked() == marcado:
                    return True
            except ErroPlaywright:
                pass
            self.page.wait_for_timeout(200)
        return False

    def ajustar(self, entrada: Locator, marcado: bool, nome: str) -> None:
        entrada.wait_for(state="attached", timeout=10000)
        if entrada.is_checked() == marcado:
            log.info("%s: já está %s", nome, "ligado" if marcado else "desligado")
            return
        self.clicar_controle(entrada)
        if not self.esperar_estado(entrada, marcado):
            entrada.click(force=True)  # último recurso
            if not self.esperar_estado(entrada, marcado):
                raise ErroRobo(f"Não consegui deixar \"{nome}\" {'ligado' if marcado else 'desligado'}.")
        log.info("%s: agora está %s", nome, "ligado" if marcado else "desligado")

    def modais_visiveis(self) -> list[Locator]:
        modais = self.page.locator('.TUXModal[role="dialog"]')
        return [modais.nth(i) for i in range(modais.count()) if modais.nth(i).is_visible()]

    def botao_no_modal(self, modal: Locator, *textos: str) -> Locator:
        return modal.get_by_role("button", name=rx(*textos)).first

    def dismiss_known_modals(self, permitir_ia: bool = False) -> None:
        """Fecha os modais conhecidos. Modal desconhecido: captura, salva o HTML e para sem publicar."""
        for _ in range(6):
            modais = self.modais_visiveis()
            if not modais:
                return
            modal = modais[0]
            texto = normalizar(modal.inner_text())
            if re.search(r"verificaç(ões|ão) automátic|automatic content check", texto, re.I):
                log.info("Modal de verificações automáticas: clicando em Cancelar")
                self.botao_no_modal(modal, "Cancelar", "Cancel").click()
            elif re.search(r"conteúdo gerado por IA|AI-generated content", texto, re.I):
                log.info("Modal do rótulo de IA: clicando em Ativar")
                self.botao_no_modal(modal, "Ativar", "Turn on").click()
            elif re.search(r"Descartar esta publicação|Discard this post", texto, re.I) and not self.limpando:
                log.info("Modal de descartar apareceu sem pedir: clicando em Continuar edição")
                self.botao_no_modal(modal, "Continuar edição", "Continue editing").click()
            elif re.search(r"Editar capa|Edit cover", texto, re.I):
                log.info("Editor de capa aberto: clicando em Cancelar")
                self.botao_no_modal(modal, "Cancelar", "Cancel").click()
            else:
                self.captura("modal_desconhecido")
                self.salvar_html("modal_desconhecido")
                raise ErroRobo(f"Modal desconhecido, parei sem publicar: \"{texto[:200]}\"")
            try:
                modal.wait_for(state="hidden", timeout=5000)
            except TempoEsgotado:
                pass
        raise ErroRobo("Os modais não fecharam.")

    # ------------------------------------------------------------------ passos
    def contar_publicacoes(self) -> int | None:
        """Lê o número da aba "Publicações N" na página de conteúdo."""
        p = self.page
        p.goto(URL_CONTEUDO, wait_until="domcontentloaded")
        self._checar_sessao()
        alvo = p.get_by_text(re.compile(r"^\s*(Publicações|Posts)\s*\d+\s*$", re.I)).first
        try:
            alvo.wait_for(state="visible", timeout=self.ms("timeout_pagina_s"))
            n = int(re.search(r"\d+", alvo.inner_text()).group())
            return n
        except (TempoEsgotado, AttributeError):
            corpo = p.locator("body").inner_text()
            m = re.search(r"(Publicações|Posts)\s*(\d+)", corpo)
            if m:
                return int(m.group(2))
            log.warning("Não consegui ler o número de publicações")
            return None

    def _checar_sessao(self) -> None:
        if "/login" in self.page.url:
            raise PrecisaDeVoce("Sessão do TikTok expirada: rode \"Entrar no TikTok.bat\" e faça o login.")
        self.checar_captcha()

    def open_upload(self) -> None:
        p = self.page
        p.goto(URL_ENVIO, wait_until="domcontentloaded")
        self._checar_sessao()
        try:
            p.locator('[data-e2e="select_video_button"]').wait_for(state="visible", timeout=self.ms("timeout_pagina_s"))
        except TempoEsgotado:
            self._checar_sessao()
            self.captura("sem_pagina_de_envio")
            raise PrecisaDeVoce("A página de envio não carregou (sessão expirada?): rode \"Entrar no TikTok.bat\".")
        self.dismiss_known_modals()
        self.captura("pagina_de_envio")

    def check_account(self) -> str:
        p = self.page
        avatar = self.primeiro_existente('[data-tt="components_Avatar_AvatarImg"]', "header img")
        avatar.click()
        link = p.locator('a[href*="tiktok.com/@"]').first
        try:
            link.wait_for(state="attached", timeout=10000)
        except TempoEsgotado:
            self.captura("menu_conta")
            raise ErroRobo("Não achei o link do perfil no menu da conta: não dá para conferir a conta.")
        m = re.search(r"tiktok\.com/@([^/?#\"]+)", link.get_attribute("href") or "")
        p.keyboard.press("Escape")
        usuario = (m.group(1) if m else "").lower()
        esperado = self.cfg["expected_username"].lstrip("@").lower()
        if usuario != esperado:
            self.captura("conta_errada")
            raise ErroRobo(f"Conta logada é @{usuario or '?'}, mas a esperada é @{esperado}. Nada foi enviado.")
        log.info("Conta conferida: @%s", usuario)
        return usuario

    def upload_file(self, video: Path) -> None:
        entrada = self.primeiro_existente('[data-e2e="select_video_container"] input[type="file"]',
                                          'input[type="file"][accept^="video"]')
        entrada.set_input_files(str(video))
        log.info("Arquivo enviado para o campo: %s", video.name)

    def wait_upload_done(self) -> None:
        p = self.page
        status = p.locator('[data-e2e="upload_status_container"]')
        status.wait_for(state="attached", timeout=30000)
        fim = time.time() + self.cfg["timeout_upload_s"]
        ultimo = ""
        while True:
            self.checar_captcha()
            self.dismiss_known_modals()
            texto = normalizar(status.inner_text()) if status.count() else ""
            if texto != ultimo:
                log.info("Upload: %s", texto[:80])
                ultimo = texto
            if re.search(r"Falha|falhou|failed|Tente novamente|Try again|\berro\b|\berror\b", texto, re.I):
                self.captura("erro_upload")
                raise ErroRobo(f"Erro no upload: \"{texto[:200]}\"")
            if re.search(r"\b(Enviado|Uploaded)\b", texto, re.I) and not re.search(r"Enviando|Uploading", texto, re.I):
                break
            if time.time() > fim:
                self.captura("upload_travado")
                raise TempoEsgotado(f"Upload não terminou em {self.cfg['timeout_upload_s']} s")
            p.wait_for_timeout(1000)
        capa = p.locator('[data-e2e="cover_container"]')
        fim = time.time() + self.cfg["timeout_capa_s"]
        while capa.count() and re.search(r"Processando|Processing", capa.inner_text(), re.I):
            if time.time() > fim:
                self.captura("capa_processando")
                raise ErroRobo("A capa continuou \"Processando\" além do tempo limite.")
            p.wait_for_timeout(1000)
        p.wait_for_timeout(800)  # o modal de verificações automáticas costuma surgir logo depois
        self.dismiss_known_modals()
        self.captura("upload_concluido")

    def fill_caption(self, texto: str) -> None:
        p = self.page
        if tamanho_utf16(texto) > 4000:
            raise ErroRobo(f"Descrição com {tamanho_utf16(texto)} caracteres (UTF-16); o limite é 4000.")
        editor = self.primeiro_existente(
            '[data-e2e="caption_container"] .public-DraftEditor-content[contenteditable="true"]',
            '[data-e2e="caption_container"] [contenteditable="true"]')
        editor.wait_for(state="visible", timeout=15000)
        for _ in range(2):  # o campo vem com o nome do arquivo: apaga
            editor.click()
            p.keyboard.press("Control+A")
            p.keyboard.press("Delete")
            if not normalizar(editor.inner_text()):
                break
        esperado = normalizar(texto)
        humano.digitar(p, texto)

        def confere(segundos: float) -> bool:
            fim = time.time() + segundos
            while normalizar(editor.inner_text()) != esperado:
                if time.time() > fim:
                    return False
                p.wait_for_timeout(250)
            return True

        if confere(5):
            log.info("Descrição digitada")
        else:
            log.warning("A descrição digitada ficou diferente; apagando e colando de uma vez")
            sugestoes = p.locator('.mention-list-popover [role="option"]')
            if sugestoes.count() and sugestoes.first.is_visible():
                p.keyboard.press("Escape")
            editor.click()
            p.keyboard.press("Control+A")
            p.keyboard.press("Delete")
            editor.evaluate(COLAR_TEXTO_JS, texto)
            if not confere(5):
                self.captura("descricao_diferente")
                obtido = normalizar(editor.inner_text())
                raise ErroRobo(f"A descrição ficou diferente do esperado.\nEsperado: {esperado[:300]}\nObtido: {obtido[:300]}")
        sugestoes = p.locator('.mention-list-popover [role="option"]')
        if sugestoes.count() and sugestoes.first.is_visible():
            p.keyboard.press("Escape")
        log.info("Descrição preenchida (%d caracteres)", tamanho_utf16(texto))
        self.captura("descricao")

    def set_options(self) -> None:
        p = self.page
        agora = p.locator('[data-e2e="schedule_container"] input[type="radio"][value="post_now"]')
        if agora.count():
            self.ajustar(agora.first, True, "Quando publicar: Agora")
        else:
            log.warning("Não achei a opção \"Agora\" (post_now); vou conferir o botão final")

        desejado = ("Somente você", "Only you") if self.privado else ("Todos", "Everyone")
        combo = p.locator('[data-e2e="video_visibility_container"] button[role="combobox"]').first
        combo.wait_for(state="visible", timeout=10000)
        if not rx(*desejado, inteiro=False).search(combo.inner_text()):
            combo.click()
            p.get_by_role("option", name=rx(*desejado)).first.click()
            p.wait_for_timeout(300)
        if not rx(*desejado, inteiro=False).search(combo.inner_text()):
            raise ErroRobo(f"Não consegui escolher \"{desejado[0]}\" em Quem pode ver.")
        log.info("Quem pode ver: %s", normalizar(combo.inner_text()))

        mais = p.locator('[data-e2e="advanced_settings_container"]').first
        if mais.count() and re.search(r"Exibir mais|Show more", mais.inner_text(), re.I):
            mais.get_by_text(re.compile(r"Exibir mais|Show more", re.I)).first.click()
            p.wait_for_timeout(1000)

        divulgar = p.locator('[data-e2e="disclose_content_container"] input[role="switch"]')
        if divulgar.count():
            self.ajustar(divulgar.first, False, "Divulgue o conteúdo da publicação")
        self.captura("opcoes")

    def rotulo_ia(self) -> None:
        """Liga "Conteúdo gerado por IA" em Mais opções. Se não achar ou não ligar, só registra e segue."""
        p = self.page
        try:
            chave = p.locator('[data-e2e="aigc_container"] input[role="switch"]')
            if not chave.count():
                mais = p.get_by_text(re.compile(r"Exibir mais|Mais opções|Show more", re.I))
                if mais.count():
                    mais.first.click()
                    p.wait_for_timeout(1000)
            if not chave.count():
                log.warning("Não achei \"Conteúdo gerado por IA\": publicando sem o rótulo")
                return
            if not chave.first.is_checked():
                self.clicar_controle(chave.first)
                modal = p.locator('.TUXModal[role="dialog"]').filter(
                    has_text=re.compile(r"conteúdo gerado por IA|AI-generated content", re.I)).first
                try:
                    modal.wait_for(state="visible", timeout=5000)
                    self.botao_no_modal(modal, "Ativar", "Turn on").click()
                    modal.wait_for(state="hidden", timeout=5000)
                except TempoEsgotado:
                    pass
            if self.esperar_estado(chave.first, True):
                log.info("Rótulo de conteúdo gerado por IA: ligado")
                self.captura("rotulo_ia")
            else:
                log.warning("O rótulo de IA não ficou ligado: publicando sem ele")
        except (ErroPlaywright, TempoEsgotado) as e:
            log.warning("Não consegui ligar o rótulo de IA (%s): publicando sem ele", str(e).splitlines()[0][:150])

    def final_checks(self, texto: str) -> Locator:
        p = self.page
        self.dismiss_known_modals()
        self.checar_captcha()
        botao = p.locator('[data-e2e="post_video_button"]').first
        botao.wait_for(state="visible", timeout=10000)
        rotulo = normalizar(botao.inner_text())
        if re.search(r"Agendar|Schedule", rotulo, re.I):
            raise ErroRobo("O botão final está como \"Agendar\": algo mudou o modo de publicação.")
        if not rx("Publicar", "Post").search(rotulo):
            raise ErroRobo(f"Botão final inesperado: \"{rotulo}\"")
        problemas = []
        status = normalizar(p.locator('[data-e2e="upload_status_container"]').inner_text())
        if not re.search(r"\b(Enviado|Uploaded)\b", status, re.I):
            problemas.append("upload não mostra Enviado")
        capa = p.locator('[data-e2e="cover_container"]')
        if capa.count() and re.search(r"Processando|Processing", capa.inner_text(), re.I):
            problemas.append("capa ainda processando")
        editor = self.primeiro_existente(
            '[data-e2e="caption_container"] .public-DraftEditor-content[contenteditable="true"]',
            '[data-e2e="caption_container"] [contenteditable="true"]')
        if normalizar(editor.inner_text()) != normalizar(texto):
            problemas.append("descrição não confere")
        desejado = ("Somente você", "Only you") if self.privado else ("Todos", "Everyone")
        visib = p.locator('[data-e2e="video_visibility_container"] button[role="combobox"]').first.inner_text()
        if not rx(*desejado, inteiro=False).search(visib):
            problemas.append(f"visibilidade é \"{normalizar(visib)}\"")
        agora = p.locator('[data-e2e="schedule_container"] input[value="post_now"]')
        if agora.count() and not agora.first.is_checked():
            problemas.append("\"Agora\" não está marcado")
        if self.modais_visiveis():
            problemas.append("há um modal aberto")
        fim = time.time() + 30
        while not (botao.is_enabled() and botao.get_attribute("aria-disabled") != "true"):
            if time.time() > fim:
                problemas.append("botão Publicar desabilitado")
                break
            p.wait_for_timeout(500)
        if problemas:
            self.captura("checagem_final")
            raise ErroRobo("Checagem final falhou: " + "; ".join(problemas))
        log.info("Checagem final ok")
        self.captura("pronto_para_publicar")
        return botao

    def descartar(self) -> None:
        p = self.page
        self.limpando = True
        try:
            p.locator('[data-e2e="discard_post_button"]').first.click()
            modal = p.locator('.TUXModal[role="dialog"]').filter(
                has_text=re.compile(r"Descartar esta publicação|Discard this post", re.I)).first
            modal.wait_for(state="visible", timeout=10000)
            self.botao_no_modal(modal, "Descartar", "Discard").click()
            p.locator('[data-e2e="select_video_button"]').wait_for(state="visible", timeout=30000)
            log.info("Rascunho descartado")
            self.captura("descartado")
        finally:
            self.limpando = False

    def confirm_published(self, texto: str, n_antes: int | None) -> dict:
        p = self.page
        # 1) sinais na própria página
        sinal = None
        fim = time.time() + self.cfg["timeout_confirmacao_s"]
        sucesso = re.compile(r"publicad|Video published|vídeo foi publicado|uploaded|enviado com sucesso", re.I)
        while time.time() < fim:
            if "/tiktokstudio/content" in p.url:
                sinal = f"redirecionou para {p.url}"
                break
            avisos = p.locator('[role="alert"], [class*="toast" i], [class*="Toast"], .TUXModal[role="dialog"]')
            textos = [normalizar(avisos.nth(i).inner_text()) for i in range(min(avisos.count(), 5))
                      if avisos.nth(i).is_visible()]
            achado = next((t for t in textos if sucesso.search(t)), None)
            if achado:
                sinal = f"aviso: {achado[:150]}"
                break
            if not p.locator('[data-e2e="caption_container"]').count():
                sinal = "o formulário sumiu"
                break
            p.wait_for_timeout(1000)
        log.info("Depois de Publicar: %s", sinal or "nenhum sinal na página dentro do tempo")
        self.captura("depois_de_publicar")

        # 2) verificação forte na lista de publicações
        prefixo = normalizar(texto)[:40].lower()
        hoje = date.today()
        data_txt = f"{hoje.day} de {MESES[hoje.month - 1]}"
        fim = time.time() + self.cfg["verificacao_forte_s"]
        while True:
            n_depois = self.contar_publicacoes()
            p.wait_for_timeout(2000)
            corpo = normalizar(p.locator("body").inner_text()).lower()
            tem_texto = prefixo[:30] in corpo
            subiu = n_antes is not None and n_depois is not None and n_depois >= n_antes + 1
            log.info("Verificação: publicações %s → %s; descrição na lista: %s; data de hoje (%s): %s",
                     n_antes, n_depois, "sim" if tem_texto else "não", data_txt, "sim" if data_txt in corpo else "não")
            # A descrição do dia na lista + a data de hoje já confirmam. A contagem de publicações
            # nem sempre é lida certo (o número fica em outro elemento), então serve só como reforço.
            if tem_texto and (subiu or data_txt in corpo):
                self.captura("confirmado")
                return {"sinal": sinal, "publicacoes_antes": n_antes, "publicacoes_depois": n_depois}
            if time.time() > fim:
                self.captura("nao_confirmado")
                self.salvar_html("lista_publicacoes")
                raise ErroRobo("Cliquei em Publicar, mas não confirmei o post na lista de publicações. "
                               "Confira no TikTok antes de tentar de novo.")
            p.wait_for_timeout(self.cfg["intervalo_verificacao_s"] * 1000)


def publicar(video: Path, descricao: str, cfg: dict, dry_run: bool = False, privado: bool = False,
             palavras: list[str] | None = None) -> int:
    """Executa o fluxo inteiro. Devolve o código de saída."""
    pasta_log = RAIZ / "logs" / "tiktok" / datetime.now().strftime("%Y-%m-%d_%H%M%S")
    pasta_log.mkdir(parents=True, exist_ok=True)
    arquivo_log = logging.FileHandler(pasta_log / "robo.log", encoding="utf-8")
    arquivo_log.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S"))
    log.addHandler(arquivo_log)
    try:
        modo = "TESTE (sem publicar)" if dry_run else ("PRIVADO (Somente você)" if privado else "PÚBLICO")
        log.info("=== Robô TikTok: %s · modo %s ===", video, modo)
        if not video.exists():
            log.error("Vídeo não encontrado: %s", video)
            return ENTRADA_INVALIDA
        if not descricao.strip():
            log.error("Descrição vazia")
            return ENTRADA_INVALIDA
        if tamanho_utf16(descricao) > 4000:
            log.error("Descrição com %d caracteres; o limite é 4000", tamanho_utf16(descricao))
            return ENTRADA_INVALIDA
        if not humano.legenda_ok(descricao, "tiktok"):
            return ENTRADA_INVALIDA
        hash_video = sha256(video)
        anterior = ja_publicado(hash_video)
        if anterior and not dry_run and not privado:
            log.info("Este vídeo já foi publicado em %s. Nada a fazer.", anterior.get("quando"))
            return OK
        repetida = palavra_ja_publicada(palavras or [])
        if repetida and not privado:
            log.error("A palavra \"%s\" deste quiz já foi publicada antes. Não vou publicar conteúdo repetido.", repetida)
            return ENTRADA_INVALIDA

        perfil = (RAIZ / cfg["perfil_chrome"]).resolve()
        if not perfil.exists():
            log.error("Perfil do Chrome não existe: rode \"Entrar no TikTok.bat\" primeiro.")
            return PRECISA_DE_VOCE

        with sync_playwright() as pw:
            try:
                ctx = pw.chromium.launch_persistent_context(
                    user_data_dir=str(perfil), channel="chrome", headless=False,
                    viewport={"width": cfg["largura_janela"], "height": cfg["altura_janela"]},
                    args=humano.ARGS_CHROME, ignore_default_args=humano.IGNORAR_ARGS_CHROME, locale="pt-BR",
                )
            except ErroPlaywright as e:
                log.error("Não consegui abrir o Chrome do robô. Se a janela do \"Entrar no TikTok\" "
                          "estiver aberta, feche-a e tente de novo. Detalhe: %s", str(e).splitlines()[0][:200])
                return PRECISA_DE_VOCE
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.set_default_timeout(30000)
            robo = Robo(cfg, page, pasta_log, dry_run, privado)
            try:
                n_antes = None if dry_run else robo.contar_publicacoes()
                if n_antes is not None:
                    log.info("Publicações antes: %d", n_antes)
                tentativas = 0
                while True:
                    tentativas += 1
                    robo.open_upload()
                    robo.check_account()
                    robo.upload_file(video)
                    try:
                        robo.wait_upload_done()
                        break
                    except TempoEsgotado as e:
                        log.warning("%s", e)
                        robo.descartar()
                        if tentativas >= 2:
                            raise ErroRobo("O upload travou duas vezes.")
                        log.info("Tentando o upload de novo (uma vez)")
                humano.pausa(page=page)
                robo.fill_caption(descricao)
                humano.pausa(page=page)
                robo.set_options()
                humano.pausa(page=page)
                robo.rotulo_ia()
                humano.pausa(page=page)
                botao = robo.final_checks(descricao)
                humano.pausa(page=page)
                if dry_run:
                    log.info("Modo teste: NÃO cliquei em Publicar. Descartando o rascunho.")
                    robo.descartar()
                    log.info("=== Teste concluído: tudo pronto para publicar ===")
                    return OK
                botao.click()
                log.info("Cliquei em Publicar")
                info = robo.confirm_published(descricao, n_antes)
                gravar_registro(hash_video, {
                    "quando": datetime.now().isoformat(timespec="seconds"), "video": str(video),
                    "privado": privado, "conta": cfg["expected_username"], "palavras": palavras or [], **info,
                })
                log.info("=== Publicado e confirmado ===")
                return OK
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


def carregar_cfg() -> dict:
    return tomllib.loads((PASTA / "config.toml").read_text(encoding="utf-8"))


def configurar_log() -> None:
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8")
        except Exception:
            pass
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S", stream=sys.stdout)


def main(argv=None) -> int:
    configurar_log()
    a = argparse.ArgumentParser(description="Publica um vídeo no TikTok.")
    a.add_argument("--video", required=True)
    a.add_argument("--descricao", required=True, help="Arquivo .txt com a descrição")
    a.add_argument("--dry-run", action="store_true", help="Faz tudo menos publicar, e descarta o rascunho.")
    a.add_argument("--private", action="store_true", help="Publica como \"Somente você\".")
    args = a.parse_args(argv)
    texto = Path(args.descricao).read_text(encoding="utf-8").strip()
    return publicar(Path(args.video).resolve(), texto, carregar_cfg(), args.dry_run, args.private)


if __name__ == "__main__":
    sys.exit(main())
