"""Painel com botões para usar o sistema sem terminal.

Abra com dois cliques em "Abrir Painel.bat" (ou no atalho "Painel Zaldemy" da Área de Trabalho).
"""
from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from datetime import date, datetime
from pathlib import Path

import tkinter as tk
from tkinter import messagebox, ttk

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))

PYTHON = RAIZ / ".venv" / "Scripts" / "python.exe"
SAIDA = RAIZ / "output"
TESTES = SAIDA / "_testes"
SEM_JANELA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
IDIOMAS = {"pt": "Português", "es": "Espanhol"}

AZUL = "#1E3A8A"
VERDE = "#15803D"
VERMELHO = "#B91C1C"
CINZA = "#475569"


def ler_config() -> dict:
    return json.loads((RAIZ / "config.json").read_text(encoding="utf-8"))


def gravar_idiomas(idiomas: list[str]) -> None:
    """Troca só o campo "idiomas" do config.json (vale também para a geração automática)."""
    caminho = RAIZ / "config.json"
    texto = caminho.read_text(encoding="utf-8")
    lista = ", ".join(f'"{i}"' for i in idiomas)
    novo, n = re.subn(r'("idiomas"\s*:\s*)\[[^\]]*\]', rf"\g<1>[{lista}]", texto, count=1)
    if n:
        caminho.write_text(novo, encoding="utf-8")


def gravar_horario(horario: str) -> None:
    """Troca só o campo "horario" do config.json, mantendo o resto do arquivo como está."""
    caminho = RAIZ / "config.json"
    texto = caminho.read_text(encoding="utf-8")
    novo, n = re.subn(r'("horario"\s*:\s*")[^"]*(")', rf"\g<1>{horario}\g<2>", texto, count=1)
    if n:
        caminho.write_text(novo, encoding="utf-8")


def gravar_provedor_voz(provedor: str) -> bool:
    """Voz principal ("elevenlabs" ou "google"); a outra vira a reserva. Mantém o resto do config.json."""
    reserva = "google" if provedor == "elevenlabs" else "elevenlabs"
    caminho = RAIZ / "config.json"
    texto = caminho.read_text(encoding="utf-8")
    novo, n1 = re.subn(r'("tts"\s*:\s*\{\s*"provedor"\s*:\s*")[^"]*(")', rf"\g<1>{provedor}\g<2>", texto, count=1)
    novo, n2 = re.subn(r'("fallback"\s*:\s*")[^"]*(")', rf"\g<1>{reserva}\g<2>", novo, count=1)
    if n1:
        caminho.write_text(novo, encoding="utf-8")
    return bool(n1)


def gravar_velocidade_voz(velocidade: float) -> bool:
    """Grava a velocidade para as duas vozes: "speed" da ElevenLabs e "speaking_rate" do Google,
    mantendo o resto do config.json como está."""
    caminho = RAIZ / "config.json"
    texto = caminho.read_text(encoding="utf-8")
    novo, n = re.subn(r'("elevenlabs"\s*:\s*\{[^}]*"speed"\s*:\s*)[0-9.]+', rf"\g<1>{velocidade:.2f}", texto, count=1)
    novo, n2 = re.subn(r'("speaking_rate"\s*:\s*)[0-9.]+', rf"\g<1>{velocidade:.2f}", novo, count=1)
    if n or n2:
        caminho.write_text(novo, encoding="utf-8")
    return bool(n and n2)


ROTULOS_VOLUME = {"muito_baixo": "Muito baixo", "baixo": "Baixo", "medio": "Médio"}
NENHUMA, ALTERNAR = "Nenhuma", "Alternar a cada dia"


def nome_musica(arquivo: Path) -> str:
    return arquivo.stem.replace("_", " ").capitalize()


def gravar_musica(arquivo: str | None = None, volume: str | None = None) -> None:
    """Troca "arquivo" e/ou "volume" do bloco "musica" do config.json."""
    caminho = RAIZ / "config.json"
    texto = caminho.read_text(encoding="utf-8")
    if arquivo is not None:
        texto = re.sub(r'("musica"\s*:\s*\{[^}]*?"arquivo"\s*:\s*")[^"]*', lambda m: m.group(1) + arquivo, texto, count=1)
    if volume is not None:
        texto = re.sub(r'("musica"\s*:\s*\{[^}]*?"volume"\s*:\s*")[^"]*', lambda m: m.group(1) + volume, texto, count=1)
    caminho.write_text(texto, encoding="utf-8")


PROMPTS = RAIZ / "prompts"
ABAS_PROMPT = [("instrucoes", "Instruções gerais"), ("idioma_pt", "Português"), ("idioma_es", "Espanhol")]
FRASE_VOZ = {
    "pt": "Oi! Você sabe o que é fabric em inglês? Não é fábrica, é tecido! Procure Zaldemy no Google Play.",
    "es": "¡Hola! ¿Sabes qué es fabric en inglés? No es fábrica, ¡es tela! Busca Zaldemy en Google Play.",
}


CONFIG_TIKTOK = RAIZ / "tiktok" / "config.toml"


def ler_horario_tiktok() -> str:
    m = re.search(r'^\s*horario_publicacao\s*=\s*"([^"]*)"', CONFIG_TIKTOK.read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else "12:00"


def gravar_horario_tiktok(horario: str) -> None:
    texto = CONFIG_TIKTOK.read_text(encoding="utf-8")
    novo, n = re.subn(r'^(\s*horario_publicacao\s*=\s*")[^"]*(")', lambda m: m.group(1) + horario + m.group(2),
                      texto, count=1, flags=re.M)
    if not n:
        novo = texto.rstrip() + f'\nhorario_publicacao = "{horario}"\n'
    CONFIG_TIKTOK.write_text(novo, encoding="utf-8")


def powershell(comando: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", comando],
        capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=SEM_JANELA,
    )


class Painel(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Zaldemy · Banners e vídeos")
        altura = min(1050, self.winfo_screenheight() - 90)
        self.geometry(f"1040x{altura}+{max((self.winfo_screenwidth() - 1040) // 2, 0)}+10")
        self.minsize(900, 500)
        self.configure(bg="#F8FAFC")
        try:
            self.iconbitmap(str(RAIZ / "assets" / "painel.ico"))
        except tk.TclError:
            pass
        self.fila: queue.Queue = queue.Queue()
        self.processo: subprocess.Popen | None = None
        self.miniaturas: list = []  # mantém as imagens vivas (o Tk não guarda referência)
        self.botoes_acao: list[ttk.Button] = []
        self.linhas_execucao: list[str] = []

        self._estilos()
        self._montar()
        self.after(100, self._ler_fila)
        self.after(200, self.verificar_requisitos)
        self.after(300, self.atualizar_agendamento)
        self.after(350, self.verificar_conexao)
        self.after(150, lambda: self.canvas.yview_moveto(0))
        self.mostrar_resultado(self._ultima_pasta_real(), "Último conteúdo gerado")

    # ------------------------------------------------------------------ layout
    def _estilos(self):
        st = ttk.Style(self)
        try:
            st.theme_use("vista")
        except tk.TclError:
            pass
        st.configure(".", font=("Segoe UI", 10))
        st.configure("Titulo.TLabel", font=("Segoe UI", 18, "bold"), foreground=AZUL, background="#F8FAFC")
        st.configure("Sub.TLabel", font=("Segoe UI", 9), foreground=CINZA)
        st.configure("Grande.TButton", font=("Segoe UI", 11, "bold"), padding=(12, 10))
        st.configure("TLabelframe.Label", font=("Segoe UI", 10, "bold"), foreground=AZUL)

    def _area_com_rolagem(self) -> ttk.Frame:
        """Conteúdo dentro de um Canvas com barra de rolagem (a janela pode ser menor que o painel)."""
        self.canvas = tk.Canvas(self, highlightthickness=0, bg="#F8FAFC")
        barra = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        corpo = ttk.Frame(self.canvas)
        janela = self.canvas.create_window((0, 0), window=corpo, anchor="nw")
        corpo.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(janela, width=e.width))

        def rolar(e):
            # o registro (caixa de texto) rola sozinho; o resto rola o painel
            if isinstance(e.widget, tk.Text):
                return
            try:
                if str(e.widget).startswith(str(self.canvas)) or e.widget is self:
                    self.canvas.yview_scroll(int(-e.delta / 120), "units")
            except tk.TclError:
                pass

        self.bind_all("<MouseWheel>", rolar, add="+")
        return corpo

    def _montar(self):
        base = self._area_com_rolagem()
        topo = ttk.Frame(base, padding=(16, 12, 16, 4))
        topo.pack(fill="x")
        ttk.Label(topo, text="Zaldemy · Banners e vídeos", style="Titulo.TLabel").pack(side="left")
        self.lbl_requisitos = ttk.Frame(topo)
        self.lbl_requisitos.pack(side="right")

        # Opções
        op = ttk.LabelFrame(base, text="Opções", padding=10)
        op.pack(fill="x", padx=16, pady=6)
        cfg = ler_config()
        l1 = ttk.Frame(op)
        l1.pack(fill="x")
        ttk.Label(l1, text="Data:").pack(side="left")
        self.var_data = tk.StringVar(value=date.today().isoformat())
        ttk.Entry(l1, textvariable=self.var_data, width=12).pack(side="left", padx=(4, 4))
        ttk.Button(l1, text="Hoje", command=lambda: self.var_data.set(date.today().isoformat())).pack(side="left")
        ttk.Button(l1, text="🗑 Excluir o conteúdo deste dia", command=self.excluir_dia).pack(side="left", padx=(6, 0))
        ttk.Label(l1, text="      Gerar em:").pack(side="left")
        idiomas_cfg = cfg.get("idiomas", ["pt"]) or ["pt"]
        self.var_pt = tk.BooleanVar(value="pt" in idiomas_cfg)
        self.var_es = tk.BooleanVar(value="es" in idiomas_cfg)
        ttk.Checkbutton(l1, text="Português", variable=self.var_pt,
                        command=lambda: self.salvar_idiomas(self.var_pt)).pack(side="left", padx=(6, 0))
        ttk.Checkbutton(l1, text="Espanhol", variable=self.var_es,
                        command=lambda: self.salvar_idiomas(self.var_es)).pack(side="left", padx=6)
        self.lbl_es = ttk.Label(l1, text="", style="Sub.TLabel")
        self.lbl_es.pack(side="left")

        l2 = ttk.Frame(op)
        l2.pack(fill="x", pady=(8, 0))
        ttk.Label(l2, text="Voz:").pack(side="left")
        self.var_provedor = tk.StringVar(
            value="ElevenLabs" if ler_config()["tts"].get("provedor") == "elevenlabs" else "Google")
        combo_voz = ttk.Combobox(l2, textvariable=self.var_provedor, values=["ElevenLabs", "Google"],
                                 state="readonly", width=11)
        combo_voz.pack(side="left", padx=(6, 0))
        combo_voz.bind("<<ComboboxSelected>>", lambda _e: self.trocar_provedor())
        self.lbl_qual_voz = ttk.Label(l2, text=self._texto_voz(), style="Sub.TLabel")
        self.lbl_qual_voz.pack(side="left", padx=(6, 0))
        ttk.Label(l2, text="Velocidade:").pack(side="left", padx=(12, 0))
        vel_atual = ler_config()["tts"].get("elevenlabs", {}).get("speed", 1.0)
        self.var_vel_voz = tk.StringVar(value=f"{vel_atual:.2f}")
        ttk.Spinbox(l2, from_=0.70, to=1.20, increment=0.05, format="%.2f", width=5,
                    textvariable=self.var_vel_voz, state="readonly").pack(side="left", padx=(4, 0))
        self.btn_ouvir = ttk.Button(l2, text="🔊 Ouvir a voz", command=self.ouvir_voz)
        self.btn_ouvir.pack(side="left", padx=8)
        ttk.Button(l2, text="💾 Usar esta velocidade", command=self.salvar_velocidade).pack(side="left")
        self.lbl_voz = ttk.Label(l2, text="", style="Sub.TLabel")
        self.lbl_voz.pack(side="left")
        ttk.Button(l2, text="✏ Editar o prompt", command=self.editar_prompt).pack(side="right")

        l4 = ttk.Frame(op)
        l4.pack(fill="x", pady=(8, 0))
        ttk.Label(l4, text="Música de fundo:").pack(side="left")
        self.var_musica = tk.StringVar()
        self.cb_musica = ttk.Combobox(l4, textvariable=self.var_musica, state="readonly", width=24)
        self.cb_musica.pack(side="left", padx=(6, 0))
        self.cb_musica.bind("<<ComboboxSelected>>", lambda e: self.salvar_musica())
        ttk.Label(l4, text="  Volume:").pack(side="left")
        self.var_vol = tk.StringVar()
        self.cb_vol = ttk.Combobox(l4, textvariable=self.var_vol, state="readonly", width=12,
                                   values=list(ROTULOS_VOLUME.values()))
        self.cb_vol.pack(side="left", padx=(6, 0))
        self.cb_vol.bind("<<ComboboxSelected>>", lambda e: self.salvar_musica())
        self.btn_ouvir_musica = ttk.Button(l4, text="🔊 Ouvir com a voz", command=self.ouvir_musica)
        self.btn_ouvir_musica.pack(side="left", padx=8)
        ttk.Button(l4, text="📁 Pasta das músicas", command=self.abrir_pasta_musicas).pack(side="left")
        self.lbl_musica = ttk.Label(l4, text="", style="Sub.TLabel")
        self.lbl_musica.pack(side="left", padx=6)
        self._preencher_musicas()

        l3 = ttk.Frame(op)
        l3.pack(fill="x", pady=(8, 0))
        ttk.Label(l3, text="Pedido extra (opcional, só para o próximo quiz):").pack(side="left")
        self.var_pedido = tk.StringVar()
        ttk.Entry(l3, textvariable=self.var_pedido).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(l3, text="Limpar", command=lambda: self.var_pedido.set("")).pack(side="left")

        # Ações
        ac = ttk.LabelFrame(base, text="Gerar", padding=10)
        ac.pack(fill="x", padx=16, pady=6)
        acoes = [
            ("▶  Gerar o conteúdo do dia", "Quiz novo pelo Claude + voz real.\nÉ o mesmo que roda sozinho todo dia.", self.gerar_dia),
            ("Teste rápido (sem som)", "Só confere banners e vídeo, SEM narração.\nNão gasta nada.", self.teste_rapido),
            ("🔊 Teste com voz real", "Exemplo pronto COM narração do Google.\nUse este para ouvir a voz.", self.teste_voz),
        ]
        for i, (texto, desc, cmd) in enumerate(acoes):
            col = ttk.Frame(ac)
            col.grid(row=0, column=i, sticky="nsew", padx=6)
            ac.columnconfigure(i, weight=1)
            b = ttk.Button(col, text=texto, style="Grande.TButton", command=cmd)
            b.pack(fill="x")
            self.botoes_acao.append(b)
            ttk.Label(col, text=desc, style="Sub.TLabel", justify="center").pack(pady=(4, 0))
        self.lbl_status = tk.Label(ac, text="", font=("Segoe UI", 11, "bold"), bg=self.cget("bg"))
        self.lbl_status.grid(row=1, column=0, columnspan=3, pady=(8, 0))
        self.barra = ttk.Progressbar(ac, mode="indeterminate")
        self.barra.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(4, 0))
        self.barra.grid_remove()

        # Resultado
        self.frame_res = ttk.LabelFrame(base, text="Resultado", padding=10)
        self.frame_res.pack(fill="x", padx=16, pady=6)

        # TikTok
        tt = ttk.LabelFrame(base, text="Contas do robô", padding=10)
        tt.pack(fill="x", padx=16, pady=6)
        l1 = ttk.Frame(tt)
        l1.pack(fill="x")
        self.lbl_conexao = tk.Label(l1, text="Verificando a conexão...", font=("Segoe UI", 10, "bold"),
                                    fg=CINZA, bg=self.cget("bg"))
        self.lbl_conexao.pack(side="left")
        self.btn_entrar = ttk.Button(l1, text="Entrar no TikTok (código QR)", command=self.entrar_tiktok)
        self.btn_entrar.pack(side="left", padx=10)
        self.lbl_entrar = tk.Label(l1, text="", font=("Segoe UI", 9, "bold"), bg=self.cget("bg"))
        self.lbl_entrar.pack(side="left")
        l2 = ttk.Frame(tt)
        l2.pack(fill="x", pady=(6, 0))
        self.lbl_conexao_fb = tk.Label(l2, text="Verificando a conexão...", font=("Segoe UI", 10, "bold"),
                                       fg=CINZA, bg=self.cget("bg"))
        self.lbl_conexao_fb.pack(side="left")
        self.btn_entrar_fb = ttk.Button(l2, text="Entrar no Facebook", command=self.entrar_facebook)
        self.btn_entrar_fb.pack(side="left", padx=10)
        self.lbl_entrar_fb = tk.Label(l2, text="", font=("Segoe UI", 9, "bold"), bg=self.cget("bg"))
        self.lbl_entrar_fb.pack(side="left")

        # Automático
        ag = ttk.LabelFrame(base, text="Automático (todo dia, sem você fazer nada)", padding=10)
        ag.pack(fill="x", padx=16, pady=6)
        ag.columnconfigure(3, weight=1)
        ttk.Label(ag, text="1. Gerar o conteúdo às").grid(row=0, column=0, sticky="w")
        self.var_horario = tk.StringVar(value=ler_config().get("horario", "06:00"))
        self._campo_horario(ag, self.var_horario).grid(row=0, column=1, padx=6, sticky="w")
        self.lbl_agenda = ttk.Label(ag, text="Verificando...", style="Sub.TLabel")
        self.lbl_agenda.grid(row=0, column=3, sticky="w", padx=(12, 0))
        self.var_publicar_auto = tk.BooleanVar(value=True)
        ttk.Checkbutton(ag, text="2. Publicar (TikTok, Facebook, Instagram e YouTube) às", variable=self.var_publicar_auto).grid(
            row=1, column=0, sticky="w", pady=(6, 0))
        self.var_horario_tt = tk.StringVar(value=ler_horario_tiktok())
        self._campo_horario(ag, self.var_horario_tt).grid(row=1, column=1, padx=6, sticky="w", pady=(6, 0))
        self.lbl_agenda_tt = ttk.Label(ag, text="Verificando...", style="Sub.TLabel")
        self.lbl_agenda_tt.grid(row=1, column=3, sticky="w", padx=(12, 0), pady=(6, 0))
        botoes_ag = ttk.Frame(ag)
        botoes_ag.grid(row=2, column=0, columnspan=4, sticky="w", pady=(8, 0))
        self.btn_salvar_auto = ttk.Button(botoes_ag, text="✔ Salvar e ligar", command=self.ligar_automatico)
        self.btn_salvar_auto.pack(side="left")
        ttk.Button(botoes_ag, text="Desligar tudo", command=self.desligar_automatico).pack(side="left", padx=6)
        self.lbl_auto = tk.Label(botoes_ag, text="", font=("Segoe UI", 9, "bold"), bg=self.cget("bg"))
        self.lbl_auto.pack(side="left", padx=8)

        # Registro
        rg = ttk.LabelFrame(base, text="Registro", padding=(10, 6))
        rg.pack(fill="both", expand=True, padx=16, pady=(6, 12))
        self.txt = tk.Text(rg, height=10, wrap="word", font=("Consolas", 9), bg="#0F172A", fg="#E2E8F0",
                           insertbackground="#E2E8F0", relief="flat")
        sb = ttk.Scrollbar(rg, command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set, state="disabled")
        self.txt.tag_configure("erro", foreground="#FCA5A5")
        self.txt.tag_configure("aviso", foreground="#FDE68A")
        self.txt.tag_configure("ok", foreground="#86EFAC")
        sb.pack(side="right", fill="y")
        self.txt.pack(fill="both", expand=True)

    def excluir_dia(self):
        """Apaga banners, vídeo e o registro do dia no histórico, para gerar outro quiz no lugar."""
        data = self._data()
        if not data or self.processo:
            return
        pasta = SAIDA / data
        from zaldemy.historico import Historico
        h = Historico()
        tem_registro = any(e.get("data") == data for lista in h.dados.values() for e in lista)
        if not pasta.exists() and not tem_registro:
            messagebox.showinfo("Excluir", f"Não há conteúdo de {data} para excluir.")
            return
        if not messagebox.askyesno("Excluir o conteúdo do dia",
                                   f"Apagar os banners, o vídeo e o registro de {data}?\n\n"
                                   "Depois é só clicar em \"Gerar o conteúdo do dia\" para criar outro.\n"
                                   "Palavras que já foram publicadas no TikTok continuam proibidas."):
            return
        import shutil
        shutil.rmtree(pasta, ignore_errors=True)
        apagados = h.excluir_dia(data)
        self._escrever(f"Conteúdo de {data} excluído (pasta e {apagados} registro(s) do histórico).\n", "ok")
        self.lbl_status.configure(text=f"Conteúdo de {data} excluído. Pode gerar outro.", fg=VERDE)
        self.mostrar_resultado(self._ultima_pasta_real(), "Último conteúdo gerado")

    def salvar_idiomas(self, mexida: tk.BooleanVar):
        if not self.var_pt.get() and not self.var_es.get():
            mexida.set(True)  # pelo menos um idioma
            self.lbl_es.configure(text="Escolha pelo menos um idioma.")
            self.after(4000, lambda: self.lbl_es.configure(text=""))
            return
        gravar_idiomas(self._idiomas())
        texto = "(salvo: vale também para o automático)"
        self.lbl_es.configure(text=texto)
        self.after(4000, lambda: self.lbl_es.configure(text=""))

    def _texto_voz(self) -> str:
        """Situação da voz: reserva e, se for o caso, a pausa da ElevenLabs por falta de cota."""
        from zaldemy.tts import elevenlabs_pausada
        t = ler_config()["tts"]
        pausa = elevenlabs_pausada()
        if pausa:
            ate = datetime.fromisoformat(pausa["ate"]).strftime("%d/%m %H:%M")
            if t.get("provedor") == "elevenlabs":
                return f"⏸ ElevenLabs sem cota até {ate}: usando Google"
            return f"(ElevenLabs sem cota até {ate})"
        reserva = t.get("fallback") or ""
        return f"reserva: {'Google' if reserva == 'google' else 'ElevenLabs'}" if reserva else ""

    def trocar_provedor(self):
        provedor = "elevenlabs" if self.var_provedor.get() == "ElevenLabs" else "google"
        if gravar_provedor_voz(provedor):
            self.lbl_qual_voz.configure(text=self._texto_voz())
            messagebox.showinfo("Voz", f"Salvo: a voz agora é {self.var_provedor.get()}.\n\n"
                                "Vale a partir do próximo conteúdo gerado (também no automático).")
        else:
            messagebox.showerror("Voz", "Não consegui salvar a voz no config.json.")

    def _velocidade_escolhida(self) -> float:
        try:
            return min(1.2, max(0.7, float(self.var_vel_voz.get().replace(",", "."))))
        except ValueError:
            return ler_config()["tts"].get("elevenlabs", {}).get("speed", 1.0)

    def salvar_velocidade(self):
        vel = self._velocidade_escolhida()
        if gravar_velocidade_voz(vel):
            messagebox.showinfo("Velocidade da voz", f"Salvo: velocidade {vel:.2f}.\n\n"
                                "Vale a partir do próximo conteúdo gerado.")
        else:
            messagebox.showerror("Velocidade da voz", "Não achei a velocidade da ElevenLabs e/ou do Google no config.json.")

    def _amostra_local(self, ref: Path, velocidade: float) -> tuple[str, Path]:
        """Teste de velocidade SEM chamar a ElevenLabs: acelera/desacelera (sem mudar o tom) uma
        narração real dela, guardada em assets/voz_teste. É uma aproximação do resultado."""
        from zaldemy.video import caminho_ffmpeg
        info = RAIZ / "assets" / "voz_teste" / "referencia_elevenlabs.json"
        base = json.loads(info.read_text(encoding="utf-8")).get("speed", 1.0) if info.exists() else 1.0
        fator = velocidade / base
        saida = SAIDA / "_amostras_voz" / "painel" / f"teste_velocidade_{velocidade:.2f}.wav"
        saida.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run([caminho_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-i", str(ref),
                            "-af", f"atempo={fator:.4f}", str(saida)],
                           capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip()[-300:] or "ffmpeg falhou")
        return "ElevenLabs (amostra guardada, sem gastar crédito)", saida

    def _amostra_voz(self, cfg: dict, idioma: str = "pt") -> tuple[str, Path]:
        """Frase de exemplo com a voz em uso (gera só na primeira vez). Se a ElevenLabs falhar, usa a reserva."""
        import hashlib
        import truststore
        truststore.inject_into_ssl()
        from zaldemy.config import carregar_env
        from zaldemy.tts import ErroTTS, criar_tts, descricao_voz
        carregar_env()
        pasta = SAIDA / "_amostras_voz" / "painel"
        pasta.mkdir(parents=True, exist_ok=True)
        t = cfg["tts"]
        ordem = [t.get("provedor", "google")]
        if t.get("fallback") and t["fallback"] not in ordem:
            ordem.append(t["fallback"])
        erros = []
        for provedor in ordem:
            c = json.loads(json.dumps(cfg))
            c["tts"]["provedor"] = provedor
            nome = descricao_voz(c, idioma)
            assinatura = json.dumps([c["tts"].get("elevenlabs"), t.get("speaking_rate"), t.get("pronuncia"),
                                     FRASE_VOZ[idioma]], sort_keys=True)
            wav = pasta / f"{nome}_{hashlib.md5(assinatura.encode()).hexdigest()[:8]}.wav"
            if wav.exists():
                return nome, wav
            try:
                criar_tts(c, provedor).sintetizar(FRASE_VOZ[idioma], idioma, wav)
                return nome, wav
            except ErroTTS as e:
                wav.unlink(missing_ok=True)
                erros.append(f"{provedor}: {e}")
        raise ErroTTS("\n\n".join(erros))

    def ouvir_voz(self):
        """Gera (uma vez) e toca uma frase curta com a voz escolhida."""
        cfg = ler_config()
        vel = self._velocidade_escolhida()
        cfg["tts"].setdefault("elevenlabs", {})["speed"] = vel
        cfg["tts"]["speaking_rate"] = vel  # mesma velocidade para a voz do Google
        self.btn_ouvir.state(["disabled"])
        self.lbl_voz.configure(text=f"Preparando a voz (velocidade {vel:.2f})...")

        def trabalho():
            nome = "voz"
            try:
                ref = RAIZ / "assets" / "voz_teste" / "referencia_elevenlabs.wav"
                if cfg["tts"].get("provedor") == "elevenlabs" and ref.exists():
                    nome, wav = self._amostra_local(ref, vel)
                else:
                    nome, wav = self._amostra_voz(cfg)
                self.fila.put(("voz", (True, nome, wav)))
            except Exception as e:
                self.fila.put(("voz", (False, nome, str(e))))

        threading.Thread(target=trabalho, daemon=True).start()

    # ------------------------------------------------------------------ música
    def _preencher_musicas(self):
        from zaldemy.video import listar_musicas
        self.mapa_musicas = {NENHUMA: "", ALTERNAR: "alternar"}
        for arq in listar_musicas():
            self.mapa_musicas[nome_musica(arq)] = arq.name
        self.cb_musica.configure(values=list(self.mapa_musicas))
        m = ler_config().get("musica", {})
        atual = (m.get("arquivo") or "").strip()
        rotulo = next((r for r, a in self.mapa_musicas.items() if a.lower() == atual.lower()), None)
        self.var_musica.set(rotulo or (NENHUMA if not atual else atual))
        self.var_vol.set(ROTULOS_VOLUME.get(m.get("volume", "baixo"), "Baixo"))

    def salvar_musica(self):
        arquivo = self.mapa_musicas.get(self.var_musica.get(), "")
        volume = next(k for k, v in ROTULOS_VOLUME.items() if v == self.var_vol.get())
        gravar_musica(arquivo, volume)
        self.lbl_musica.configure(text="(salvo: vale também para o automático)")
        self.after(4000, lambda: self.lbl_musica.configure(text=""))

    def abrir_pasta_musicas(self):
        from zaldemy.video import PASTA_MUSICA
        PASTA_MUSICA.mkdir(parents=True, exist_ok=True)
        os.startfile(PASTA_MUSICA)
        messagebox.showinfo("Músicas", "Pode colocar nesta pasta suas próprias músicas (mp3, wav, m4a...).\n"
                                       "Use só músicas livres de direitos autorais.\n\n"
                                       "Depois feche e abra o painel para elas aparecerem na lista.")

    def ouvir_musica(self):
        """Toca a frase de exemplo com a música escolhida por baixo, no volume escolhido, como fica no vídeo."""
        from datetime import date as _date
        from zaldemy.video import escolher_musica
        cfg = ler_config()
        cfg.setdefault("musica", {})["arquivo"] = self.mapa_musicas.get(self.var_musica.get(), "")
        cfg["musica"]["volume"] = next(k for k, v in ROTULOS_VOLUME.items() if v == self.var_vol.get())
        musica = escolher_musica(cfg, _date.today())
        if not musica:
            messagebox.showinfo("Música", "Escolha uma música na lista para ouvir.")
            return
        self.btn_ouvir_musica.state(["disabled"])
        self.lbl_musica.configure(text=f"Preparando {nome_musica(musica)}...")

        def trabalho():
            try:
                from zaldemy.tts import duracao_wav
                from zaldemy.video import caminho_ffmpeg, filtro_musica
                _, voz = self._amostra_voz(cfg)
                dv = duracao_wav(voz)
                total = 1.0 + dv + 2.5
                saida = SAIDA / "_amostras_voz" / "painel" / "previa_musica.wav"
                filtros = ";".join([
                    f"[0:a]aresample=48000,aformat=channel_layouts=stereo,adelay=1000:all=1,apad,atrim=0:{total:.3f}[voz]",
                    filtro_musica("1:a", "mus", total, [(1.0, dv)], cfg),
                    "[voz][mus]amix=inputs=2:normalize=0:duration=first[a]",
                ])
                r = subprocess.run([caminho_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
                                    "-i", str(voz), "-stream_loop", "-1", "-i", str(musica),
                                    "-filter_complex", filtros, "-map", "[a]", "-t", f"{total:.3f}",
                                    "-c:a", "pcm_s16le", str(saida)],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace",
                                   creationflags=SEM_JANELA)
                if r.returncode != 0:
                    raise RuntimeError(r.stderr.strip()[-400:])
                self.fila.put(("musica", (True, nome_musica(musica), saida)))
            except Exception as e:
                self.fila.put(("musica", (False, "", str(e))))

        threading.Thread(target=trabalho, daemon=True).start()

    def _musica_pronta(self, ok: bool, nome: str, dado):
        self.btn_ouvir_musica.state(["!disabled"])
        if ok:
            import winsound
            self.lbl_musica.configure(text=f"Tocando: {nome} + voz")
            winsound.PlaySound(str(dado), winsound.SND_FILENAME | winsound.SND_ASYNC)
            self.after(9000, lambda: self.lbl_musica.configure(text=""))
        else:
            self.lbl_musica.configure(text="")
            messagebox.showerror("Música", f"Não consegui preparar a prévia:\n{dado}")

    def _voz_pronta(self, ok: bool, nome: str, dado):
        self.btn_ouvir.state(["!disabled"])
        if ok:
            import winsound
            self.lbl_voz.configure(text=f"Tocando: {nome} · velocidade {self._velocidade_escolhida():.2f}")
            winsound.PlaySound(str(dado), winsound.SND_FILENAME | winsound.SND_ASYNC)
            self.after(15000, lambda: self.lbl_voz.configure(text=""))
        else:
            self.lbl_voz.configure(text="")
            messagebox.showerror("Voz", f"Não consegui gerar a amostra de voz:\n{dado}")

    # ------------------------------------------------------------------ prompt
    def editar_prompt(self):
        if getattr(self, "janela_prompt", None) and self.janela_prompt.winfo_exists():
            self.janela_prompt.lift()
            return
        jan = tk.Toplevel(self)
        self.janela_prompt = jan
        jan.title("Editar o prompt do quiz")
        jan.geometry("900x700")
        try:
            jan.iconbitmap(str(RAIZ / "assets" / "painel.ico"))
        except tk.TclError:
            pass
        ttk.Label(jan, padding=(12, 10, 12, 4), wraplength=860, justify="left", text=(
            "Este é o texto que o Claude recebe para criar o quiz. Mude à vontade e clique em Salvar: "
            "vale para o próximo quiz (no painel e no automático).\n"
            "O sistema acrescenta sozinho as regras técnicas (letra certa, tamanhos máximos, palavras já usadas "
            "e o formato JSON); essas não ficam aqui para não quebrar a geração. Use \"Ver prompt completo\" para ver tudo junto."
        )).pack(fill="x")
        abas = ttk.Notebook(jan)
        abas.pack(fill="both", expand=True, padx=12, pady=6)
        textos = {}
        for nome, rot in ABAS_PROMPT:
            f = ttk.Frame(abas)
            abas.add(f, text=rot)
            t = tk.Text(f, wrap="word", font=("Segoe UI", 10), undo=True, padx=8, pady=8)
            sb = ttk.Scrollbar(f, command=t.yview)
            t.configure(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
            t.pack(fill="both", expand=True)
            arq = PROMPTS / f"{nome}.txt"
            if not arq.exists():
                arq = PROMPTS / "padrao" / f"{nome}.txt"
            t.insert("1.0", arq.read_text(encoding="utf-8") if arq.exists() else "")
            t.edit_modified(False)
            textos[nome] = t

        def aba_atual() -> str:
            return ABAS_PROMPT[abas.index(abas.select())][0]

        def salvar(avisar=True):
            for nome, t in textos.items():
                (PROMPTS / f"{nome}.txt").write_text(t.get("1.0", "end-1c").rstrip() + "\n", encoding="utf-8")
                t.edit_modified(False)
            if avisar:
                status.configure(text=f"✔ Salvo às {datetime.now():%H:%M:%S}", foreground=VERDE)

        def restaurar():
            nome = aba_atual()
            rot = dict(ABAS_PROMPT)[nome]
            padrao = PROMPTS / "padrao" / f"{nome}.txt"
            if not padrao.exists():
                return
            if messagebox.askyesno("Restaurar", f"Voltar a aba \"{rot}\" para o texto original?\n"
                                                 "(Só muda depois de clicar em Salvar.)", parent=jan):
                t = textos[nome]
                t.delete("1.0", "end")
                t.insert("1.0", padrao.read_text(encoding="utf-8"))
                status.configure(text="Texto original colocado. Clique em Salvar para usar.", foreground=AZUL)

        def ver_completo():
            salvar(avisar=False)
            try:
                from zaldemy.conteudo import escolher_correta, escolher_visual, montar_prompt
                from zaldemy.historico import Historico
                idioma = "es" if aba_atual() == "idioma_es" else "pt"
                dia = date.fromisoformat(self._data() or date.today().isoformat())
                h = Historico()
                cfg = ler_config()
                texto = montar_prompt(cfg, idioma, dia, h.palavras_usadas(idioma, excluir_data=dia.isoformat()),
                                      h.cenarios_recentes(idioma, 10, excluir_data=dia.isoformat()),
                                      escolher_visual(h, idioma, dia), escolher_correta(dia, idioma),
                                      self.var_pedido.get())
            except Exception as e:
                messagebox.showerror("Prompt", f"Não consegui montar o prompt:\n{e}", parent=jan)
                return
            v = tk.Toplevel(jan)
            v.title(f"Prompt completo ({IDIOMAS[idioma]}) que vai para o Claude")
            v.geometry("860x680")
            t = tk.Text(v, wrap="word", font=("Consolas", 9), padx=8, pady=8)
            sb = ttk.Scrollbar(v, command=t.yview)
            t.configure(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
            t.pack(fill="both", expand=True)
            t.insert("1.0", texto)
            t.configure(state="disabled")
            status.configure(text="✔ Salvo", foreground=VERDE)

        def fechar():
            if any(t.edit_modified() for t in textos.values()):
                r = messagebox.askyesnocancel("Fechar", "Salvar as mudanças antes de fechar?", parent=jan)
                if r is None:
                    return
                if r:
                    salvar(avisar=False)
            jan.destroy()

        rod = ttk.Frame(jan, padding=(12, 4, 12, 12))
        rod.pack(fill="x")
        ttk.Button(rod, text="💾 Salvar", command=salvar).pack(side="left")
        ttk.Button(rod, text="Restaurar padrão desta aba", command=restaurar).pack(side="left", padx=6)
        ttk.Button(rod, text="Ver prompt completo", command=ver_completo).pack(side="left")
        ttk.Button(rod, text="Fechar", command=fechar).pack(side="right")
        status = ttk.Label(rod, text="", style="Sub.TLabel")
        status.pack(side="left", padx=12)
        jan.protocol("WM_DELETE_WINDOW", fechar)
        jan.bind("<Control-s>", lambda e: salvar())

    # ------------------------------------------------------------------ requisitos
    def verificar_requisitos(self):
        for w in self.lbl_requisitos.winfo_children():
            w.destroy()
        try:
            from dotenv import dotenv_values
            env = dotenv_values(RAIZ / ".env") if (RAIZ / ".env").exists() else {}
        except Exception:
            env = {}
        tem_eleven = bool((env.get("ELEVENLABS_API_KEYS") or env.get("ELEVENLABS_API_KEY") or "").strip())
        tem_google = bool((env.get("GOOGLE_TTS_API_KEY") or "").strip() or (env.get("GOOGLE_APPLICATION_CREDENTIALS") or "").strip())
        try:
            from zaldemy.conteudo import _caminho_claude
            _caminho_claude(ler_config())
            tem_claude = True
        except Exception:
            tem_claude = False
        itens = [("Voz ElevenLabs", tem_eleven, lambda: os.startfile(RAIZ / ".env")),
                 ("Voz reserva (Google)", tem_google, lambda: os.startfile(RAIZ / ".env")),
                 ("Claude Code", tem_claude, lambda: messagebox.showinfo(
                     "Claude Code", "Instale o Claude Code e rode \"claude\" uma vez para fazer login.\n"
                                    "Veja o passo 1.3 do LEIA-ME."))]
        for nome, ok, acao in itens:
            cor, simb = (VERDE, "✔") if ok else (VERMELHO, "✖")
            lbl = tk.Label(self.lbl_requisitos, text=f"{simb} {nome}", fg=cor, bg="#F8FAFC",
                           font=("Segoe UI", 10, "bold"), cursor="" if ok else "hand2")
            lbl.pack(side="left", padx=8)
            if not ok:
                lbl.bind("<Button-1>", lambda e, a=acao: a())

    # ------------------------------------------------------------------ ações
    def _data(self) -> str | None:
        txt = self.var_data.get().strip()
        try:
            return date.fromisoformat(txt).isoformat()
        except ValueError:
            messagebox.showerror("Data inválida", "Use o formato AAAA-MM-DD, por exemplo 2026-12-08.")
            return None

    def _idiomas(self) -> list[str] | None:
        sel = [i for i, v in (("pt", self.var_pt), ("es", self.var_es)) if v.get()]
        if not sel:
            messagebox.showwarning("Idioma", "Marque Português, Espanhol ou os dois.")
            return None
        return sel

    def gerar_dia(self):
        data, idiomas = self._data(), self._idiomas()
        if not data or not idiomas:
            return
        args = ["--data", data, "--idiomas", ",".join(idiomas)]
        existentes = [IDIOMAS[i] for i in idiomas if (SAIDA / data / i).exists()]
        if existentes:
            if not messagebox.askyesno(
                "Já existe", f"Já existe conteúdo de {data} em: {', '.join(existentes)}.\n\n"
                             "Gerar um quiz novo no lugar dele?"):
                return
            args.append("--forcar")
        pedido = self.var_pedido.get().strip()
        if pedido:
            args += ["--pedido", pedido]
        self.executar(args, SAIDA / data, f"Conteúdo de {data}", idiomas)

    def teste_rapido(self):
        idiomas = self._idiomas()
        if idiomas:
            self._teste(idiomas, voz_teste=True)

    def teste_voz(self):
        idiomas = self._idiomas()
        if idiomas:
            self._teste(idiomas, voz_teste=False)

    def _teste(self, idiomas, voz_teste: bool):
        data = date.today().isoformat()
        args = ["--conteudo", "exemplos/fabric_{idioma}.json", "--idiomas", ",".join(idiomas),
                "--data", data, "--forcar", "--teste"]
        if voz_teste:
            args.append("--voz-teste")
        rotulo = "Teste rápido (sem som)" if voz_teste else "Teste com voz real"
        if self.processo:
            return
        import shutil
        shutil.rmtree(TESTES / data, ignore_errors=True)  # não deixa sobrar idioma de teste antigo
        self.executar(args, TESTES / data, rotulo, idiomas)

    # ------------------------------------------------------------------ execução
    def verificar_conexao(self):
        def checar():
            from importlib import util
            spec = util.spec_from_file_location("sessao", RAIZ / "tiktok" / "sessao.py")
            mod = util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            self.fila.put(("conexao", mod.conectado(RAIZ / "tiktok" / "perfil_chrome")))
            self.fila.put(("conexao_fb", mod.conectado(RAIZ / "tiktok" / "perfil_chrome", "facebook")))

        threading.Thread(target=checar, daemon=True).start()

    def _mostrar_conexao(self, ok: bool):
        self.tiktok_conectado = ok
        if ok:
            self.lbl_conexao.configure(text="✔ Robô conectado ao TikTok", fg=VERDE)
            self.btn_entrar.configure(text="Entrar de novo")
        else:
            self.lbl_conexao.configure(text="✖ Robô ainda sem o login do TikTok", fg=VERMELHO)
            self.btn_entrar.configure(text="Entrar no TikTok (código QR)")

    def _mostrar_conexao_fb(self, ok: bool):
        if ok:
            self.lbl_conexao_fb.configure(text="✔ Robô conectado ao Facebook (Reels no Facebook e no Instagram)",
                                          fg=VERDE)
            self.btn_entrar_fb.configure(text="Entrar de novo")
        else:
            self.lbl_conexao_fb.configure(text="✖ Robô ainda sem o login do Facebook", fg=VERMELHO)
            self.btn_entrar_fb.configure(text="Entrar no Facebook")

    def entrar_facebook(self):
        """Abre o Chrome do robô no Business Suite para o login do Facebook (uma vez)."""
        if getattr(self, "copiando", False):
            return
        self.copiando = True
        self.btn_entrar_fb.state(["disabled"])
        self.lbl_entrar_fb.configure(text="No Chrome que abriu: entre no Facebook (a conta que administra a Página "
                                          "Zaldemy) → depois feche essa janela.", fg=AZUL)

        def rodar():
            subprocess.run([str(PYTHON), str(RAIZ / "tiktok" / "login_once.py"), "facebook"], cwd=RAIZ,
                           creationflags=SEM_JANELA)
            self.fila.put(("login_fb_fechado", None))

        threading.Thread(target=rodar, daemon=True).start()

    def _modulo_tiktok(self, nome: str):
        from importlib import util
        sys.path.insert(0, str(RAIZ / "tiktok"))
        spec = util.spec_from_file_location(nome, RAIZ / "tiktok" / f"{nome}.py")
        mod = util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def entrar_tiktok(self):
        """Abre o Chrome do robô na página de login do TikTok e confere o login quando ele for fechado."""
        if getattr(self, "copiando", False):
            return
        self.copiando = True
        self.btn_entrar.state(["disabled"])
        self.lbl_entrar.configure(text="No Chrome que abriu: \"Usar código QR\" → escaneie com o app do TikTok "
                                       "no celular → depois feche essa janela.", fg=AZUL)

        def rodar():
            subprocess.run([str(PYTHON), str(RAIZ / "tiktok" / "login_once.py")], cwd=RAIZ, creationflags=SEM_JANELA)
            self.fila.put(("copia", ("", AZUL)))
            self.fila.put(("login_fechado", None))

        threading.Thread(target=rodar, daemon=True).start()

    def _login_fechado(self):
        self.copiando = False
        self.btn_entrar.state(["!disabled"])
        self.verificar_conexao()

    def executar(self, args: list[str], pasta_resultado: Path, rotulo: str, idiomas: list[str] | None = None,
                 script: Path | None = None):
        if self.processo:
            return
        if not PYTHON.exists():
            messagebox.showerror("Instalação", "Não encontrei a .venv. Rode o instalar.bat primeiro.")
            return
        self.linhas_execucao = []
        for b in self.botoes_acao:
            b.state(["disabled"])
        self.lbl_status.configure(text=f"Rodando: {rotulo}... pode levar alguns minutos.", fg=AZUL)
        self.barra.grid()
        self.barra.start(12)
        self._escrever(f"\n===== {datetime.now():%H:%M:%S} · {rotulo} =====\n", "ok")

        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        cmd = [str(PYTHON), str(script or RAIZ / "main.py"), *args]

        def rodar():
            log_dir = RAIZ / "logs"
            log_dir.mkdir(exist_ok=True)
            with open(log_dir / f"{date.today().isoformat()}.log", "a", encoding="utf-8") as arq_log:
                arq_log.write(f"\n# painel: {rotulo}\n")
                self.processo = subprocess.Popen(
                    cmd, cwd=RAIZ, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", creationflags=SEM_JANELA,
                )
                for linha in self.processo.stdout:
                    arq_log.write(linha)
                    self.fila.put(("linha", linha))
                codigo = self.processo.wait()
            self.fila.put(("fim", (codigo, pasta_resultado, rotulo, idiomas)))

        threading.Thread(target=rodar, daemon=True).start()

    def _ler_fila(self):
        try:
            while True:
                tipo, dado = self.fila.get_nowait()
                if tipo == "linha":
                    tag = "erro" if (" ERROR " in dado or "Traceback" in dado) else "aviso" if " WARNING " in dado else None
                    self._escrever(dado, tag)
                    self.linhas_execucao.append(dado)
                    self._mostrar_etapa(dado)
                elif tipo == "fim":
                    self._terminou(*dado)
                elif tipo == "voz":
                    self._voz_pronta(*dado)
                elif tipo == "musica":
                    self._musica_pronta(*dado)
                elif tipo == "agenda":
                    self.lbl_agenda.configure(text=dado[0], foreground=dado[1])
                elif tipo == "conexao":
                    self._mostrar_conexao(dado)
                elif tipo == "conexao_fb":
                    self._mostrar_conexao_fb(dado)
                elif tipo == "login_fb_fechado":
                    self.copiando = False
                    self.btn_entrar_fb.state(["!disabled"])
                    self.lbl_entrar_fb.configure(text="")
                    self.verificar_conexao()
                elif tipo == "copia":
                    self.lbl_entrar.configure(text=dado[0], fg=dado[1])
                elif tipo == "login_fechado":
                    self._login_fechado()
                elif tipo == "agenda_tt":
                    self.lbl_agenda_tt.configure(text=dado[0], foreground=dado[1])
        except queue.Empty:
            pass
        self.after(100, self._ler_fila)

    ETAPAS = [("Pedindo o quiz", "1/5 · Criando o quiz com o Claude..."),
              ("Quiz aceito", "2/5 · Quiz criado: desenhando os banners..."),
              ("Banners renderizados", "3/5 · Banners prontos: gravando a narração..."),
              ("fala1.wav", "3/5 · Narração: parte 1 de 3 pronta..."),
              ("fala2.wav", "3/5 · Narração: parte 2 de 3 pronta..."),
              ("fala3.wav", "4/5 · Narração pronta: montando o vídeo com a música..."),
              ("Vídeo gerado", "5/5 · Vídeo pronto: salvando e escrevendo as descrições..."),
              ("Aprovação pelo Telegram", "5/5 · Mandando o vídeo para o seu Telegram...")]

    def _mostrar_etapa(self, linha: str):
        if not self.processo:
            return
        for chave, texto in self.ETAPAS:
            if chave in linha:
                m = re.search(r"\[(pt|es)\]", linha)
                prefixo = f"{IDIOMAS.get(m.group(1), '')} · " if m and self.var_es.get() else ""
                self.lbl_status.configure(text=prefixo + texto, fg=AZUL)
                return

    def _terminou(self, codigo: int, pasta: Path, rotulo: str, idiomas: list[str] | None = None):
        self.processo = None
        self.barra.stop()
        self.barra.grid_remove()
        for b in self.botoes_acao:
            b.state(["!disabled"])
        if codigo == 0:
            extra = ("   📨 Enviado ao seu Telegram: aprove lá para publicar."
                     if any("Aprovação pelo Telegram" in l for l in self.linhas_execucao) else "")
            self.lbl_status.configure(text=f"✔ Pronto: {rotulo}{extra}", fg=VERDE)
        elif codigo == 2 and rotulo.startswith("TikTok"):
            self.lbl_status.configure(text="✖ O TikTok pediu login ou verificação: clique em \"Entrar no TikTok\".",
                                      fg=VERMELHO)
        else:
            self.lbl_status.configure(text=f"✖ Algo falhou em: {rotulo}. Veja o registro abaixo.", fg=VERMELHO)
        self.mostrar_resultado(pasta, rotulo, idiomas)
        self._avisar_reserva()

    def _avisar_reserva(self):
        """Se a ElevenLabs falhou e o vídeo saiu com a voz do Google, avisa e explica o motivo."""
        falhas = [l for l in self.linhas_execucao if "Usando a reserva" in l]
        if not falhas:
            return
        texto = " ".join(falhas)
        if "missing_permissions" in texto or "missing the permission" in texto:
            motivo = ("As chaves da ElevenLabs estão SEM a permissão \"Text to Speech\".\n\n"
                      "No site da ElevenLabs, abra API Keys, edite cada chave e libere \"Text to Speech\".")
        elif "quota" in texto.lower() or "limite" in texto.lower():
            motivo = "As chaves da ElevenLabs acabaram o limite de créditos."
        elif "invalid_api_key" in texto or "401" in texto:
            motivo = "A ElevenLabs recusou as chaves (podem estar erradas ou apagadas). Confira o arquivo .env."
        else:
            motivo = "A ElevenLabs não respondeu como esperado. Veja o registro."
        atual = self.lbl_status.cget("text")
        self.lbl_status.configure(text=atual + "   ⚠ Saiu com a voz reserva do Google.", fg="#B45309")
        messagebox.showwarning("Voz reserva usada", "Este vídeo saiu com a voz do Google, não com a ElevenLabs.\n\n" + motivo)

    def _escrever(self, texto: str, tag: str | None = None):
        self.txt.configure(state="normal")
        self.txt.insert("end", texto, tag)
        self.txt.see("end")
        self.txt.configure(state="disabled")

    # ------------------------------------------------------------------ resultado
    def _ultima_pasta_real(self) -> Path | None:
        if not SAIDA.exists():
            return None
        datas = sorted(p for p in SAIDA.iterdir() if p.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.name))
        return datas[-1] if datas else None

    def mostrar_resultado(self, pasta: Path | None, rotulo: str, idiomas: list[str] | None = None):
        for w in self.frame_res.winfo_children():
            w.destroy()
        self.miniaturas.clear()
        if not pasta or not pasta.exists():
            ttk.Label(self.frame_res, text="Nada gerado ainda. Use um dos botões acima.", style="Sub.TLabel").pack(anchor="w")
            return
        ttk.Label(self.frame_res, text=f"{rotulo}  ·  {pasta.relative_to(RAIZ)}", style="Sub.TLabel").pack(anchor="w")
        try:
            from PIL import Image, ImageTk
        except ImportError:
            Image = None
        grade = ttk.Frame(self.frame_res)
        grade.pack(fill="x", pady=(6, 0))
        col = 0
        for cod, nome in IDIOMAS.items():
            if idiomas and cod not in idiomas:
                continue  # mostra só os idiomas desta execução
            p = pasta / cod
            if not p.exists():
                falhou = pasta / f"{cod}_falhou"
                if falhou.exists():
                    bloco = ttk.Frame(grade)
                    bloco.grid(row=0, column=col, padx=8, sticky="n")
                    tk.Label(bloco, text=f"{nome}: falhou", fg=VERMELHO, bg=self.cget("bg"),
                             font=("Segoe UI", 10, "bold")).pack(anchor="w")
                    col += 1
                continue
            bloco = ttk.Frame(grade)
            bloco.grid(row=0, column=col, padx=8, sticky="n")
            col += 1
            ttk.Label(bloco, text=nome, font=("Segoe UI", 10, "bold")).pack(anchor="w")
            linha_img = ttk.Frame(bloco)
            linha_img.pack()
            for i in (1, 2, 3):
                png = p / f"banner{i}.png"
                if not png.exists():
                    continue
                if Image:
                    im = Image.open(png)
                    im.thumbnail((126, 224))
                    foto = ImageTk.PhotoImage(im)
                    self.miniaturas.append(foto)
                    lbl = tk.Label(linha_img, image=foto, cursor="hand2", bd=0)
                else:
                    lbl = ttk.Label(linha_img, text=f"banner{i}", cursor="hand2")
                lbl.pack(side="left", padx=2)
                lbl.bind("<Button-1>", lambda e, f=png: os.startfile(f))
            botoes = ttk.Frame(bloco)
            botoes.pack(fill="x", pady=(6, 0))
            video = p / "video.mp4"
            b = ttk.Button(botoes, text="▶ Assistir vídeo", command=lambda f=video: os.startfile(f))
            b.pack(side="left")
            if not video.exists():
                b.state(["disabled"])
            ttk.Button(botoes, text="Descrições", command=lambda f=p / "descricoes.txt": os.startfile(f)).pack(side="left", padx=4)
            ttk.Button(botoes, text="Abrir pasta", command=lambda f=p: os.startfile(f)).pack(side="left")
        if col == 0:
            ttk.Label(self.frame_res, text="Nenhum resultado nesta pasta.", style="Sub.TLabel").pack(anchor="w")

    # ------------------------------------------------------------------ agendamento
    def atualizar_agendamento(self):
        self._consultar_tarefa("Zaldemy Banners", "agenda")
        self._consultar_tarefa("Zaldemy TikTok", "agenda_tt")

    def _consultar_tarefa(self, nome_tarefa: str, tipo_fila: str):
        def consultar():
            r = powershell(
                f"$t = Get-ScheduledTask -TaskName '{nome_tarefa}' -ErrorAction SilentlyContinue; "
                "if ($t) { $i = $t | Get-ScheduledTaskInfo; "
                "[pscustomobject]@{estado=[string]$t.State; proxima=$i.NextRunTime.ToString('dd/MM HH:mm'); "
                "ultima=$(if ($i.LastRunTime.Year -gt 2000) { $i.LastRunTime.ToString('dd/MM HH:mm') } else { '' }); "
                "resultado=$i.LastTaskResult} | ConvertTo-Json } else { 'nenhuma' }")
            saida = r.stdout.strip()
            if not saida or saida == "nenhuma":
                texto, cor = "desligado", VERMELHO
            else:
                try:
                    d = json.loads(saida)
                    if d.get("estado") == "Disabled":
                        texto, cor = "Agendamento desativado.", VERMELHO
                    else:
                        texto = f"ligado · próxima: {d.get('proxima')}"
                        if d.get("ultima"):
                            ok = d.get("resultado") == 0
                            texto += f" · última: {d['ultima']} ({'ok' if ok else 'com erro, veja o registro'})"
                        cor = VERDE
                except json.JSONDecodeError:
                    texto, cor = "Não consegui ler o agendamento.", CINZA
            self.fila.put((tipo_fila, (texto, cor)))

        threading.Thread(target=consultar, daemon=True).start()

    def _campo_horario(self, pai, var: tk.StringVar) -> ttk.Entry:
        """Campo HH:MM: digite só os números ("1800") e os dois pontos entram sozinhos."""
        campo = ttk.Entry(pai, textvariable=var, width=7)

        def formatar(evento):
            if evento.keysym in ("Left", "Right", "Home", "End", "Tab", "Shift_L", "Shift_R"):
                return
            digitos = re.sub(r"\D", "", var.get())[:4]
            novo = digitos if len(digitos) <= 2 else f"{digitos[:2]}:{digitos[2:]}"
            if novo != var.get():
                var.set(novo)
                campo.icursor("end")

        def completar(_evento):  # "9" vira "09:00"; "930" vira "09:30"
            d = re.sub(r"\D", "", var.get())
            if len(d) in (1, 2):
                var.set(f"{int(d):02d}:00")
            elif len(d) == 3:
                var.set(f"0{d[0]}:{d[1:]}")

        campo.bind("<KeyRelease>", formatar)
        campo.bind("<FocusOut>", completar)
        return campo

    def ligar_automatico(self):
        h_gerar = self.var_horario.get().strip()
        h_pub = self.var_horario_tt.get().strip()
        publicar = self.var_publicar_auto.get()
        formato = r"([01]\d|2[0-3]):[0-5]\d"
        if not re.fullmatch(formato, h_gerar) or (publicar and not re.fullmatch(formato, h_pub)):
            self.lbl_auto.configure(text="Horário inválido: use HH:MM, por exemplo 06:00.", fg=VERMELHO)
            messagebox.showerror("Horário inválido", "Use o formato HH:MM, por exemplo 06:00.")
            return
        self.btn_salvar_auto.state(["disabled"])
        self.lbl_auto.configure(text="⏳ Salvando...", fg=CINZA)

        def salvar():
            saidas = []
            gravar_horario(h_gerar)
            r = powershell(f"& '{RAIZ / 'agendar_tarefa.ps1'}'")
            erros = [] if r.returncode == 0 else ["geração"]
            if r.returncode != 0:
                saidas.append(r.stdout + r.stderr)
            if publicar:
                gravar_horario_tiktok(h_pub)
                r2 = powershell(f"& '{RAIZ / 'tiktok' / 'agendar_publicacao.ps1'}'")
                if r2.returncode != 0:
                    erros.append("publicação")
                    saidas.append(r2.stdout + r2.stderr)
            else:
                powershell("Unregister-ScheduledTask -TaskName 'Zaldemy TikTok' -Confirm:$false -ErrorAction SilentlyContinue")
            self.after(0, lambda: self._salvou_automatico(h_gerar, h_pub, publicar, erros, saidas))

        threading.Thread(target=salvar, daemon=True).start()

    def _salvou_automatico(self, h_gerar, h_pub, publicar, erros, saidas):
        self.btn_salvar_auto.state(["!disabled"])
        for texto in saidas:
            self._escrever(texto, "erro")
        self.atualizar_agendamento()
        if erros:
            self.lbl_auto.configure(text=f"✖ Não consegui salvar: {', '.join(erros)}.", fg=VERMELHO)
            messagebox.showerror("Não salvou", f"Não consegui ligar: {', '.join(erros)}.\nVeja o Registro no painel.")
            return
        resumo = f"Gerar o conteúdo: todo dia às {h_gerar}\n"
        resumo += f"Publicar: todo dia às {h_pub}" if publicar else "Publicar: desligado"
        if publicar and not getattr(self, "tiktok_conectado", False):
            self.lbl_auto.configure(text=f"✔ Salvo ({h_gerar} / {h_pub}). Falta clicar em \"Entrar no TikTok\".", fg="#B45309")
            messagebox.showwarning("Salvo", resumo + "\n\nFalta só clicar em \"Entrar no TikTok\".")
        else:
            self.lbl_auto.configure(text=f"✔ Salvo às {datetime.now():%H:%M}: gera {h_gerar}"
                                         + (f", publica {h_pub}" if publicar else ""), fg=VERDE)
            messagebox.showinfo("Salvo", resumo + "\n\nSe o PC estiver em suspensão, ele acorda sozinho.")

    def desligar_automatico(self):
        if not messagebox.askyesno("Desligar", "Parar de gerar e de publicar automaticamente?"):
            return
        for nome in ("Zaldemy Banners", "Zaldemy TikTok"):
            powershell(f"Unregister-ScheduledTask -TaskName '{nome}' -Confirm:$false -ErrorAction SilentlyContinue")
        self.lbl_auto.configure(text="Automático desligado.", fg=CINZA)
        self.atualizar_agendamento()

if __name__ == "__main__":
    Painel().mainloop()
