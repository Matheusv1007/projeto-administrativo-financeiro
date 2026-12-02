import copy
import io
import os
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

os.environ["DATABASE_URL"] = "sqlite://"

from google.genai import errors
from sqlalchemy import func, select

from app import app
from agents.agent1.manipulacao_dados import Agent1
from database import SessionLocal, configurar_banco
from database.modelos import (
    Classificacao,
    MovimentoContas,
    ParcelaContas,
    Pessoa
)
from services.lancamento_service import analisar_dados, lancar_registro
from services.rag_service import (
    atualizar_indice,
    buscar_semantica,
    buscar_simples,
    situacao_indice
)


NOTA = {
    "fornecedor": {
        "razaoSocial": "IGUA\u00c7U MAQUINAS LTDA",
        "fantasia": "IGUA\u00c7U",
        "cnpj": "11.111.111/0001-00"
    },
    "faturado": {
        "nomeCompleto": "BELTRANO DA SILVA",
        "cpf": "999.999.999-99"
    },
    "numeroNotaFiscal": "123",
    "dataEmissao": "10/10/2026",
    "descricaoProdutos": ["Filtro de \u00f3leo"],
    "quantidadeParcelas": 1,
    "parcelas": [
        {"numero": 1, "dataVencimento": "10/11/2026", "valor": None}
    ],
    "valorTotal": 350.5,
    "tiposDespesa": ["MANUTEN\u00c7\u00c3O E OPERA\u00c7\u00c3O"]
}


class BaseTestCase(unittest.TestCase):

    def setUp(self):
        app.config.update(
            TESTING=True,
            SECRET_KEY="segredo-de-teste",
            APP_USERNAME="professor",
            APP_PASSWORD="senha-teste"
        )

        self.engine = configurar_banco("sqlite://")
        self.client = app.test_client()

    def tearDown(self):
        self.engine.dispose()

    def fazer_login(self):
        return self.client.post(
            "/login",
            data={
                "usuario": "professor",
                "senha": "senha-teste"
            }
        )


class AppTestCase(BaseTestCase):

    def test_index_redireciona_para_login(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/login"))

    def test_extracao_sem_login_retorna_401(self):
        response = self.client.post("/extrair")

        self.assertEqual(response.status_code, 401)
        self.assertIn("sess\u00e3o", response.get_json()["erro"])

    def test_login_com_credenciais_invalidas(self):
        response = self.client.post(
            "/login",
            data={
                "usuario": "professor",
                "senha": "incorreta"
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Usu\u00e1rio ou senha inv\u00e1lidos.".encode(),
            response.data
        )

    def test_login_e_logout(self):
        response = self.fazer_login()

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/"))

        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Extrair Dados", response.data)

        response = self.client.post("/logout")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/login"))

    def test_extracao_exige_chave(self):
        self.fazer_login()

        response = self.client.post(
            "/extrair",
            data={
                "arquivo": (io.BytesIO(b"pdf"), "nota.pdf")
            },
            content_type="multipart/form-data"
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.get_json()["erro"],
            "Informe a chave da API Gemini."
        )

    @patch("app.Agent2")
    @patch("app.Agent1")
    def test_extracao_usa_chave_informada(
        self,
        agent1_mock,
        agent2_mock
    ):
        self.fazer_login()

        agent1_mock.return_value.extrair_dados.return_value = {
            "descricaoProdutos": ["Produto de teste"]
        }
        agent2_mock.return_value.classificar_despesa.return_value = [
            "ADMINISTRATIVAS"
        ]

        response = self.client.post(
            "/extrair",
            data={
                "api_key": "chave-temporaria",
                "arquivo": (io.BytesIO(b"pdf"), "nota.pdf")
            },
            content_type="multipart/form-data"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json()["dados"]["tiposDespesa"],
            ["ADMINISTRATIVAS"]
        )
        self.assertIn("analise", response.get_json())
        agent1_mock.assert_called_once_with(
            api_key="chave-temporaria"
        )
        agent2_mock.assert_called_once_with(
            api_key="chave-temporaria"
        )

        with self.client.session_transaction() as sessao:
            self.assertNotIn("api_key", sessao)


class LancamentoTestCase(BaseTestCase):

    def lancar(self, dados):
        return self.client.post("/lancar", json={"dados": dados})

    def contar(self, modelo):
        with SessionLocal() as sessao:
            return sessao.scalar(select(func.count()).select_from(modelo))

    def test_lancar_sem_login_retorna_401(self):
        response = self.lancar(NOTA)

        self.assertEqual(response.status_code, 401)

    def test_lancamento_cria_registros_e_consulta_passa_a_encontrar(self):
        analise = analisar_dados(NOTA)

        self.assertFalse(analise["fornecedor"]["existe"])
        self.assertFalse(analise["faturado"]["existe"])
        self.assertFalse(analise["despesas"][0]["existe"])

        self.fazer_login()
        response = self.lancar(NOTA)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json()["mensagem"],
            "Registro lan\u00e7ado com sucesso."
        )

        analise = analisar_dados(NOTA)

        with SessionLocal() as sessao:
            movimento = sessao.scalars(select(MovimentoContas)).one()

            self.assertEqual(movimento.tipo, "APAGAR")
            self.assertEqual(movimento.data_emissao, date(2026, 10, 10))
            self.assertEqual(movimento.valor_total, Decimal("350.50"))
            self.assertEqual(movimento.status, "ATIVO")

            fornecedor = movimento.fornecedor_cliente
            self.assertEqual(fornecedor.tipo, "CLIENTE-FORNECEDOR")
            self.assertEqual(fornecedor.documento, "11111111000100")
            self.assertEqual(fornecedor.status, "ATIVO")
            self.assertEqual(
                analise["fornecedor"],
                {
                    "razaoSocial": "IGUA\u00c7U MAQUINAS LTDA",
                    "documento": "11.111.111/0001-00",
                    "existe": True,
                    "id": fornecedor.id
                }
            )

            self.assertEqual(movimento.faturado.tipo, "FATURADO")
            self.assertEqual(
                analise["faturado"]["id"],
                movimento.faturado.id
            )

            [classificacao] = movimento.classificacoes
            self.assertEqual(classificacao.tipo, "DESPESA")
            self.assertEqual(
                analise["despesas"],
                [{
                    "descricao": "MANUTEN\u00c7\u00c3O E OPERA\u00c7\u00c3O",
                    "existe": True,
                    "id": classificacao.id
                }]
            )

            [parcela] = movimento.parcelas
            self.assertEqual(parcela.identificacao, "\u00daNICA")
            self.assertEqual(parcela.data_vencimento, date(2026, 11, 10))
            self.assertEqual(parcela.valor_parcela, Decimal("350.50"))

    def test_novo_lancamento_reutiliza_cadastros_existentes(self):
        self.fazer_login()

        self.assertEqual(self.lancar(NOTA).status_code, 200)
        self.assertEqual(self.lancar(NOTA).status_code, 200)

        self.assertEqual(self.contar(Pessoa), 2)
        self.assertEqual(self.contar(Classificacao), 1)
        self.assertEqual(self.contar(MovimentoContas), 2)

    def test_parcelas_com_vencimentos_distintos(self):
        nota = copy.deepcopy(NOTA)
        nota["parcelas"] = [
            {"numero": 1, "dataVencimento": "10/11/2026", "valor": 175.25},
            {"numero": 2, "dataVencimento": "10/12/2026", "valor": 175.25}
        ]

        self.fazer_login()
        self.assertEqual(self.lancar(nota).status_code, 200)

        with SessionLocal() as sessao:
            parcelas = sessao.scalars(
                select(ParcelaContas).order_by(ParcelaContas.id)
            ).all()

        self.assertEqual(
            [
                (p.identificacao, p.data_vencimento, p.valor_parcela)
                for p in parcelas
            ],
            [
                ("1/2", date(2026, 11, 10), Decimal("175.25")),
                ("2/2", date(2026, 12, 10), Decimal("175.25"))
            ]
        )

    def test_nota_a_vista_sem_duplicatas_vence_na_emissao(self):
        nota = copy.deepcopy(NOTA)
        nota["parcelas"] = []

        self.fazer_login()
        self.assertEqual(self.lancar(nota).status_code, 200)

        with SessionLocal() as sessao:
            parcela = sessao.scalars(select(ParcelaContas)).one()

        self.assertEqual(
            (parcela.identificacao, parcela.data_vencimento,
             parcela.valor_parcela),
            ("\u00daNICA", date(2026, 10, 10), Decimal("350.50"))
        )

    def test_sem_classificacao_nao_lanca_nada(self):
        nota = copy.deepcopy(NOTA)
        nota["tiposDespesa"] = []

        self.fazer_login()
        response = self.lancar(nota)

        self.assertEqual(response.status_code, 400)
        self.assertIn(
            "classifica\u00e7\u00e3o da despesa",
            response.get_json()["erro"]
        )
        self.assertEqual(self.contar(Pessoa), 0)
        self.assertEqual(self.contar(MovimentoContas), 0)


class ExtracaoParcelasTestCase(unittest.TestCase):

    def extrair(self, retorno_gemini):
        with patch(
            "agents.agent1.manipulacao_dados.GeminiService"
        ) as gemini_mock:
            gemini_mock.return_value.gerar_json_com_pdf.return_value = (
                retorno_gemini
            )
            return Agent1(api_key="chave").extrair_dados(b"pdf")

    def nota_extraida(self, parcelas):
        return {
            "fornecedor": {"razaoSocial": "X", "fantasia": None,
                           "cnpj": None},
            "faturado": {"nomeCompleto": "Y", "cpf": None},
            "numeroNotaFiscal": "1",
            "dataEmissao": "20/10/2026",
            "descricaoProdutos": ["OLEO DIESEL S10"],
            "quantidadeParcelas": 0,
            "parcelas": parcelas,
            "valorTotal": 5776.0
        }

    def test_nota_sem_duplicatas_mostra_parcela_unica_no_json(self):
        dados = self.extrair(self.nota_extraida([]))

        self.assertEqual(dados["quantidadeParcelas"], 1)
        self.assertEqual(
            dados["parcelas"],
            [{"numero": 1, "dataVencimento": "20/10/2026",
              "valor": 5776.0}]
        )

    def test_duplicatas_sao_renumeradas_e_mantidas(self):
        dados = self.extrair(self.nota_extraida([
            {"numero": 7, "dataVencimento": "10/11/2026", "valor": 2888.0},
            {"numero": 8, "dataVencimento": "10/12/2026", "valor": 2888.0}
        ]))

        self.assertEqual(dados["quantidadeParcelas"], 2)
        self.assertEqual(
            [(p["numero"], p["dataVencimento"]) for p in dados["parcelas"]],
            [(1, "10/11/2026"), (2, "10/12/2026")]
        )


class CadastrosTestCase(BaseTestCase):

    URL = "/pessoas/clientes-fornecedores"

    def setUp(self):
        super().setUp()
        self.fazer_login()

    def criar_pessoa(self, razao_social, documento):
        return self.client.post(
            self.URL + "/novo",
            data={"razao_social": razao_social, "documento": documento}
        )

    def status_da_pessoa(self, razao_social):
        with SessionLocal() as sessao:
            return sessao.scalars(
                select(Pessoa.status)
                .where(Pessoa.razao_social == razao_social)
            ).one()

    def test_cadastros_exigem_login(self):
        self.client.post("/logout")

        response = self.client.get(self.URL + "?todos=1")

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/login"))

    def test_tabela_inicia_vazia_e_todos_traz_somente_ativos(self):
        self.criar_pessoa("ALFA LTDA", "11.111.111/0001-11")
        self.criar_pessoa("BETA LTDA", "22.222.222/0001-22")
        self.assertEqual(self.status_da_pessoa("ALFA LTDA"), "ATIVO")

        with SessionLocal() as sessao:
            beta = sessao.scalars(
                select(Pessoa.id).where(Pessoa.razao_social == "BETA LTDA")
            ).one()

        self.client.post(f"{self.URL}/{beta}/excluir")

        inicial = self.client.get(self.URL).get_data(as_text=True)
        todos = self.client.get(self.URL + "?todos=1").get_data(as_text=True)

        self.assertNotIn("ALFA LTDA", inicial)
        self.assertIn("ALFA LTDA", todos)
        self.assertNotIn("BETA LTDA", todos)

    def test_excluir_inativa_e_reativar_volta_a_ativo(self):
        self.criar_pessoa("ALFA LTDA", "11.111.111/0001-11")

        with SessionLocal() as sessao:
            alfa = sessao.scalars(select(Pessoa.id)).one()

        self.client.post(f"{self.URL}/{alfa}/excluir")

        self.assertEqual(self.contar_pessoas(), 1)
        self.assertEqual(self.status_da_pessoa("ALFA LTDA"), "INATIVO")

        busca = self.client.get(self.URL + "?q=alfa").get_data(as_text=True)
        self.assertIn("Reativar", busca)

        self.client.post(f"{self.URL}/{alfa}/reativar")

        self.assertEqual(self.status_da_pessoa("ALFA LTDA"), "ATIVO")

    def contar_pessoas(self):
        with SessionLocal() as sessao:
            return sessao.scalar(select(func.count()).select_from(Pessoa))

    def test_busca_exige_todos_os_termos(self):
        self.criar_pessoa("ALFA COMERCIO LTDA", "11.111.111/0001-11")
        self.criar_pessoa("ALFA SERVICOS LTDA", "22.222.222/0001-22")

        pagina = self.client.get(
            self.URL + "?q=alfa+22222222"
        ).get_data(as_text=True)

        self.assertIn("ALFA SERVICOS LTDA", pagina)
        self.assertNotIn("ALFA COMERCIO LTDA", pagina)

    def test_conta_com_parcelas_de_vencimento_repetido_e_recusada(self):
        self.criar_pessoa("ALFA LTDA", "11.111.111/0001-11")
        self.client.post(
            "/pessoas/faturados/novo",
            data={"razao_social": "FULANO", "documento": ""}
        )
        self.client.post(
            "/classificacoes/tipos-despesa/novo",
            data={"descricao": "ADMINISTRATIVAS"}
        )

        with SessionLocal() as sessao:
            fornecedor, faturado = sessao.scalars(
                select(Pessoa.id).order_by(Pessoa.id)
            ).all()
            despesa = sessao.scalars(select(Classificacao.id)).one()

        dados = {
            "id_pessoa": fornecedor,
            "id_faturado": faturado,
            "valor_total": "200.00",
            "classificacoes": [despesa],
            "parcela_vencimento": ["2026-11-10", "2026-11-10"],
            "parcela_valor": ["100.00", "100.00"]
        }

        response = self.client.post("/contas/pagar/novo", data=dados)

        self.assertIn(
            "datas de vencimento distintas",
            response.get_data(as_text=True)
        )
        self.assertEqual(self.contar_movimentos(), 0)

        dados["parcela_vencimento"] = ["2026-11-10", "2026-12-10"]
        response = self.client.post("/contas/pagar/novo", data=dados)

        self.assertEqual(response.status_code, 302)

        with SessionLocal() as sessao:
            movimento = sessao.scalars(select(MovimentoContas)).one()

            self.assertEqual(movimento.tipo, "APAGAR")
            self.assertEqual(movimento.status, "ATIVO")
            self.assertEqual(
                [p.identificacao for p in movimento.parcelas],
                ["1/2", "2/2"]
            )

    def contar_movimentos(self):
        with SessionLocal() as sessao:
            return sessao.scalar(
                select(func.count()).select_from(MovimentoContas)
            )


def embedding_falso(textos, tipo_tarefa=None):
    """Vetores previsiveis: eixo 0 = combustivel, 1 = filtro, 2 = outros."""

    vetores = []

    for texto in textos:
        texto = texto.upper()

        if "DIESEL" in texto or "COMBUST" in texto:
            vetores.append([1.0, 0.0, 0.1])
        elif "FILTRO" in texto:
            vetores.append([0.0, 1.0, 0.1])
        else:
            vetores.append([0.0, 0.0, 1.0])

    return vetores


class ConsultaRagTestCase(BaseTestCase):

    def setUp(self):
        super().setUp()

        diesel = copy.deepcopy(NOTA)
        diesel["fornecedor"] = {
            "razaoSocial": "POSTO TREVO COMBUSTIVEIS LTDA",
            "fantasia": None,
            "cnpj": "22.222.222/0001-00"
        }
        diesel["numeroNotaFiscal"] = "900191"
        diesel["descricaoProdutos"] = ["OLEO DIESEL S10"]

        inativa = copy.deepcopy(diesel)
        inativa["numeroNotaFiscal"] = "555"

        self.id_filtro = lancar_registro(NOTA)
        self.id_diesel = lancar_registro(diesel)
        id_inativa = lancar_registro(inativa)

        with SessionLocal.begin() as sessao:
            sessao.get(MovimentoContas, id_inativa).status = "INATIVO"

    def perguntar(self, **corpo):
        corpo = {"api_key": "chave", "modo": "simples", **corpo}
        return self.client.post("/consulta/perguntar", json=corpo)

    def test_busca_simples_encontra_palavras_e_ignora_inativas(self):
        fontes = buscar_simples("Quais notas t\u00eam diesel?")

        self.assertEqual([f["id"] for f in fontes], [self.id_diesel])
        self.assertEqual(fontes[0]["numeroNotaFiscal"], "900191")
        self.assertIn("OLEO DIESEL S10", fontes[0]["texto"])

        # Sem palavra literal em comum, a busca simples nao acha nada.
        self.assertEqual(buscar_simples("combust\u00edvel para os tratores"), [])

    def test_indice_so_reindexa_contas_novas_ou_alteradas(self):
        self.assertEqual(atualizar_indice(embedding_falso), 2)
        self.assertEqual(atualizar_indice(embedding_falso), 0)
        self.assertEqual(situacao_indice()["pendentes"], 0)

        with SessionLocal.begin() as sessao:
            sessao.get(MovimentoContas, self.id_filtro).descricao = "PNEU"

        self.assertEqual(situacao_indice()["pendentes"], 1)
        self.assertEqual(atualizar_indice(embedding_falso), 1)

    @patch("services.rag_service.LOTE_EMBEDDINGS", 1)
    def test_limite_do_gemini_mantem_lotes_ja_indexados(self):
        chamadas = []

        def gerar(textos):
            chamadas.append(textos)

            if len(chamadas) == 2:
                raise errors.ClientError(429, {"error": {"message": "quota"}})

            return embedding_falso(textos)

        with self.assertRaises(errors.ClientError):
            atualizar_indice(gerar)

        self.assertEqual(situacao_indice()["indexadas"], 1)
        self.assertEqual(atualizar_indice(embedding_falso), 1)

    def test_busca_semantica_ordena_por_similaridade(self):
        atualizar_indice(embedding_falso)

        [vetor] = embedding_falso(["combust\u00edvel para as m\u00e1quinas"])
        fontes = buscar_semantica(vetor)

        self.assertEqual(
            [f["id"] for f in fontes],
            [self.id_diesel, self.id_filtro]
        )
        self.assertGreater(fontes[0]["pontuacao"], fontes[1]["pontuacao"])

    def test_consulta_exige_login(self):
        self.assertEqual(self.perguntar(pergunta="diesel").status_code, 401)

    def test_consulta_valida_chave_e_modo(self):
        self.fazer_login()

        self.assertEqual(
            self.perguntar(pergunta="diesel", api_key="").status_code, 400
        )
        self.assertEqual(
            self.perguntar(pergunta="diesel", modo="outro").status_code, 400
        )

    @patch("agents.agent3.consulta_rag.GeminiService")
    def test_consulta_semantica_envia_contas_recuperadas_ao_gemini(
        self,
        gemini_mock
    ):
        gemini = gemini_mock.return_value
        gemini.gerar_embeddings.side_effect = embedding_falso
        gemini.gerar_texto.return_value = "Conta #2, NF 900191."

        self.fazer_login()
        response = self.perguntar(
            pergunta="combust\u00edvel para as m\u00e1quinas",
            modo="semantico"
        )

        self.assertEqual(response.status_code, 200)
        resultado = response.get_json()
        self.assertEqual(resultado["resposta"], "Conta #2, NF 900191.")
        self.assertEqual(resultado["fontes"][0]["id"], self.id_diesel)

        prompt = gemini.gerar_texto.call_args.args[0]
        self.assertIn("OLEO DIESEL S10", prompt)
        self.assertIn("combust\u00edvel para as m\u00e1quinas", prompt)

    @patch("agents.agent3.consulta_rag.GeminiService")
    def test_gemini_sobrecarregado_nao_culpa_a_chave(self, gemini_mock):
        gemini_mock.return_value.gerar_texto.side_effect = errors.ServerError(
            503, {"error": {"message": "overloaded"}}
        )

        self.fazer_login()
        response = self.perguntar(pergunta="diesel")

        self.assertEqual(response.status_code, 500)
        self.assertIn("sobrecarregado", response.get_json()["erro"])


if __name__ == "__main__":
    unittest.main()
