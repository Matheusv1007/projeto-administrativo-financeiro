"""
Gera notas fiscais ficticias de compra e lanca cada uma como conta a
pagar, pelo mesmo servico usado pela tela (lancar_registro).

Serve para popular o banco antes de testar a consulta com RAG.
Os dados sao deterministicos (mesma semente = mesmas notas) e notas
ja lancadas (mesmo fornecedor + numero) sao ignoradas, entao rodar
duas vezes nao duplica nada.

Uso:
    python -m scripts.gerar_notas_teste
    python -m scripts.gerar_notas_teste --quantidade 50 --semente 7

Usa o banco de DATABASE_URL (.env). Sem ela, usa o SQLite local.
"""

import argparse
import os
import random
from datetime import date, timedelta

from dotenv import load_dotenv
from sqlalchemy import select

from database import SessionLocal, configurar_banco
from database.modelos import MovimentoContas, Pessoa
from services.lancamento_service import lancar_registro


# Cada fornecedor vende produtos de uma ou mais classificacoes
# (as mesmas categorias usadas pelo Agent2).
# Produto: (descricao, unidade, preco minimo, preco maximo, qtd max)
FORNECEDORES = [
    ("POSTO TREVO COMBUSTIVEIS LTDA", "POSTO TREVO", "MANUTENÇÃO E OPERAÇÃO", [
        ("OLEO DIESEL S10", "L", 5.80, 6.60, 3000),
        ("OLEO DIESEL S500", "L", 5.50, 6.20, 3000),
        ("OLEO LUBRIFICANTE 15W40 20L", "BD", 380, 450, 6),
        ("GRAXA DE LITIO 20KG", "BD", 520, 640, 3),
        ("ARLA 32 20L", "BD", 75, 110, 10),
    ]),
    ("AUTO POSTO RIO VERDE LTDA", "POSTO RIO VERDE", "MANUTENÇÃO E OPERAÇÃO", [
        ("OLEO DIESEL S10", "L", 5.90, 6.70, 2500),
        ("GASOLINA COMUM", "L", 6.10, 6.90, 400),
        ("OLEO HIDRAULICO 68 20L", "BD", 330, 420, 5),
    ]),
    ("IGUACU MAQUINAS AGRICOLAS LTDA", "IGUACU MAQUINAS", "MANUTENÇÃO E OPERAÇÃO", [
        ("ROLAMENTO DE ESFERAS", "PC", 80, 260, 6),
        ("ROLAMENTO DE ROLOS CONICOS", "PC", 400, 1100, 4),
        ("KIT DA BUCHA", "PC", 900, 1300, 2),
        ("FILTRO DE OLEO DO MOTOR", "PC", 90, 180, 6),
        ("FILTRO DE AR PRIMARIO", "PC", 250, 480, 4),
        ("CORREIA DA PLATAFORMA", "PC", 320, 780, 3),
        ("ANEL O", "PC", 4, 12, 20),
    ]),
    ("AGROPECAS CERRADO LTDA", "AGROPECAS CERRADO", "MANUTENÇÃO E OPERAÇÃO", [
        ("PNEU AGRICOLA 18.4-34", "PC", 4200, 6800, 4),
        ("PARAFUSO SEXTAVADO 5/8", "PC", 3, 9, 100),
        ("CORRENTE DE TRANSMISSAO", "PC", 380, 920, 4),
        ("FACA DA PLATAFORMA", "PC", 18, 45, 40),
        ("CHAVE COMBINADA JOGO 12 PCS", "JG", 220, 480, 2),
    ]),
    ("SEMENTES GOIAS LTDA", "SEMENTES GOIAS", "INSUMOS AGRÍCOLAS", [
        ("SEMENTE DE SOJA TMG 7062 IPRO", "SC", 290, 420, 300),
        ("SEMENTE DE MILHO AG 8701 PRO4", "SC", 780, 1150, 120),
        ("SEMENTE DE SORGO GRANIFERO", "SC", 210, 340, 80),
    ]),
    ("FERTILIZANTES PLANALTO S.A.", "PLANALTO FERTILIZANTES", "INSUMOS AGRÍCOLAS", [
        ("FERTILIZANTE NPK 04-14-08", "TN", 2600, 3400, 60),
        ("UREIA AGRICOLA 45%", "TN", 2400, 3200, 40),
        ("CLORETO DE POTASSIO", "TN", 2100, 2900, 40),
        ("CALCARIO DOLOMITICO", "TN", 120, 190, 300),
        ("GESSO AGRICOLA", "TN", 110, 170, 200),
    ]),
    ("DEFENSIVOS AGROVIDA LTDA", "AGROVIDA", "INSUMOS AGRÍCOLAS", [
        ("HERBICIDA GLIFOSATO 20L", "GL", 280, 420, 60),
        ("FUNGICIDA FOX XPRO 5L", "GL", 900, 1350, 20),
        ("INSETICIDA ENGEO PLENO 5L", "GL", 650, 980, 20),
        ("ADJUVANTE OLEO MINERAL 20L", "GL", 160, 240, 30),
    ]),
    ("TRANSPORTADORA CENTRO OESTE LTDA", "TRANSCENTRO", "SERVIÇOS OPERACIONAIS", [
        ("FRETE DE GRAOS SOJA - TONELADA", "TN", 70, 140, 900),
        ("FRETE DE INSUMOS - VIAGEM", "VG", 2500, 6800, 6),
    ]),
    ("ARMAZENS GERAIS JATAI LTDA", "ARMAZEM JATAI", "SERVIÇOS OPERACIONAIS", [
        ("SECAGEM DE GRAOS - TONELADA", "TN", 18, 35, 1500),
        ("ARMAZENAGEM MENSAL - TONELADA", "TN", 6, 14, 2000),
    ]),
    ("AEROAGRICOLA CEU AZUL LTDA", "CEU AZUL AVIACAO", "SERVIÇOS OPERACIONAIS", [
        ("PULVERIZACAO AEREA - HECTARE", "HA", 55, 95, 1200),
    ]),
    ("EQUATORIAL GOIAS DISTRIBUIDORA DE ENERGIA S.A.", "EQUATORIAL", "INFRAESTRUTURA E UTILIDADES", [
        ("FORNECIMENTO DE ENERGIA ELETRICA RURAL", "KWH", 0.72, 0.98, 18000),
    ]),
    ("CASA DO CONSTRUTOR JATAI LTDA", "CASA DO CONSTRUTOR", "INFRAESTRUTURA E UTILIDADES", [
        ("CIMENTO CP II 50KG", "SC", 32, 45, 200),
        ("TELHA DE ZINCO 6M", "PC", 160, 260, 60),
        ("TUBO PVC 100MM 6M", "PC", 70, 120, 40),
        ("REGISTRO DE ESFERA 2 POL", "PC", 60, 140, 10),
        ("ARAME FARPADO 500M", "RL", 380, 520, 30),
    ]),
    ("CONTABILIDADE RURAL SUDOESTE LTDA", "CONTAB SUDOESTE", "ADMINISTRATIVAS", [
        ("HONORARIOS CONTABEIS MENSAIS", "UN", 1800, 3200, 1),
    ]),
    ("AGRONOMIA PRECISA CONSULTORIA LTDA", "AGRONOMIA PRECISA", "ADMINISTRATIVAS", [
        ("HONORARIOS AGRONOMICOS - ASSISTENCIA TECNICA", "UN", 2500, 5500, 1),
        ("ANALISE DE SOLO COMPLETA", "UN", 90, 160, 40),
    ]),
    ("SEGURADORA CAMPO FORTE S.A.", "CAMPO FORTE SEGUROS", "SEGUROS E PROTEÇÃO", [
        ("SEGURO AGRICOLA SAFRA SOJA", "UN", 18000, 52000, 1),
        ("SEGURO DE MAQUINAS AGRICOLAS", "UN", 6000, 19000, 1),
        ("SEGURO DE VEICULOS - FROTA", "UN", 3500, 9800, 1),
    ]),
    ("TRATORES BRASIL CENTRAL LTDA", "TRATORES BC", "INVESTIMENTOS", [
        ("TRATOR AGRICOLA 180CV 4X4", "UN", 680000, 920000, 1),
        ("PLANTADEIRA 13 LINHAS", "UN", 290000, 410000, 1),
        ("PULVERIZADOR AUTOPROPELIDO 3000L", "UN", 980000, 1350000, 1),
    ]),
    ("MECANICA DIESEL SAO JOSE LTDA", "DIESEL SAO JOSE", "MANUTENÇÃO E OPERAÇÃO", [
        ("REVISAO DO MOTOR DO TRATOR", "UN", 3500, 9800, 1),
        ("MAO DE OBRA MECANICA - HORA", "H", 120, 220, 40),
        ("RETIFICA DE CABECOTE", "UN", 2800, 6500, 1),
    ]),
]

FATURADOS = [
    "CICLANO DA SILVA",
    "BELTRANO DE SOUZA",
    "MARIA APARECIDA OLIVEIRA",
    "JOAO PEDRO MARTINS",
    "ANA CAROLINA REZENDE",
    "JOSE CARLOS FERREIRA",
    "FAZENDA SANTA CLARA - LUCIANA MOURA",
    "ANTONIO MARCOS PEREIRA",
]

DATA_INICIAL = date(2025, 1, 1)
DATA_FINAL = date(2026, 11, 30)


def _digito(base, pesos):
    resto = sum(int(d) * p for d, p in zip(base, pesos)) % 11
    return "0" if resto < 2 else str(11 - resto)


def gerar_cnpj(rng):
    base = f"{rng.randrange(10 ** 8):08d}0001"
    base += _digito(base, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    base += _digito(base, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    return base


def gerar_cpf(rng):
    base = f"{rng.randrange(10 ** 9):09d}"
    base += _digito(base, range(10, 1, -1))
    base += _digito(base, range(11, 1, -1))
    return base


def _data_br(valor):
    return valor.strftime("%d/%m/%Y")


def _dividir(total, quantidade):
    """Divide o total em parcelas; centavos restantes na ultima."""

    centavos = round(total * 100)
    parcela = centavos // quantidade
    valores = [parcela] * quantidade
    valores[-1] += centavos - parcela * quantidade
    return [valor / 100 for valor in valores]


def gerar_notas(quantidade, semente):
    rng = random.Random(semente)

    fornecedores = [
        (razao, fantasia, gerar_cnpj(rng), categoria, produtos)
        for razao, fantasia, categoria, produtos in FORNECEDORES
    ]
    faturados = [(nome, gerar_cpf(rng)) for nome in FATURADOS]
    numeros = {cnpj: rng.randrange(1000, 90000) for _, _, cnpj, _, _ in fornecedores}
    dias = (DATA_FINAL - DATA_INICIAL).days

    notas = []

    for _ in range(quantidade):
        razao, fantasia, cnpj, categoria, produtos = rng.choice(fornecedores)
        nome_faturado, cpf = rng.choice(faturados)
        numeros[cnpj] += rng.randint(1, 40)
        emissao = DATA_INICIAL + timedelta(days=rng.randrange(dias))

        itens = rng.sample(produtos, rng.randint(1, min(4, len(produtos))))
        total = 0.0

        for _descricao, _unidade, preco_min, preco_max, qtd_max in itens:
            quantidade_item = rng.randint(max(1, qtd_max // 10), qtd_max)
            preco = round(rng.uniform(preco_min, preco_max), 2)
            total += quantidade_item * preco

        total = round(total, 2)

        # ~40% a vista; o restante em 2 a 6 parcelas de 30 em 30 dias.
        qtd_parcelas = 1 if rng.random() < 0.4 else rng.randint(2, 6)
        prazo = 0 if qtd_parcelas == 1 else 30
        parcelas = [
            {
                "numero": numero,
                "dataVencimento": _data_br(
                    emissao + timedelta(days=prazo * numero)
                ),
                "valor": valor
            }
            for numero, valor in enumerate(
                _dividir(total, qtd_parcelas), start=1
            )
        ]

        notas.append({
            "fornecedor": {
                "razaoSocial": razao,
                "fantasia": fantasia,
                "cnpj": cnpj
            },
            "faturado": {"nomeCompleto": nome_faturado, "cpf": cpf},
            "numeroNotaFiscal": f"{numeros[cnpj]:09d}",
            "dataEmissao": _data_br(emissao),
            "descricaoProdutos": [item[0] for item in itens],
            "quantidadeParcelas": qtd_parcelas,
            "parcelas": parcelas,
            "valorTotal": total,
            "tiposDespesa": [categoria]
        })

    return notas


def _notas_existentes():
    with SessionLocal() as sessao:
        return set(sessao.execute(
            select(Pessoa.documento, MovimentoContas.numero_nota_fiscal)
            .join(
                Pessoa,
                Pessoa.id == MovimentoContas.id_fornecedor_cliente
            )
        ).all())


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--quantidade", type=int, default=200)
    parser.add_argument("--semente", type=int, default=2026)
    args = parser.parse_args()

    load_dotenv()
    configurar_banco(os.getenv("DATABASE_URL"))

    existentes = _notas_existentes()
    lancadas = 0

    for nota in gerar_notas(args.quantidade, args.semente):
        chave = (nota["fornecedor"]["cnpj"], nota["numeroNotaFiscal"])

        if chave in existentes:
            continue

        lancar_registro(nota)
        lancadas += 1

    print(
        f"{lancadas} nota(s) lan\u00e7ada(s); "
        f"{args.quantidade - lancadas} j\u00e1 existia(m)."
    )


if __name__ == "__main__":
    main()
