"""Confere se o Chrome do robô tem uma sessão do TikTok (cookie "sessionid" válido)."""
from __future__ import annotations

import shutil
import sqlite3
import tempfile
import time
from pathlib import Path

# O Chrome conta o tempo em microssegundos desde 1601-01-01.
_DIF_1601 = 11644473600


def conectado(perfil: Path, site: str = "tiktok") -> bool:
    """True se o perfil tem o cookie de sessão do site ("tiktok" ou "facebook") e ele não expirou."""
    consulta = {
        "tiktok": "host_key LIKE '%tiktok.com' AND name IN ('sessionid', 'sessionid_ss')",
        "facebook": "host_key LIKE '%facebook.com' AND name = 'c_user'",
    }[site]
    # Aceita a pasta de dados do Chrome (com "Default" dentro) ou a pasta de um perfil (ex.: "Profile 7").
    candidatos = [perfil / "Default" / "Network" / "Cookies", perfil / "Default" / "Cookies",
                  perfil / "Network" / "Cookies", perfil / "Cookies"]
    banco = next((c for c in candidatos if c.exists()), None)
    if not banco:
        return False
    with tempfile.TemporaryDirectory() as tmp:
        copia = Path(tmp) / "Cookies"
        try:
            shutil.copy2(banco, copia)  # cópia: o arquivo fica travado com o Chrome aberto
        except OSError:
            return False
        con = sqlite3.connect(copia)
        try:
            linhas = con.execute(
                "SELECT expires_utc FROM cookies WHERE " + consulta).fetchall()
        except sqlite3.Error:
            return False
        finally:
            con.close()
    agora = (time.time() + _DIF_1601) * 1_000_000
    return any(exp == 0 or exp > agora for (exp,) in linhas)
