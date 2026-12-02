"""
Recuperacao (Retrieval) da consulta com RAG.

Cada movimento (conta a pagar ou a receber) ativo vira um texto que
descreve a nota fiscal. Esse texto e usado de duas formas:

- busca simples: procura as palavras da pergunta no texto;
- busca semantica: compara o embedding da pergunta com o embedding
  de cada texto (similaridade por cosseno). Os embeddings ficam
  guardados na tabela embeddingmovimento (indice vetorial).
"""

import hashlib
import math
import re
import unicodedata
from array import array

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from database import SessionLocal
from database.modelos import (
    STATUS_ATIVO,
    TIPO_MOVIMENTO_APAGAR,
    EmbeddingMovimento,
    MovimentoContas
)
from services.gemini_service import MODELO_EMBEDDING
from services.lancamento_service import formatar_documento


LIMITE_SIMPLES = 20
LIMITE_SEMANTICO = 10

# Textos por requisicao de embeddings. No plano gratuito do Gemini
# cada texto conta como uma requisicao (limite de 100 por minuto).
LOTE_EMBEDDINGS = 50

# Palavras comuns em perguntas que nao ajudam a encontrar uma conta.
# "conta", "nota", "parcela"... aparecem em todos os textos.
PALAVRAS_IGNORADAS = {
    "a", "ao", "aos", "as", "com", "como", "da", "das", "de", "do",
    "dos", "e", "em", "entre", "eu", "foi", "foram", "ha", "isso",
    "isto", "mais", "me", "meu", "meus", "minha", "minhas", "na",
    "nas", "no", "nos", "o", "os", "ou", "para", "pela", "pelas",
    "pelo", "pelos", "por", "qual", "quais", "quando", "quanto",
    "quantos", "quantas", "que", "quem", "se", "sem", "ser", "sobre",
    "sua", "suas", "tem", "tenho", "teve", "um", "uma", "uns", "umas",
    "ja", "ate", "todas", "todos", "esse", "essa", "este", "esta",
    "aquele", "aquela", "existe", "existem", "liste", "listar",
    "mostre", "mostrar", "gastei", "gasto", "gastos", "paguei",
    "comprei", "compra", "compras", "total", "valor", "valores",
    "conta", "contas", "pagar", "receber", "nota", "notas", "fiscal",
    "fiscais", "parcela", "parcelas", "nf", "nfe"
}


def _normalizar(texto):
    """Minusculas e sem acentos, para comparar palavras."""

    texto = unicodedata.normalize("NFKD", texto.lower())

    return "".join(
        caractere
        for caractere in texto
        if not unicodedata.combining(caractere)
    )


def termos_da_pergunta(pergunta):
    termos = re.findall(r"[a-z0-9]+", _normalizar(pergunta))

    return list(dict.fromkeys(
        termo
        for termo in termos
        if termo not in PALAVRAS_IGNORADAS
        and (len(termo) >= 3 or termo.isdigit())
    ))


def _contem(texto, termo):
    if termo in texto:
        return True

    # Plural simples: "rolamentos" tambem encontra "rolamento".
    return len(termo) > 4 and termo.endswith("s") and termo[:-1] in texto


def _moeda(valor):
    if valor is None:
        return "valor não informado"

    texto = f"{valor:,.2f}"

    return "R$ " + texto.replace(",", "_").replace(".", ",").replace("_", ".")


def _data(valor):
    return valor.strftime("%d/%m/%Y") if valor else "sem data"


def _pessoa(rotulo, pessoa):
    texto = f"{rotulo}: {pessoa.razao_social}"

    if pessoa.fantasia:
        texto += f" ({pessoa.fantasia})"

    if pessoa.documento:
        tipo = "CNPJ" if len(pessoa.documento) == 14 else "CPF"
        texto += f", {tipo} {formatar_documento(pessoa.documento)}"

    return texto


def texto_movimento(movimento):
    """Texto que representa o movimento no prompt e no embedding."""

    a_pagar = movimento.tipo == TIPO_MOVIMENTO_APAGAR
    classificacoes = ", ".join(
        classificacao.descricao
        for classificacao in movimento.classificacoes
    )
    parcelas = "; ".join(
        f"{parcela.identificacao} vence {_data(parcela.data_vencimento)} "
        f"{_moeda(parcela.valor_parcela)}"
        for parcela in movimento.parcelas
    )

    return " | ".join([
        f"{'Conta a pagar' if a_pagar else 'Conta a receber'} "
        f"#{movimento.id}",
        f"Nota fiscal {movimento.numero_nota_fiscal or 'não informada'}",
        f"Emissão {_data(movimento.data_emissao)}",
        _pessoa(
            "Fornecedor" if a_pagar else "Cliente",
            movimento.fornecedor_cliente
        ),
        _pessoa("Faturado", movimento.faturado),
        f"Classificação: {classificacoes or 'não informada'}",
        "Produtos/serviços: "
        f"{movimento.descricao or 'não informados'}",
        f"Valor total: {_moeda(movimento.valor_total)}",
        f"Parcelas: {parcelas or 'não informadas'}"
    ])


def _fonte(movimento, texto, pontuacao):
    return {
        "id": movimento.id,
        "tipo": "pagar" if movimento.tipo == TIPO_MOVIMENTO_APAGAR
        else "receber",
        "numeroNotaFiscal": movimento.numero_nota_fiscal,
        "pessoa": movimento.fornecedor_cliente.razao_social,
        "dataEmissao": _data(movimento.data_emissao),
        "valorTotal": _moeda(movimento.valor_total),
        "pontuacao": pontuacao,
        "texto": texto
    }


def _movimentos_ativos(sessao):
    return sessao.scalars(
        select(MovimentoContas)
        .where(MovimentoContas.status == STATUS_ATIVO)
        .options(
            selectinload(MovimentoContas.fornecedor_cliente),
            selectinload(MovimentoContas.faturado),
            selectinload(MovimentoContas.classificacoes),
            selectinload(MovimentoContas.parcelas)
        )
        .order_by(
            MovimentoContas.data_emissao.desc(),
            MovimentoContas.id.desc()
        )
    ).all()


def buscar_simples(pergunta, limite=LIMITE_SIMPLES):
    """
    RAG simples: pontua cada conta pela quantidade de palavras da
    pergunta encontradas no seu texto (fornecedor, faturado,
    produtos, classificacao, numero da nota, datas...).
    """

    termos = termos_da_pergunta(pergunta)

    if not termos:
        return []

    with SessionLocal() as sessao:
        encontrados = []

        for movimento in _movimentos_ativos(sessao):
            texto = texto_movimento(movimento)
            normalizado = _normalizar(texto)
            pontuacao = sum(
                1 for termo in termos if _contem(normalizado, termo)
            )

            if pontuacao:
                encontrados.append((pontuacao, movimento, texto))

    # sorted e estavel: no empate, mantem as mais recentes primeiro.
    encontrados.sort(key=lambda item: item[0], reverse=True)

    return [
        _fonte(movimento, texto, pontuacao)
        for pontuacao, movimento, texto in encontrados[:limite]
    ]


def _hash(texto):
    return hashlib.sha256(
        f"{MODELO_EMBEDDING}\n{texto}".encode()
    ).hexdigest()


def _vetor(dados):
    vetor = array("f")
    vetor.frombytes(dados)

    return vetor


def _cosseno(a, b):
    produto = sum(x * y for x, y in zip(a, b))
    normas = math.sqrt(sum(x * x for x in a)) * math.sqrt(
        sum(y * y for y in b)
    )

    return produto / normas if normas else 0.0


def situacao_indice():
    """Quantas contas ativas existem e quantas estao indexadas."""

    with SessionLocal() as sessao:
        hashes = dict(sessao.execute(
            select(
                EmbeddingMovimento.id_movimento_contas,
                EmbeddingMovimento.hash_texto
            )
        ).all())
        movimentos = _movimentos_ativos(sessao)

        indexadas = sum(
            1
            for movimento in movimentos
            if hashes.get(movimento.id) == _hash(texto_movimento(movimento))
        )

    return {
        "contas": len(movimentos),
        "indexadas": indexadas,
        "pendentes": len(movimentos) - indexadas
    }


def atualizar_indice(gerar_embeddings):
    """
    Gera o embedding das contas novas ou alteradas desde a ultima
    indexacao. gerar_embeddings recebe uma lista de textos e devolve
    um vetor para cada texto. Retorna quantas contas foram indexadas.

    Cada lote e gravado na sua propria transacao: se o Gemini recusar
    um lote (ex.: limite por minuto), os anteriores ficam salvos.
    """

    with SessionLocal() as sessao:
        hashes = dict(sessao.execute(
            select(
                EmbeddingMovimento.id_movimento_contas,
                EmbeddingMovimento.hash_texto
            )
        ).all())
        pendentes = []

        for movimento in _movimentos_ativos(sessao):
            texto = texto_movimento(movimento)
            hash_texto = _hash(texto)

            if hashes.get(movimento.id) != hash_texto:
                pendentes.append((movimento.id, texto, hash_texto))

    for inicio in range(0, len(pendentes), LOTE_EMBEDDINGS):
        lote = pendentes[inicio:inicio + LOTE_EMBEDDINGS]
        vetores = gerar_embeddings([texto for _, texto, _ in lote])

        with SessionLocal.begin() as sessao:
            for (movimento_id, _, hash_texto), vetor in zip(lote, vetores):
                dados = array("f", vetor).tobytes()
                registro = sessao.get(EmbeddingMovimento, movimento_id)

                if registro is None:
                    sessao.add(EmbeddingMovimento(
                        id_movimento_contas=movimento_id,
                        hash_texto=hash_texto,
                        vetor=dados
                    ))
                else:
                    registro.hash_texto = hash_texto
                    registro.vetor = dados

    return len(pendentes)


def buscar_semantica(vetor_pergunta, limite=LIMITE_SEMANTICO):
    """
    RAG com embeddings: ordena as contas indexadas pela similaridade
    por cosseno entre o vetor da pergunta e o vetor de cada conta.
    """

    with SessionLocal() as sessao:
        vetores = {
            registro.id_movimento_contas: registro.vetor
            for registro in sessao.scalars(select(EmbeddingMovimento))
        }
        resultados = [
            (
                _cosseno(vetor_pergunta, _vetor(vetores[movimento.id])),
                movimento
            )
            for movimento in _movimentos_ativos(sessao)
            if movimento.id in vetores
        ]

    resultados.sort(key=lambda item: item[0], reverse=True)

    return [
        _fonte(movimento, texto_movimento(movimento), round(similaridade, 4))
        for similaridade, movimento in resultados[:limite]
    ]
