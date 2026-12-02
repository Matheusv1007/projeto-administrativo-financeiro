"""
Gera os embeddings de todas as contas ativas (indice da busca
semantica). Quando o Gemini recusa por limite de uso por minuto,
espera e continua ate indexar tudo.

Uso:
    python -m scripts.indexar_embeddings

Usa GEMINI_API_KEY e o banco de DATABASE_URL (.env). Sem DATABASE_URL,
usa o SQLite local.
"""

import os
import time

from dotenv import load_dotenv
from google.genai import errors

from agents.agent3.consulta_rag import Agent3
from database import configurar_banco
from services.rag_service import situacao_indice


ESPERA_LIMITE = 60


def main():
    load_dotenv()
    configurar_banco(os.getenv("DATABASE_URL"))

    agente = Agent3()

    while True:
        try:
            agente.indexar()
            break
        except errors.APIError as erro:
            if erro.code != 429:
                raise

            print(
                f"Limite de uso do Gemini atingido "
                f"({situacao_indice()['pendentes']} pendente(s)). "
                f"Nova tentativa em {ESPERA_LIMITE} s...",
                flush=True
            )
            time.sleep(ESPERA_LIMITE)

    situacao = situacao_indice()
    print(
        f"\u00cdndice atualizado: {situacao['indexadas']} de "
        f"{situacao['contas']} conta(s) ativa(s)."
    )


if __name__ == "__main__":
    main()
