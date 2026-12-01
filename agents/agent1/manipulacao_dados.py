import re

from services.gemini_service import GeminiService


SCHEMA_NOTA_FISCAL = {
    "type": "object",

    "properties": {
        "fornecedor": {
            "type": "object",

            "properties": {
                "razaoSocial": {
                    "anyOf": [
                        {"type": "string"},
                        {"type": "null"}
                    ]
                },

                "fantasia": {
                    "anyOf": [
                        {"type": "string"},
                        {"type": "null"}
                    ]
                },

                "cnpj": {
                    "anyOf": [
                        {"type": "string"},
                        {"type": "null"}
                    ]
                }
            },

            "required": [
                "razaoSocial",
                "fantasia",
                "cnpj"
            ]
        },

        "faturado": {
            "type": "object",

            "properties": {
                "nomeCompleto": {
                    "anyOf": [
                        {"type": "string"},
                        {"type": "null"}
                    ]
                },

                "cpf": {
                    "anyOf": [
                        {"type": "string"},
                        {"type": "null"}
                    ]
                }
            },

            "required": [
                "nomeCompleto",
                "cpf"
            ]
        },

        "numeroNotaFiscal": {
            "anyOf": [
                {"type": "string"},
                {"type": "null"}
            ]
        },

        "dataEmissao": {
            "anyOf": [
                {"type": "string"},
                {"type": "null"}
            ]
        },

        "descricaoProdutos": {
            "type": "array",

            "items": {
                "type": "string"
            }
        },

        "quantidadeParcelas": {
            "type": "integer"
        },

        "parcelas": {
            "type": "array",

            "items": {
                "type": "object",

                "properties": {
                    "numero": {
                        "type": "integer"
                    },

                    "dataVencimento": {
                        "anyOf": [
                            {"type": "string"},
                            {"type": "null"}
                        ]
                    },

                    "valor": {
                        "anyOf": [
                            {"type": "number"},
                            {"type": "null"}
                        ]
                    }
                },

                "required": [
                    "numero",
                    "dataVencimento",
                    "valor"
                ]
            }
        },

        "valorTotal": {
            "anyOf": [
                {"type": "number"},
                {"type": "null"}
            ]
        }
    },

    "required": [
        "fornecedor",
        "faturado",
        "numeroNotaFiscal",
        "dataEmissao",
        "descricaoProdutos",
        "quantidadeParcelas",
        "parcelas",
        "valorTotal"
    ]
}


def normalizar_parcelas(dados):
    """
    Garante que o JSON da extracao sempre traga ao menos uma parcela,
    com a mesma regra usada no lancamento: nota a vista ou sem
    duplicatas vira uma parcela unica com o valor total da nota e
    vencimento na data de emissao.
    """

    parcelas = [
        parcela
        for parcela in dados.get("parcelas") or []
        if isinstance(parcela, dict)
    ]

    if not parcelas:
        parcelas = [{}]

    if len(parcelas) == 1:
        parcela = parcelas[0]

        if not parcela.get("dataVencimento"):
            parcela["dataVencimento"] = dados.get("dataEmissao")

        if parcela.get("valor") is None:
            parcela["valor"] = dados.get("valorTotal")

    dados["parcelas"] = [
        {
            "numero": numero,
            "dataVencimento": parcela.get("dataVencimento"),
            "valor": parcela.get("valor")
        }
        for numero, parcela in enumerate(parcelas, start=1)
    ]
    dados["quantidadeParcelas"] = len(dados["parcelas"])

    return dados


class Agent1:
    """
    Agente responsável pela extração dos dados da nota fiscal.
    """

    def __init__(self, api_key=None):
        self.gemini = GeminiService(
            api_key=api_key
        )

    def extrair_dados(self, pdf_bytes):

        prompt = """
        Você é um agente especializado na extração de dados
        de notas fiscais brasileiras.

        Analise exclusivamente o documento PDF enviado.

        Extraia:

        - Razão Social do fornecedor
        - Nome Fantasia do fornecedor
        - CNPJ do fornecedor
        - Nome completo do faturado/destinatário
        - CPF do faturado/destinatário
        - Número da Nota Fiscal
        - Data de Emissão
        - Descrição de todos os produtos
        - Parcelas com suas respectivas datas de vencimento e valores
        - Valor Total da Nota Fiscal

        REGRAS IMPORTANTES:

        1. Não invente informações.

        2. Quando uma informação não estiver presente no documento,
           retorne null (exceto parcelas, ver regra 9).

        3. Em descricaoProdutos, informe somente a descrição dos produtos.

        4. Não classifique a despesa. Essa responsabilidade pertence
           a outro agente.

        5. valorTotal deve representar o VALOR TOTAL DA NOTA,
           e não o valor total dos produtos.

        6. Datas devem permanecer no formato DD/MM/AAAA.

        7. Valores monetários devem ser números.

        8. O campo cpf deve conter somente CPF de pessoa física.
           Se o documento apresentar um CNPJ para o destinatário,
           retorne null no campo cpf.

        9. PARCELAS: procure no quadro "FATURA/DUPLICATAS" do DANFE
           (também pode aparecer como "FATURA", "DUPLICATAS",
           "CONDIÇÃO DE PAGAMENTO" ou "VENCIMENTO").
           Cada duplicata traz número, vencimento e valor, em
           formatos como "001: 17/10/2025 R$3.086,75;",
           "001/3 - 10/11/2026 - 1.500,00" ou
           "Nº 1 Venc. 10/11/2026 Valor 1.500,00".
           - Retorne uma parcela para cada duplicata, em ordem de
             vencimento, com numero sequencial 1, 2, 3...
           - Se a nota indicar pagamento à vista ou não tiver
             duplicatas, retorne exatamente uma parcela com
             numero 1, dataVencimento igual à data de emissão e
             valor igual ao valor total da nota.
           - quantidadeParcelas deve ser a quantidade de parcelas
             retornadas (nunca 0).
        """

        dados = self.gemini.gerar_json_com_pdf(
            pdf_bytes=pdf_bytes,
            prompt=prompt,
            schema=SCHEMA_NOTA_FISCAL
        )

        normalizar_parcelas(dados)

        # Validação adicional do CPF
        cpf = dados.get("faturado", {}).get("cpf")

        if cpf:
            # Remove ponto, traço e qualquer caractere
            # que não seja número.
            somente_numeros = re.sub(
                r"\D",
                "",
                cpf
            )

            # Um CPF possui 11 dígitos.
            # Se vier CNPJ, por exemplo, terá 14.
            if len(somente_numeros) != 11:
                dados["faturado"]["cpf"] = None

        return dados
