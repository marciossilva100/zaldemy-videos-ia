"""Aprovação pelo Telegram antes de publicar no TikTok.

Fluxo:
  1. Quando o vídeo do dia fica pronto, o bot manda o vídeo e a descrição com os botões
     ✅ Aprovar, ❌ Rejeitar e 🔄 Gerar outro.
  2. Um processo fica aguardando a resposta (só um por vez, controlado por arquivo de trava).
  3. Aprovado: publica no horário da publicação (ou na hora, se o horário já passou).
     Rejeitado: não publica hoje. Gerar outro: refaz o quiz do dia e manda de novo.
  4. Sem resposta até o horário limite: não publica e avisa.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

import telegram_bot as tg
from tiktok_poster import RAIZ, ja_publicado, log, publicar, sha256

sys.path.insert(0, str(RAIZ / "facebook"))
import facebook_reels as meta  # noqa: E402

sys.path.insert(0, str(RAIZ / "youtube"))
import youtube_shorts as yt  # noqa: E402

NOME_REDE = {"tiktok": "TikTok", "facebook": "Facebook", "instagram": "Instagram", "youtube": "YouTube"}


def redes_pendentes(pasta: Path, h_tiktok: str) -> list[str]:
    """Redes em que o vídeo do dia ainda não foi publicado."""
    faltam = [] if ja_publicado(h_tiktok) else ["tiktok"]
    if meta.ativo():
        for rede in ("facebook", "instagram"):
            v = pasta / f"video_{rede}.mp4"
            if not v.exists() or not meta.ja_publicado(sha256(v)):
                faltam.append(rede)
    if yt.ativo() and not yt.ja_publicado(h_tiktok):  # o YouTube usa o mesmo vídeo do TikTok
        faltam.append("youtube")
    return faltam


def publicar_tudo(video: Path, texto: str, cfg: dict, palavras: list[str]) -> dict[str, int]:
    """TikTok, depois os Reels (Facebook e Instagram, cada um com o seu vídeo) e o YouTube. Devolve {rede: código}."""
    resultado = {"tiktok": publicar(video, texto, cfg, False, False, palavras)}
    if meta.ativo():
        resultado.update(meta.publicar_meta(video.parent, False, palavras))
    if yt.ativo():
        import humano
        humano.intervalo_entre_redes("youtube", False)
        resultado["youtube"] = yt.publicar(video, False, palavras)
    return resultado


def resumo_publicacao(resultado: dict[str, int]) -> str:
    linhas = []
    for rede, codigo in resultado.items():
        if codigo == 0:
            linhas.append(f"✔ {NOME_REDE[rede]}: publicado")
        elif codigo == 2:
            if rede == "youtube":
                linhas.append("✖ YouTube: precisa autorizar o canal (python youtube/youtube_shorts.py --autorizar)")
            else:
                linhas.append(f"✖ {NOME_REDE[rede]}: precisa de login (painel → Entrar no {NOME_REDE[rede] if rede != 'instagram' else 'Facebook'})")
        else:
            linhas.append(f"✖ {NOME_REDE[rede]}: não publicado (código {codigo}, veja o registro)")
    return "\n".join(linhas)

ESTADO = RAIZ / "data" / "aprovacoes.json"
TRAVA = RAIZ / "data" / "aprovacao.lock"
ROTULO = {"aprovado": "✅ Aprovado", "rejeitado": "❌ Rejeitado", "gerar_outro": "🔄 Gerando outro..."}


# ---------------------------------------------------------------- estado e trava
def ler_estado() -> dict:
    if ESTADO.exists():
        try:
            return json.loads(ESTADO.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"offset": None, "dias": {}}


def gravar_estado(estado: dict) -> None:
    ESTADO.parent.mkdir(parents=True, exist_ok=True)
    tmp = ESTADO.with_suffix(".tmp")
    tmp.write_text(json.dumps(estado, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(ESTADO)


def _processo_vivo(pid: int) -> bool:
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    codigo = ctypes.c_ulong()
    k.GetExitCodeProcess(h, ctypes.byref(codigo))
    k.CloseHandle(h)
    return codigo.value == 259  # STILL_ACTIVE


def pegar_trava() -> bool:
    TRAVA.parent.mkdir(parents=True, exist_ok=True)
    if TRAVA.exists():
        try:
            pid = int(TRAVA.read_text().strip() or 0)
        except ValueError:
            pid = 0
        if pid and pid != os.getpid() and _processo_vivo(pid):
            return False
    TRAVA.write_text(str(os.getpid()))
    return True


def soltar_trava() -> None:
    try:
        if TRAVA.exists() and TRAVA.read_text().strip() == str(os.getpid()):
            TRAVA.unlink()
    except OSError:
        pass


# ---------------------------------------------------------------- Telegram
def destinos() -> str:
    redes = ["TikTok"] + (["Facebook", "Instagram"] if meta.ativo() else []) + (["YouTube"] if yt.ativo() else [])
    return ", ".join(redes[:-1]) + " e " + redes[-1] if len(redes) > 1 else redes[0]


def botoes_do_dia(dia: str, h: str) -> dict:
    return tg.teclado([[("✅ Aprovar", f"ap:{dia}:{h}"), ("❌ Rejeitar", f"rj:{dia}:{h}")],
                       [("🔄 Gerar outro", f"go:{dia}:{h}")]])


def mandar_para_aprovacao(estado: dict, dia: str, video: Path, texto: str, palavra: str, h: str,
                          horario: str) -> None:
    data_curta = datetime.strptime(dia, '%Y-%m-%d').strftime('%d/%m')
    # Um vídeo de cada rede, com a descrição que vai em cada uma; os botões vêm numa mensagem no fim.
    envios = [("TikTok", video, texto)]
    if meta.ativo():
        texto_fb, texto_ig = meta.textos_meta(video.parent)
        envios += [("Instagram", video.parent / "video_instagram.mp4", texto_ig),
                   ("Facebook", video.parent / "video_facebook.mp4", texto_fb)]
    if yt.ativo():  # o YouTube usa o mesmo vídeo do TikTok, com título e descrição próprios
        try:
            titulo_yt, descricao_yt, _, _ = yt.montar_textos(video.parent)
            envios.append(("YouTube", video, f"Título: {titulo_yt}\n\n{descricao_yt}"))
        except Exception as e:  # noqa: BLE001 - a aprovação não pode parar por causa disso
            log.warning("Não consegui montar o texto do YouTube para a aprovação: %s", e)
    for nome, arquivo, descricao in envios:
        if not arquivo.exists():
            tg.enviar_texto(f"⚠ Falta o vídeo do {nome} ({arquivo.name}). Gere o conteúdo do dia de novo.")
            continue
        tg.enviar_video(arquivo, f"▶ {nome} · quiz de {data_curta}\n\n{descricao}")
    lingua = "🇪🇸 espanhol" if video.parent.name == "es" else "🇧🇷 português"
    alerta = ""
    try:
        suspeitos = json.loads((video.parent / "pronuncia_suspeita.json").read_text(encoding="utf-8"))
        if suspeitos:
            alerta = ("\n⚠ Ouça com atenção: a conferência automática não confirmou o inglês de: "
                      + ", ".join(suspeitos) + ".")
    except (OSError, ValueError):
        pass
    msg = tg.enviar_texto(f"📅 Quiz de {data_curta} · {lingua} · palavra: {palavra}\n"
                          f"Aprovar publica às {horario} em: {destinos()}.{alerta}",
                          reply_markup=botoes_do_dia(dia, h[:10]))
    estado["dias"][dia] = {"hash": h, "status": "pendente", "message_id": msg["message_id"],
                           "palavra": palavra, "enviado": datetime.now().isoformat(timespec="seconds")}
    gravar_estado(estado)
    log.info("Vídeo de %s enviado ao Telegram para aprovação", dia)


def processar_novidades(estado: dict, espera: int = 25) -> None:
    """Lê mensagens e cliques nos botões e atualiza o estado."""
    try:
        itens = tg.novidades(estado.get("offset"), espera)
    except tg.ErroTelegram as e:
        log.warning("Telegram: %s", e)
        time.sleep(10)
        return
    for u in itens:
        estado["offset"] = u["update_id"] + 1
        msg = u.get("message")
        if msg:
            chat = str(msg.get("chat", {}).get("id", ""))
            texto = (msg.get("text") or "").strip().lower()
            if texto.startswith("/start"):
                if not tg.chat_id():
                    tg.gravar_chat_id(chat)
                    tg.enviar_texto("✔ Conectado! Vou te mandar aqui cada vídeo antes de publicar no TikTok.")
                    log.info("Telegram: chat autorizado gravado")
                elif chat == tg.chat_id():
                    tg.enviar_texto("Já estou conectado com você. 👍")
            continue
        cq = u.get("callback_query")
        if not cq:
            continue
        chat = str((cq.get("message") or {}).get("chat", {}).get("id", ""))
        if chat != tg.chat_id():
            tg.responder_botao(cq["id"], "Sem permissão.")
            continue
        try:
            acao, dia, h8 = cq.get("data", "").split(":")
        except ValueError:
            tg.responder_botao(cq["id"], "Ok")
            continue
        item = estado["dias"].get(dia)
        mid = (cq.get("message") or {}).get("message_id")
        if not item or item["hash"][:10] != h8:
            tg.responder_botao(cq["id"], "Este vídeo foi substituído por outro.")
            tg.trocar_botoes(mid, None)
            continue
        if item["status"] not in ("pendente",):
            tg.responder_botao(cq["id"], f"Já está: {ROTULO.get(item['status'], item['status'])}")
            continue
        novo = {"ap": "aprovado", "rj": "rejeitado", "go": "gerar_outro"}.get(acao)
        if not novo:
            continue
        item["status"] = novo
        item["respondido"] = datetime.now().isoformat(timespec="seconds")
        aviso = {"aprovado": "Aprovado! Vou publicar no horário.", "rejeitado": "Rejeitado. Não vou publicar hoje.",
                 "gerar_outro": "Ok, vou gerar outro quiz e te mandar."}[novo]
        tg.responder_botao(cq["id"], aviso)
        tg.trocar_botoes(mid, tg.teclado([[(ROTULO[novo], "ok:-:-")]]))
        log.info("Telegram: %s respondeu %s", dia, novo)
    gravar_estado(estado)


# ---------------------------------------------------------------- espera
def _hora(dia: date, hhmm: str) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return datetime(dia.year, dia.month, dia.day, h, m)


def regerar(dia: date) -> int:
    python = RAIZ / ".venv" / "Scripts" / "python.exe"
    env = dict(os.environ, ZALDEMY_SEM_AGUARDAR="1", PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    log_dia = RAIZ / "logs" / f"{date.today().isoformat()}.log"
    log_dia.parent.mkdir(exist_ok=True)
    with open(log_dia, "a", encoding="utf-8") as saida:
        saida.write(f"\n# Telegram: gerar outro quiz de {dia.isoformat()}\n")
        saida.flush()
        r = subprocess.run([str(python if python.exists() else sys.executable), str(RAIZ / "main.py"),
                            "--data", dia.isoformat(), "--forcar"], cwd=RAIZ, env=env, stdout=saida,
                           stderr=subprocess.STDOUT)
    return r.returncode


def aguardar_e_publicar(dia: date, cfg: dict, preparar, garantir=None) -> int:
    """Manda o vídeo para aprovação e publica quando aprovado. `preparar()` devolve
    (video, texto, palavras) ou None; `garantir()` gera o vídeo se faltar."""
    if not pegar_trava():
        log.info("Outro processo já está aguardando a aprovação. Nada a fazer.")
        return 0
    try:
        dia_txt = dia.isoformat()
        horario = cfg.get("horario_publicacao", "12:00")
        quando = _hora(dia, horario)
        limite = _hora(dia, cfg.get("aprovacao_limite", "23:00"))
        estado = ler_estado()
        avisou_sem_chat = False
        while True:
            if garantir:
                garantir()
            dados = preparar()
            if not dados:
                tg.enviar_texto(f"✖ Não achei o vídeo de {dia.strftime('%d/%m')} para aprovar. Veja o registro.")
                return 3
            video, texto, palavras = dados
            h = sha256(video)
            if not redes_pendentes(video.parent, h):
                log.info("Este vídeo já foi publicado em todas as redes.")
                return 0
            if not tg.chat_id():
                if not avisou_sem_chat:
                    log.warning("Telegram: falta mandar /start para o bot. Aguardando...")
                    avisou_sem_chat = True
            else:
                item = estado["dias"].get(dia_txt)
                if not item or item.get("hash") != h:
                    mandar_para_aprovacao(estado, dia_txt, video, texto, palavras[0] if palavras else "?", h, horario)
                    item = estado["dias"][dia_txt]
                agora = datetime.now()
                if item["status"] == "aprovado" and agora >= quando:
                    log.info("Aprovado: publicando agora (%s)", destinos())
                    resultado = publicar_tudo(video, texto, cfg, palavras)
                    tg.enviar_texto(f"Quiz \"{palavras[0] if palavras else ''}\":\n" + resumo_publicacao(resultado))
                    return max(resultado.values())
                if item["status"] == "rejeitado":
                    log.info("Rejeitado pelo Telegram: não publico hoje")
                    return 0
                if item["status"] == "gerar_outro":
                    tg.enviar_texto("🔄 Gerando outro quiz... já te mando.")
                    codigo = regerar(dia)
                    if codigo != 0:
                        tg.enviar_texto("✖ A geração do novo quiz falhou. Veja o registro no painel.")
                        item["status"] = "pendente"  # deixa aprovar o anterior, se ainda existir
                        gravar_estado(estado)
                    continue
                if agora > limite:
                    tg.enviar_texto(f"⏰ Não publiquei o vídeo de {dia.strftime('%d/%m')}: "
                                    f"não houve aprovação até {cfg.get('aprovacao_limite', '23:00')}.")
                    if item.get("message_id"):
                        tg.trocar_botoes(item["message_id"], None)
                    return 0
            processar_novidades(estado, espera=25)
    finally:
        soltar_trava()
