"""Testes do validador, da checagem de repetição e dos cálculos de tempo do vídeo.

Rodar: .venv\\Scripts\\python -m pytest -q
"""
import copy
import json
import sys
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from zaldemy import conteudo as mod_conteudo  # noqa: E402
from zaldemy.config import carregar_config  # noqa: E402
from zaldemy.conteudo import gerar_conteudo, validar  # noqa: E402
from zaldemy.historico import Historico, checar_repeticao, normalizar  # noqa: E402
from zaldemy.render import escolher_paletas  # noqa: E402
from zaldemy.video import calcular_tempos  # noqa: E402

CFG = carregar_config()


def exemplo(idioma="pt"):
    return json.loads((RAIZ / "exemplos" / f"fabric_{idioma}.json").read_text(encoding="utf-8"))


def novo_quiz():
    """Um quiz válido com palavras que não estão no histórico."""
    c = exemplo("pt")
    c.update({
        "palavra": "pretend", "cenario": "aula de teatro", "contexto": "Na aula de teatro, a professora diz:",
        "frase": "Just pretend you are a tree.", "pergunta": "O que é “pretend”?",
        "opcao_a": "Fingir", "opcao_b": "Pretender", "correta": "A", "resposta_titulo": "A) Fingir!",
        "correcao": "E “pretender” em inglês é **intend**.",
        "outras": [{"en": "Push", "errado": "Puxar", "certo": "Empurrar"},
                   {"en": "Parents", "errado": "Parentes", "certo": "Pais"}],
        "narracao": ["Muita gente erra! No teatro: Just pretend you are a tree. A, fingir, ou B, pretender? Comente!",
                     "Resposta: A, fingir! Pretender é intend. Push é empurrar; parents, pais.",
                     "Vira flashcard! É grátis e em português, procure Zaldemy no Google Play."],
    })
    c["banner3"]["flashcard"] = {"frente": "pretend", "verso": "fingir"}
    from zaldemy.conteudo import montar_narracao
    montar_narracao(c, CFG, "pt")  # como no sistema: a narração é o texto dos banners
    return c


@pytest.fixture
def historico(tmp_path):
    """Só as entradas iniciais (sem data) do histórico real, para o teste não depender das execuções."""
    dados = json.loads((RAIZ / "data" / "historico.json").read_text(encoding="utf-8"))
    dados = {k: [e for e in v if not e.get("data")] for k, v in dados.items()}
    destino = tmp_path / "historico.json"
    destino.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    return Historico(destino)


def test_exemplos_sao_validos():
    assert validar(exemplo("pt"), "pt", CFG) == []
    assert validar(exemplo("es"), "es", CFG) == []


def test_normalizacao():
    assert normalizar("I'm full!") == "im full"
    assert normalizar("  Take   your TIME. ") == "take your time"
    assert normalizar("Fábrica") == "fabrica"


def test_rejeita_palavra_principal_ja_usada(historico):
    c = novo_quiz()
    c["palavra"] = "Fabric"  # já está no histórico de pt
    problemas = checar_repeticao(c, historico.palavras_usadas("pt"), historico.cenarios_recentes("pt"))
    assert any("fabric" in p for p in problemas)


def test_rejeita_outra_ja_usada_e_frase_do_historico(historico):
    c = novo_quiz()
    c["outras"][0]["en"] = "I’m full"  # apóstrofo curvo também é pego
    problemas = checar_repeticao(c, historico.palavras_usadas("pt"), [])
    assert any("im full" in p for p in problemas)


def test_aceita_quiz_novo(historico):
    c = novo_quiz()
    assert validar(c, "pt", CFG) == []
    assert checar_repeticao(c, historico.palavras_usadas("pt"), historico.cenarios_recentes("pt")) == []


def test_historico_e_separado_por_idioma(historico):
    c = novo_quiz()
    c["palavra"] = "carpet"  # usada em es, livre em pt
    c["frase"] = "The carpet is new."
    c["pergunta"] = "O que é “carpet”?"
    assert checar_repeticao(c, historico.palavras_usadas("pt"), []) == []
    assert checar_repeticao(c, historico.palavras_usadas("es"), []) != []


def test_rejeita_repeticao_dentro_do_quiz_e_cenario(historico):
    c = novo_quiz()
    c["outras"][1]["en"] = "Pretend"
    c["cenario"] = "Loja de roupas"
    problemas = checar_repeticao(c, set(), ["loja de roupas"])
    assert any("mais de uma vez" in p for p in problemas)
    assert any("cenário" in p for p in problemas)


def test_validador_regras():
    c = novo_quiz()
    c["correta"] = "C"
    assert any("correta" in e for e in validar(c, "pt", CFG))

    c = novo_quiz()
    c["narracao"][2] = "Fale e a IA corrige. É grátis e em português, procure Zaldemy no Google Play."
    assert any("IA" in e for e in validar(c, "pt", CFG))

    c = novo_quiz()
    c["contexto"] = "No Zaldemy, a professora diz:"
    assert any("Zaldemy" in e for e in validar(c, "pt", CFG))

    c = exemplo("es")
    c["banner3"]["destaques"][1]["texto"] = "Habla y la IA corrige"
    assert any("IA" in e for e in validar(c, "es", CFG))

    c = novo_quiz()
    c["opcao_a"] = "x" * 40
    assert any("opcao_a" in e for e in validar(c, "pt", CFG))

    c = novo_quiz()
    assert any("letra B" in e for e in validar(c, "pt", CFG, correta_esperada="B"))


def test_gerar_conteudo_reenvia_com_erro(historico, monkeypatch):
    """Primeira resposta repete 'fabric'; o gerador manda o erro de volta e aceita a segunda."""
    repetido = novo_quiz()
    repetido.update({"palavra": "fabric", "frase": "This fabric is soft.", "pergunta": "O que é “fabric”?"})
    bom = novo_quiz()
    dia = date(2026, 12, 8)
    correta = mod_conteudo.escolher_correta(dia, "pt")
    visual = mod_conteudo.escolher_visual(historico, "pt", dia)
    for q in (repetido, bom):
        q["correta"] = correta
        q["resposta_titulo"] = f"{correta}) Fingir!"
        q["banner3"]["visual"] = visual
        if visual == "chat":
            q["banner3"]["chat"] = [{"autor": "usuario", "texto": "Como digo fingir?"}, {"autor": "ia", "texto": "Pretend!"}]
        if correta == "B":
            q["opcao_a"], q["opcao_b"] = q["opcao_b"], q["opcao_a"]

    prompts = []

    class Falso:
        provedor = "falso"

        def gerar(self, prompt):
            prompts.append(prompt)
            return json.dumps(repetido if len(prompts) == 1 else bom, ensure_ascii=False)

    resultado = gerar_conteudo(CFG, "pt", dia, historico, Falso())
    assert resultado["palavra"] == "pretend"
    assert len(prompts) == 2
    assert "fabric" in prompts[1] and "REJEITADA" in prompts[1]


def test_paletas_diferentes_todo_dia():
    for n in range(400):
        p1, p2 = escolher_paletas(CFG, date.fromordinal(date(2026, 1, 1).toordinal() + n))
        assert p1["nome"] != p2["nome"]


def test_tempos_do_video():
    t = calcular_tempos([4.0, 4.0, 4.0], CFG["video"])
    T = CFG["video"]["transicao"]
    d = t["duracoes"]
    assert t["offsets"][0] == pytest.approx(d[0] - T)
    assert t["offsets"][1] == pytest.approx(d[0] + d[1] - 2 * T)
    assert t["inicios"][1] == pytest.approx(d[0] - T + CFG["video"]["atraso_inicial"])
    assert t["total"] == pytest.approx(sum(d) - 2 * T)


def test_pausa_menor_que_transicao_falha():
    cv = copy.deepcopy(CFG["video"])
    cv["pausas"] = [0.2, 0.8, 1.2]
    with pytest.raises(Exception):
        calcular_tempos([1, 1, 1], cv)


def test_narracao_le_o_texto_dos_banners():
    from zaldemy.conteudo import montar_narracao
    c = novo_quiz()
    c["banner3"]["titulo_1"] = "Errou a palavra?"
    c["banner3"]["titulo_2"] = "Vira flashcard"
    c["narracao"] = []
    montar_narracao(c, CFG, "pt")
    n1, n2, n3 = c["narracao"]
    # tudo o que é inglês vai marcado ⟦ ⟧ (a voz grava esses trechos com o idioma travado em inglês)
    for trecho in (c["contexto"], "⟦Just pretend you are a tree.⟧", "O que é ⟦pretend⟧?", "A: Fingir", "B: Pretender"):
        assert trecho in n1, trecho
    assert n2.startswith("Resposta: A, Fingir!")
    for trecho in ("pretender em inglês é ⟦intend⟧.", "⟦Push⟧ não é puxar, é empurrar.", "⟦Parents⟧ não é parentes, é pais."):
        assert trecho in n2, trecho
    assert n3.startswith("Errou a palavra? Vira flashcard.")
    assert n3.endswith(CFG["textos"]["pt"]["linha_idiomas"])  # o final de cada rede entra depois
    assert "IA" not in n3.split()


def test_data_portugues_e_ingles():
    """O caso real: "data" inglês na pergunta vai marcado; "data" português (opção e correção) não."""
    from zaldemy.conteudo import montar_narracao
    c = novo_quiz()
    c.update({"palavra": "data", "frase": "The data is on my laptop.", "pergunta": "O que é “data”?",
              "opcao_a": "Dados", "opcao_b": "Data", "correcao": "E “data” do calendário em inglês é **date**.",
              "outras": [{"en": "Ordinary", "errado": "Ordinário", "certo": "Comum"},
                         {"en": "Intend", "errado": "Entender", "certo": "Pretender"}]})
    montar_narracao(c, CFG, "pt")
    n1, n2, _ = c["narracao"]
    assert "⟦The data is on my laptop.⟧" in n1 and "O que é ⟦data⟧?" in n1 and "B: Data?" in n1
    assert "E data do calendário em inglês é ⟦date⟧." in n2
    assert "⟦Ordinary⟧ não é ordinário" in n2 and "⟦Intend⟧ não é entender" in n2
    assert not validar(c, "pt", CFG)


def test_partes_da_narracao():
    from zaldemy.tts import partes_da_narracao, sem_marcas
    n = "No escritório, ela diz: ⟦The data is on my laptop.⟧ O que é ⟦data⟧? A: Dados. Ou B: Data?"
    assert partes_da_narracao(n) == [
        (False, "No escritório, ela diz:"), (True, "The data is on my laptop."),
        (False, "O que é"), (True, "data?"), (False, "A: Dados. Ou B: Data?")]
    assert sem_marcas(n) == "No escritório, ela diz: The data is on my laptop. O que é data? A: Dados. Ou B: Data?"
    assert partes_da_narracao("Sem inglês aqui.") == [(False, "Sem inglês aqui.")]


def test_credito_elevenlabs_so_quando_a_voz_e_dela():
    from zaldemy.descricoes import montar_descricoes
    c = novo_quiz()
    c.update({"gancho_descricao": "No teatro:", "emoji_descricao": "🎭"})
    com = montar_descricoes(c, "pt", CFG, "elevenlabs")
    sem = montar_descricoes(c, "pt", CFG, "google")
    for rede in ("tiktok", "instagram", "facebook"):
        assert "Voz gerada por IA" in com[rede]
        assert "Voz gerada por IA" not in sem[rede]
        assert "elevenlabs.io" not in com[rede]
