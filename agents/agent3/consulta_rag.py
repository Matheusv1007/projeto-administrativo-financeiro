from google.genai import errors

from services.gemini_service import GeminiService
from services.rag_service import (
    atualizar_indice,
    buscar_semantica,
    buscar_simples
)


MODO_SIMPLES = "simples"
MODO_SEMANTICO = "semantico"
MODOS = (MODO_SIMPLES, MODO_SEMANTICO)

SEM_RESULTADO = (
    "Nenhuma conta foi encontrada para essa pergunta. "
    "Tente outras palavras ou use a busca semântica."
)


class Agent3:
    """
    Agente responsável pela consulta com RAG
    (Retrieval-Augmented Generation):

    1. Retrieval: recupera as contas relevantes no banco
       (busca simples por palavras ou busca semântica por embeddings);
    2. Augmentation: injeta as contas recuperadas no prompt;
    3. Generation: o Gemini escreve a resposta com base nelas.
    """

    def __init__(self, api_key=None):
        self.gemini = GeminiService(
            api_key=api_key
        )

    def consultar(self, pergunta, modo):
        if modo == MODO_SEMANTICO:
            fontes = self._recuperar_semantico(pergunta)
        else:
            fontes = buscar_simples(pergunta)

        return {
            "resposta": self._gerar_resposta(pergunta, fontes),
            "fontes": fontes
        }

    def indexar(self):
        """Gera os embeddings das contas novas ou alteradas."""

        return atualizar_indice(
            lambda textos: self.gemini.gerar_embeddings(
                textos,
                "RETRIEVAL_DOCUMENT"
            )
        )

    def _recuperar_semantico(self, pergunta):
        # Mantém o índice atualizado antes de comparar. Se o Gemini
        # recusar por limite de uso, busca no que já está indexado.
        erro_indice = None

        try:
            self.indexar()
        except errors.APIError as erro:
            if erro.code != 429:
                raise

            erro_indice = erro

        [vetor] = self.gemini.gerar_embeddings(
            [pergunta],
            "RETRIEVAL_QUERY"
        )
        fontes = buscar_semantica(vetor)

        if not fontes and erro_indice:
            raise erro_indice

        return fontes

    def _gerar_resposta(self, pergunta, fontes):
        if not fontes:
            return SEM_RESULTADO

        contas = "\n".join(fonte["texto"] for fonte in fontes)

        prompt = f"""
        Você é um assistente de gestão financeira de uma propriedade
        rural. Responda à pergunta do usuário usando SOMENTE as contas
        abaixo, recuperadas do banco de dados do sistema.

        REGRAS:

        1. Não invente informações. Se as contas não tiverem a
           resposta, diga: "Não encontrei essa informação nas contas
           consultadas."

        2. Ao citar uma conta, informe o número dela (ex.: #12) e o
           número da nota fiscal.

        3. Valores em reais no formato brasileiro (ex.: R$ 1.234,56).

        4. Em somas ou contagens, considere apenas as contas listadas,
           calcule com a execução de código (Python) e informe quantas
           contas foram consideradas.

        5. Ignore contas listadas que não tenham relação com a
           pergunta.

        6. Responda em português, em texto simples, sem markdown.
           Para listas, use linhas começando com "- ".

        CONTAS RECUPERADAS ({len(fontes)}):
        {contas}

        PERGUNTA:
        {pergunta}
        """

        return self.gemini.gerar_texto(prompt)
