"""Testes dos formatos de vídeo ("frases" e "metodo"): validação, revezamento, repetição, narração e vídeo.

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

from zaldemy.config import carregar_config  # noqa: E402
from zaldemy.conteudo import gerar_conteudo, montar_narracao, montar_prompt, planejar, validar  # noqa: E402
from zaldemy.historico import Historico, checar_repeticao, normalizar, registro_de_publicacao  # noqa: E402
from zaldemy.render import escolher_paletas  # noqa: E402
from zaldemy.video import calcular_tempos  # noqa: E402

CFG = carregar_config()


def exemplo(formato="frases", idioma="pt"):
    c = json.loads((RAIZ / "exemplos" / f"{formato}_{idioma}.json").read_text(encoding="utf-8"))
    montar_narracao(c, CFG, idioma)  # como no sistema: a narração é o texto dos banners
    return c


def nova_lista():
    """Um vídeo "frases" válido, com frases que não estão em nenhum histórico."""
    c = exemplo("frases")
    c.update({
        "publico": "homem", "situacao": "no restaurante", "etiqueta": "Restaurante",
        "titulo": "3 frases em inglês que **todo homem** deve saber no restaurante",
        "frases": [
            {"en": "Can we get the check?", "traducao": "Pode trazer a conta?", "dica": "Levante a mão e fale com calma."},
            {"en": "Is the tip included?", "traducao": "A gorjeta está inclusa?", "dica": "Nos EUA, quase nunca está."},
            {"en": "I'd like it medium, please.", "traducao": "Ao ponto, por favor.", "dica": "Pra carne sair do seu jeito."}],
        "chamada": "Salve antes do próximo jantar fora.",
        "gancho_descricao": "3 frases em inglês que todo homem deve saber no restaurante", "emoji_descricao": "🍽️",
    })
    montar_narracao(c, CFG, "pt")
    return c


@pytest.fixture
def historico(tmp_path):
    return Historico(tmp_path / "historico.json", publicados=tmp_path / "nao_existe.json")


def test_exemplos_sao_validos():
    for formato in ("frases", "metodo"):
        for idioma in ("pt", "es"):
            assert validar(exemplo(formato, idioma), idioma, CFG) == [], (formato, idioma)


def test_normalizacao():
    assert normalizar("I'm full!") == "im full"
    assert normalizar("  Take   your TIME. ") == "take your time"
    assert normalizar("Fábrica") == "fabrica"


def test_formatos_revezam_e_publico_gira(historico):
    dias = [date(2026, 12, 20 + i) for i in range(6)]
    formatos, publicos = [], []
    for dia in dias:
        plano = planejar(historico, "pt", dia)
        formatos.append(plano["formato"])
        c = nova_lista() if plano["formato"] == "frases" else exemplo("metodo")
        if plano["formato"] == "frases":
            publicos.append(plano["publico"])
            c["publico"] = plano["publico"]
        c["situacao" if plano["formato"] == "frases" else "tema"] = f"tema {dia.day}"
        historico.registrar("pt", dia, c)
    assert all(a != b for a, b in zip(formatos, formatos[1:])), formatos  # um dia cada formato
    assert publicos == ["mulher", "homem", "mulher"]


def test_refazer_o_dia_mantem_o_formato(historico):
    dia = date(2026, 12, 21)
    historico.registrar("pt", date(2026, 12, 20), nova_lista())
    primeiro = planejar(historico, "pt", dia)["formato"]
    historico.registrar("pt", dia, exemplo(primeiro))
    assert planejar(historico, "pt", dia)["formato"] == primeiro


def test_rejeita_frase_ja_usada_e_situacao_recente(historico):
    historico.registrar("pt", date(2026, 12, 20), nova_lista())
    c = nova_lista()
    c["frases"][0]["en"] = "Can we get the CHECK?"  # maiúsculas e pontuação não enganam
    problemas = checar_repeticao(c, historico.palavras_usadas("pt"), historico.temas_recentes("pt", "frases"))
    assert any("can we get the check" in p for p in problemas)
    assert any("situação" in p.lower() for p in problemas)


def test_historico_e_separado_por_idioma(historico):
    historico.registrar("es", date(2026, 12, 20), nova_lista())
    c = nova_lista()
    assert checar_repeticao(c, historico.palavras_usadas("pt"), historico.temas_recentes("pt", "frases")) == []
    assert checar_repeticao(c, historico.palavras_usadas("es"), historico.temas_recentes("es", "frases")) != []


def test_rejeita_frase_repetida_no_mesmo_video():
    c = nova_lista()
    c["frases"][2]["en"] = "Can we get the check?"
    assert any("mais de uma vez" in p for p in checar_repeticao(c, set(), []))


def test_validador_regras():
    c = nova_lista()
    c["frases"] = c["frases"][:2]
    assert any("exatamente 3" in e for e in validar(c, "pt", CFG))

    c = nova_lista()
    c["titulo"] = "3 frases em inglês que todo homem deve saber no restaurante"  # sem destaque
    assert any("** **" in e for e in validar(c, "pt", CFG))

    c = nova_lista()
    assert any("toda mulher" in e for e in validar(c, "pt", CFG, "frases", "mulher"))

    c = nova_lista()
    c["chamada"] = "Baixe o Zaldemy agora."
    assert any("Zaldemy" in e for e in validar(c, "pt", CFG))

    c = exemplo("metodo", "es")
    c["promo"]["titulo"] = "Habla y la **IA corrige.**"
    montar_narracao(c, CFG, "es")
    assert any("IA" in e for e in validar(c, "es", CFG))

    c = exemplo("metodo")
    c["como_funciona"]["passos"].reverse()  # o primeiro passo tem de ser o "erro"
    assert any("passos[0].icone" in e for e in validar(c, "pt", CFG))

    c = nova_lista()
    c["frases"][1]["dica"] = "x" * 80
    assert any("frases[1].dica" in e for e in validar(c, "pt", CFG))

    assert any("formato" in e for e in validar(nova_lista(), "pt", CFG, formato_esperado="metodo"))


def test_prompt_tem_o_formato_e_as_proibidas(historico):
    historico.registrar("pt", date(2026, 12, 20), nova_lista())
    plano = planejar(historico, "pt", date(2026, 12, 22))
    plano["formato"], plano["publico"] = "frases", "mulher"
    texto = montar_prompt(CFG, "pt", date(2026, 12, 22), plano)
    assert "FRASES PARA UMA SITUAÇÃO" in texto and "**toda mulher**" in texto
    assert "can we get the check" in texto and "no restaurante" in texto
    assert '"formato": "frases"' in texto  # o exemplo do esquema é do formato certo
    plano["formato"] = "metodo"
    assert '"formato": "metodo"' in montar_prompt(CFG, "es", date(2026, 12, 22), plano)


def test_gerar_conteudo_reenvia_com_erro(historico):
    """A 1ª resposta vem no formato errado; o gerador manda o erro de volta e aceita a 2ª."""
    dia = date(2026, 12, 22)
    plano = planejar(historico, "pt", dia)
    errado = exemplo("metodo" if plano["formato"] == "frases" else "frases")
    certo = nova_lista() if plano["formato"] == "frases" else exemplo("metodo")
    if plano["formato"] == "frases":
        certo["publico"] = plano["publico"]
        certo["titulo"] = certo["titulo"].replace("**todo homem**", "**" + CFG["textos"]["pt"]["publico"][plano["publico"]] + "**")
    prompts = []

    class Falso:
        provedor = "falso"

        def gerar(self, prompt):
            prompts.append(prompt)
            return json.dumps(errado if len(prompts) == 1 else certo, ensure_ascii=False)

    resultado = gerar_conteudo(CFG, "pt", dia, historico, Falso())
    assert resultado["formato"] == plano["formato"]
    assert len(prompts) == 2 and "REJEITADA" in prompts[1]


def test_narracao_frases_le_os_banners():
    c = nova_lista()
    n1, n2, n3 = c["narracao"]
    assert n1.startswith("3 frases em inglês que todo homem deve saber no restaurante.")
    assert "Um: ⟦Can we get the check?⟧ Pode trazer a conta?" in n1
    assert "Dois: ⟦Is the tip included?⟧" in n2 and "Três: ⟦I'd like it medium, please.⟧" in n2
    assert n2.endswith("Salve antes do próximo jantar fora.")
    assert n3.startswith("Na hora do aperto, a frase tem que sair natural.")
    assert n3.endswith("Fale e a inteligência artificial corrige.")  # o final de cada rede entra depois
    assert "**" not in n1 + n2 + n3


def test_narracao_metodo_e_ingles_marcado():
    c = exemplo("metodo")
    n1, n2, n3 = c["narracao"]
    assert n1 == "Você esquece o que aprendeu em poucos dias? Ler e reler não resolve. O segredo é testar a sua memória."
    assert "Frente: Eu esqueci. Verso: ⟦I forgot.⟧" in n2
    assert n2.endswith("Errou? ‖ Volta amanhã. Acertou? ‖ Só em alguns dias.")
    assert "⟦flashcards⟧" in n3  # palavra inglesa no meio do português também sai com voz em inglês
    assert "IA" not in n3.split()


def test_registro_de_publicacao():
    assert registro_de_publicacao(nova_lista()) == [
        "3 frases em inglês que todo homem deve saber no restaurante",
        "Can we get the check?", "Is the tip included?", "I'd like it medium, please."]
    assert registro_de_publicacao(exemplo("metodo"))[1:] == ["I forgot."]


def test_paletas_diferentes_todo_dia_e_sem_roxo():
    for n in range(400):
        p1, p2 = escolher_paletas(CFG, date.fromordinal(date(2026, 1, 1).toordinal() + n))
        assert p1["nome"] != p2["nome"]
        assert "roxo" not in (p1["nome"], p2["nome"])  # roxo é a cor do banner do Zaldemy


def test_tempos_do_video():
    t = calcular_tempos([4.0, 4.0, 4.0], CFG["video"])
    T = CFG["video"]["transicao"]
    d = t["duracoes"]
    assert t["offsets"][0] == pytest.approx(d[0] - T)
    assert t["offsets"][1] == pytest.approx(d[0] + d[1] - 2 * T)
    assert t["inicios"][1] == pytest.approx(d[0] - T + CFG["video"]["atraso_inicial"])
    assert t["total"] == pytest.approx(sum(d) - 2 * T)
    assert d[2] - 4.0 - CFG["video"]["atraso_inicial"] == pytest.approx(4.0)  # último banner: 4 s só com música


def test_pausa_menor_que_transicao_falha():
    cv = copy.deepcopy(CFG["video"])
    cv["pausas"] = [0.2, 0.8, 1.2]
    with pytest.raises(Exception):
        calcular_tempos([1, 1, 1], cv)


def test_partes_da_narracao():
    from zaldemy.tts import partes_da_narracao, sem_marcas
    n = "No escritório, ela diz: ⟦The data is on my laptop.⟧ O que é ⟦data⟧? A: Dados. Ou B: Data?"
    assert partes_da_narracao(n) == [
        (False, "No escritório, ela diz:"), (True, "The data is on my laptop."),
        (False, "O que é"), (True, "data?"), (False, "A: Dados. Ou B: Data?")]
    assert sem_marcas(n) == "No escritório, ela diz: The data is on my laptop. O que é data? A: Dados. Ou B: Data?"
    assert partes_da_narracao("Sem inglês aqui.") == [(False, "Sem inglês aqui.")]


def test_descricoes_e_credito_elevenlabs():
    from zaldemy.descricoes import montar_descricoes
    com = montar_descricoes(nova_lista(), "pt", CFG, "elevenlabs")
    sem = montar_descricoes(nova_lista(), "pt", CFG, "google")
    for rede in ("tiktok", "instagram", "facebook"):
        assert "Voz gerada por IA" in com[rede]
        assert "Voz gerada por IA" not in sem[rede]
        assert "1️⃣ Can we get the check? = Pode trazer a conta?" in com[rede]
        assert "**" not in com[rede]
    metodo = montar_descricoes(exemplo("metodo", "es"), "es", CFG, "google")["tiktok"]
    assert "❌ ¿Fallaste? Vuelve mañana." in metodo and "✅ ¿Acertaste? En unos días." in metodo


def test_pausa_entre_pergunta_e_resposta(tmp_path):
    """"Errou? ‖ Volta amanhã." vira dois trechos gravados com uma pausa curta entre eles."""
    import wave
    from zaldemy import tts as m
    assert m.sem_marcas("Errou? ‖ Volta amanhã.") == "Errou? Volta amanhã."
    gravados = []

    class Falsa:
        def sintetizar(self, texto, idioma, destino):
            gravados.append(texto)
            with wave.open(str(destino), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(m.TAXA)
                w.writeframes(b"\x10\x27" * m.TAXA)  # 1 s de "som"
            return 1.0

    dur = m.sintetizar_narracao(Falsa(), "google", CFG, "pt", "Errou? ‖ Volta amanhã.", tmp_path / "f.wav")
    assert gravados == ["Errou?", "Volta amanhã."]
    assert abs(dur - (2 + m.PAUSA_LONGA_S)) < 0.1
