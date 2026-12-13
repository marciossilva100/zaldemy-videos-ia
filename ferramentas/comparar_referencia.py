"""Renderiza o exemplo "fabric" com as mesmas cores da referência e monta comparações.

Uso: .venv\\Scripts\\python ferramentas\\comparar_referencia.py
Saída em output/_comparacao/: banner1..3.png, lado_a_lado_N.png (referência | gerado)
e sobreposto_N.png (as duas imagens a 50%, bom para ver desalinhamentos).
"""
import json
import logging
import sys
from datetime import date
from pathlib import Path

from PIL import Image

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from zaldemy.config import carregar_config  # noqa: E402
from zaldemy.render import renderizar_banners  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(message)s")

DATA_TEAL_VERMELHO = date(2026, 1, 30)  # dia do ano que sorteia teal (banner 1) + vermelho (banner 2)


def main() -> None:
    cfg = carregar_config()
    pasta = RAIZ / "output" / "_comparacao"
    conteudo = json.loads((RAIZ / "exemplos" / "fabric_pt.json").read_text(encoding="utf-8"))
    renderizar_banners(cfg, "pt", conteudo, DATA_TEAL_VERMELHO, pasta)
    for i in (1, 2, 3):
        ref = Image.open(RAIZ / "referencia" / f"fabric_{i}.png").convert("RGB")
        ger = Image.open(pasta / f"banner{i}.png").convert("RGB")
        lado = Image.new("RGB", (1080, 960))
        lado.paste(ref.resize((540, 960)), (0, 0))
        lado.paste(ger.resize((540, 960)), (540, 0))
        lado.save(pasta / f"lado_a_lado_{i}.png")
        Image.blend(ref, ger, 0.5).save(pasta / f"sobreposto_{i}.png")
    print(f"Comparações em {pasta}")


if __name__ == "__main__":
    main()
