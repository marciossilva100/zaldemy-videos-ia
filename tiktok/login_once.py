"""Abre o Chrome com o perfil do robô, SEM automação, para você entrar no TikTok uma vez.

Faça o login (resolva captcha e verificação em duas etapas, se aparecerem) e feche o Chrome.
Depois disso o robô usa esse perfil já logado.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def achar_chrome() -> str:
    candidatos = [
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    ]
    for c in candidatos:
        if c.exists():
            return str(c)
    no_path = shutil.which("chrome")
    if no_path:
        return no_path
    raise SystemExit("Não encontrei o Google Chrome instalado.")


def main() -> int:
    cfg = tomllib.loads((RAIZ / "tiktok" / "config.toml").read_text(encoding="utf-8"))
    perfil = (RAIZ / cfg["perfil_chrome"]).resolve()
    perfil.mkdir(parents=True, exist_ok=True)
    if "facebook" in sys.argv[1:]:
        print("Abrindo o Chrome do robô. Entre no Facebook com a conta que administra a Página Zaldemy.")
        url = "https://business.facebook.com/"
    else:
        print("Abrindo o Chrome do robô. Entre no TikTok com a conta @" + cfg["expected_username"] + ".")
        url = "https://www.tiktok.com/login"
    print("Quando terminar o login, feche o Chrome. Esta janela fecha sozinha.")
    proc = subprocess.Popen([achar_chrome(), f"--user-data-dir={perfil}", "--no-first-run",
                             "--no-default-browser-check", url])
    proc.wait()
    print("Pronto. O perfil foi salvo em", perfil)
    return 0


if __name__ == "__main__":
    sys.exit(main())
