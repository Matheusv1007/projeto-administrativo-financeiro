import os
import secrets
import subprocess
import time
from functools import wraps

from flask import (
    Flask,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for
)

from google.genai import errors

from agents.agent1.manipulacao_dados import Agent1
from agents.agent2.classificacao import Agent2
from agents.agent3.consulta_rag import MODOS, Agent3
from cadastros import cadastros
from database import configurar_banco
from services.lancamento_service import (
    DadosInvalidos,
    analisar_dados,
    lancar_registro
)
from services.rag_service import situacao_indice


app = Flask(__name__)

app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024
app.config["SECRET_KEY"] = (
    os.getenv("SECRET_KEY") or secrets.token_hex(32)
)
app.config["APP_USERNAME"] = os.getenv("APP_USERNAME")
app.config["APP_PASSWORD"] = os.getenv("APP_PASSWORD")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

configurar_banco(os.getenv("DATABASE_URL"))

app.register_blueprint(cadastros)

ROTAS_JSON = (
    "/extrair",
    "/lancar",
    "/consulta/perguntar",
    "/consulta/indice"
)

TAMANHO_MAXIMO_PERGUNTA = 500

REPOSITORIO_GITHUB = (
    "https://github.com/Matheusv1007/projeto-administrativo-financeiro"
)


def codigo_ultima_atualizacao():
    """
    Commit publicado no GitHub que esta em execucao.
    No Render vem de RENDER_GIT_COMMIT; localmente, do git.
    """

    codigo = os.getenv("RENDER_GIT_COMMIT")

    if codigo:
        return codigo

    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            capture_output=True,
            text=True,
            check=True
        ).stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


ULTIMA_ATUALIZACAO = codigo_ultima_atualizacao()


def login_obrigatorio(funcao):
    """Protege rotas que exigem uma sessao autenticada."""

    @wraps(funcao)
    def funcao_protegida(*args, **kwargs):
        if not session.get("autenticado"):
            if request.path in ROTAS_JSON:
                return jsonify({
                    "erro": "Sua sess\u00e3o expirou. Fa\u00e7a login novamente."
                }), 401

            return redirect(url_for("login"))

        return funcao(*args, **kwargs)

    return funcao_protegida


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("autenticado"):
        return redirect(url_for("index"))

    erro = None

    if request.method == "POST":
        usuario_configurado = app.config.get("APP_USERNAME")
        senha_configurada = app.config.get("APP_PASSWORD")

        if not usuario_configurado or not senha_configurada:
            erro = (
                "O acesso ainda n\u00e3o foi configurado. "
                "Defina APP_USERNAME e APP_PASSWORD."
            )
        else:
            usuario = request.form.get("usuario", "").strip()
            senha = request.form.get("senha", "")

            usuario_valido = secrets.compare_digest(
                usuario,
                usuario_configurado
            )
            senha_valida = secrets.compare_digest(
                senha,
                senha_configurada
            )

            if usuario_valido and senha_valida:
                session.clear()
                session["autenticado"] = True
                session["usuario"] = usuario

                return redirect(url_for("index"))

            erro = "Usu\u00e1rio ou senha inv\u00e1lidos."

    return render_template(
        "login.html",
        erro=erro
    )


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()

    return redirect(url_for("login"))


@app.route("/")
@login_obrigatorio
def index():
    return render_template(
        "index.html",
        ultima_atualizacao=ULTIMA_ATUALIZACAO,
        repositorio=REPOSITORIO_GITHUB
    )


@app.route("/extrair", methods=["POST"])
@login_obrigatorio
def extrair():
    api_key = request.form.get("api_key", "").strip()

    if not api_key:
        return jsonify({
            "erro": "Informe a chave da API Gemini."
        }), 400

    if "arquivo" not in request.files:
        return jsonify({
            "erro": "Nenhum arquivo foi enviado."
        }), 400

    arquivo = request.files["arquivo"]

    if not arquivo.filename:
        return jsonify({
            "erro": "Nenhum arquivo foi selecionado."
        }), 400

    if not arquivo.filename.lower().endswith(".pdf"):
        return jsonify({
            "erro": "O arquivo deve estar no formato PDF."
        }), 400

    try:
        pdf_bytes = arquivo.read()

        agent1 = Agent1(
            api_key=api_key
        )

        dados = agent1.extrair_dados(
            pdf_bytes
        )

        agent2 = Agent2(
            api_key=api_key
        )

        dados["tiposDespesa"] = (
            agent2.classificar_despesa(
                dados["descricaoProdutos"]
            )
        )

    except Exception:
        return jsonify({
            "erro": (
                "N\u00e3o foi poss\u00edvel processar a nota fiscal. "
                "Verifique a chave informada e tente novamente."
            )
        }), 500

    try:
        analise = analisar_dados(dados)
    except Exception:
        return jsonify({
            "erro": "N\u00e3o foi poss\u00edvel consultar o banco de dados."
        }), 500

    return jsonify({
        "dados": dados,
        "analise": analise
    })


@app.route("/lancar", methods=["POST"])
@login_obrigatorio
def lancar():
    corpo = request.get_json(silent=True)
    dados = corpo.get("dados") if isinstance(corpo, dict) else None

    if not isinstance(dados, dict):
        return jsonify({
            "erro": "Nenhum dado extra\u00eddo foi enviado."
        }), 400

    try:
        lancar_registro(dados)
    except DadosInvalidos as erro:
        return jsonify({
            "erro": str(erro)
        }), 400
    except Exception:
        return jsonify({
            "erro": "N\u00e3o foi poss\u00edvel lan\u00e7ar o registro."
        }), 500

    return jsonify({
        "mensagem": "Registro lan\u00e7ado com sucesso."
    })


def mensagem_erro_gemini(erro):
    """Explica ao usuario por que a chamada ao Gemini falhou."""

    codigo = getattr(erro, "code", None)

    if isinstance(erro, errors.APIError) and codigo in (429, 503):
        return (
            "O Gemini est\u00e1 sobrecarregado ou atingiu o limite de "
            "uso. Aguarde alguns instantes e tente novamente."
        )

    if isinstance(erro, errors.APIError) and codigo in (400, 401, 403):
        return (
            "A chave da API Gemini foi recusada. "
            "Verifique a chave informada."
        )

    return "N\u00e3o foi poss\u00edvel concluir a consulta. Tente novamente."


@app.route("/consulta")
@login_obrigatorio
def consulta():
    return render_template("consulta.html")


@app.route("/consulta/perguntar", methods=["POST"])
@login_obrigatorio
def perguntar():
    corpo = request.get_json(silent=True)
    corpo = corpo if isinstance(corpo, dict) else {}

    api_key = str(corpo.get("api_key") or "").strip()
    pergunta = str(corpo.get("pergunta") or "").strip()
    modo = corpo.get("modo")

    if not api_key:
        return jsonify({"erro": "Informe a chave da API Gemini."}), 400

    if not pergunta:
        return jsonify({"erro": "Digite uma pergunta."}), 400

    if len(pergunta) > TAMANHO_MAXIMO_PERGUNTA:
        return jsonify({
            "erro": (
                "A pergunta deve ter no m\u00e1ximo "
                f"{TAMANHO_MAXIMO_PERGUNTA} caracteres."
            )
        }), 400

    if modo not in MODOS:
        return jsonify({"erro": "Escolha a forma de busca."}), 400

    inicio = time.perf_counter()

    try:
        resultado = Agent3(api_key=api_key).consultar(pergunta, modo)
    except Exception as erro:
        return jsonify({"erro": mensagem_erro_gemini(erro)}), 500

    resultado["tempo"] = round(time.perf_counter() - inicio, 1)

    return jsonify(resultado)


@app.route("/consulta/indice", methods=["GET", "POST"])
@login_obrigatorio
def indice():
    if request.method == "POST":
        corpo = request.get_json(silent=True)
        corpo = corpo if isinstance(corpo, dict) else {}
        api_key = str(corpo.get("api_key") or "").strip()

        if not api_key:
            return jsonify({"erro": "Informe a chave da API Gemini."}), 400

        try:
            Agent3(api_key=api_key).indexar()
        except Exception as erro:
            return jsonify({"erro": mensagem_erro_gemini(erro)}), 500

    return jsonify(situacao_indice())


if __name__ == "__main__":
    app.run(
        debug=True
    )
