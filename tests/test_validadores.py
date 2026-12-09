import pytest

from notas.validadores import (
    chave_acesso_valida,
    cnpj_valido,
    completar_cnpj,
    decompor_chave,
    dv_chave_acesso,
    formatar_cnpj,
    montar_chave_acesso,
)

CHAVE = "35261112345678000195650010000045211358017995"  # do cupom fictício 01


@pytest.mark.parametrize("cnpj", ["11.222.333/0001-81", "11222333000181", "12.345.678/0001-95"])
def test_cnpj_valido(cnpj):
    assert cnpj_valido(cnpj)


@pytest.mark.parametrize("cnpj", ["11.222.333/0001-82", "11111111111111", "123", "", "12.345.678/0001-59"])
def test_cnpj_invalido(cnpj):
    assert not cnpj_valido(cnpj)


def test_completar_e_formatar_cnpj():
    assert completar_cnpj("112223330001") == "11222333000181"
    assert formatar_cnpj("11222333000181") == "11.222.333/0001-81"
    with pytest.raises(ValueError):
        completar_cnpj("123")


def test_chave_acesso_valida_e_dv():
    assert chave_acesso_valida(CHAVE)
    assert chave_acesso_valida(" ".join(CHAVE[i:i + 4] for i in range(0, 44, 4)))  # com espaços
    assert dv_chave_acesso(CHAVE[:43]) == int(CHAVE[43])


@pytest.mark.parametrize("pos", [0, 10, 25, 42, 43])
def test_qualquer_digito_trocado_invalida_a_chave(pos):
    trocado = CHAVE[:pos] + str((int(CHAVE[pos]) + 1) % 10) + CHAVE[pos + 1:]
    assert not chave_acesso_valida(trocado)


def test_chave_com_tamanho_errado():
    assert not chave_acesso_valida(CHAVE[:43])
    assert not chave_acesso_valida(CHAVE + "1")


def test_decompor_chave():
    c = decompor_chave(CHAVE)
    assert (c.uf, c.ano_mes, c.cnpj, c.modelo, c.descricao_modelo) == ("SP", "2611", "12345678000195", "65", "NFC-e")
    assert c.numero == "000004521"


def test_montar_chave_gera_dv_valido():
    chave = montar_chave_acesso(cuf="33", aamm="2601", cnpj="11222333000181", numero=1, codigo=12345678)
    assert len(chave) == 44 and chave_acesso_valida(chave)
    assert decompor_chave(chave).uf == "RJ"


def test_dv_resto_menor_que_2_vira_zero():
    # procura uma base cujo resto seja 0 ou 1 para exercitar o caso especial
    for n in range(1000):
        base = f"{n:043d}"
        total, peso = 0, 2
        for d in reversed(base):
            total += int(d) * peso
            peso = 2 if peso == 9 else peso + 1
        if total % 11 < 2:
            assert dv_chave_acesso(base) == 0
            return
    pytest.fail("nenhuma base encontrada")
