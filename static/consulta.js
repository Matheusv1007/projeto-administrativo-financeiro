const formConsulta = document.getElementById("formConsulta");
const perguntaInput = document.getElementById("pergunta");
const contador = document.getElementById("contador");
const apiKeyInput = document.getElementById("apiKey");
const botaoConsultar = document.getElementById("botaoConsultar");
const statusConsulta = document.getElementById("statusConsulta");
const explicacaoModo = document.getElementById("explicacaoModo");
const botaoIndice = document.getElementById("botaoIndice");
const statusIndice = document.getElementById("statusIndice");
const respostas = document.getElementById("respostas");
const semRespostas = document.getElementById("semRespostas");
const botaoLimpar = document.getElementById("botaoLimpar");

const MODOS = {
    simples: {
        rotulo: "RAG Simples",
        explicacao:
            "Busca literal: procura as palavras da pergunta no fornecedor, " +
            "faturado, produtos, classifica\u00e7\u00e3o, n\u00famero da nota e datas. " +
            "As contas com mais palavras encontradas v\u00e3o para o Gemini."
    },
    semantico: {
        rotulo: "RAG Embeddings",
        explicacao:
            "Busca pelo sentido: a pergunta vira um vetor (embedding) e \u00e9 " +
            "comparada com o vetor de cada conta por similaridade de cosseno. " +
            "Ex.: \u201ccombust\u00edvel para as m\u00e1quinas\u201d encontra \u00f3leo diesel."
    }
};

function modoSelecionado() {
    return formConsulta.querySelector("input[name=modo]:checked").value;
}

function mostrarStatus(elemento, texto, classe = "") {
    elemento.textContent = texto;
    elemento.className = `status-chave ${classe}`.trim();
}

function elemento(tag, classe, texto) {
    const item = document.createElement(tag);

    if (classe) {
        item.className = classe;
    }

    if (texto !== undefined) {
        item.textContent = texto;
    }

    return item;
}

async function enviar(url, opcoes) {
    const response = await fetch(url, opcoes);

    if (response.status === 401) {
        window.location.href = "/login";
        return null;
    }

    const dados = await response.json();

    if (!response.ok) {
        throw new Error(dados.erro || "Erro na requisi\u00e7\u00e3o.");
    }

    return dados;
}

function mostrarIndice(indice) {
    document.getElementById("indiceContas").textContent = indice.contas;
    document.getElementById("indiceIndexadas").textContent = indice.indexadas;
    document.getElementById("indicePendentes").textContent = indice.pendentes;
}

async function carregarIndice() {
    try {
        const indice = await enviar("/consulta/indice");

        if (indice) {
            mostrarIndice(indice);
        }
    } catch (erro) {
        mostrarStatus(statusIndice, erro.message, "status-chave-erro");
    }
}

function celulaPontuacao(modo, pontuacao) {
    const celula = elemento("td", "text-nowrap");

    if (modo === "simples") {
        celula.textContent =
            `${pontuacao} palavra${pontuacao === 1 ? "" : "s"}`;
        return celula;
    }

    const barra = elemento("div", "progress pontuacao-barra");
    const preenchimento = elemento("div", "progress-bar");

    preenchimento.style.width = `${Math.max(0, pontuacao) * 100}%`;
    barra.append(preenchimento);

    celula.append(
        barra,
        elemento("small", "", pontuacao.toFixed(3).replace(".", ","))
    );

    return celula;
}

function tabelaFontes(modo, fontes) {
    const tabela = elemento("table", "table table-sm table-hover mb-0");
    const cabecalho = elemento("thead");
    const linhaCabecalho = elemento("tr");

    [
        "Conta",
        "Nota fiscal",
        "Fornecedor / Cliente",
        "Emiss\u00e3o",
        "Valor total",
        modo === "simples" ? "Pontua\u00e7\u00e3o" : "Similaridade (cosseno)"
    ].forEach((titulo) => linhaCabecalho.append(elemento("th", "", titulo)));

    cabecalho.append(linhaCabecalho);

    const corpo = elemento("tbody");

    fontes.forEach((fonte) => {
        const linha = elemento("tr");
        const conta = elemento("td");
        const link = elemento(
            "a",
            "",
            `${fonte.tipo === "pagar" ? "A pagar" : "A receber"} #${fonte.id}`
        );

        link.href = `/contas/${fonte.tipo}/${fonte.id}/editar`;
        link.target = "_blank";
        conta.append(link);

        linha.append(
            conta,
            elemento("td", "", fonte.numeroNotaFiscal || "-"),
            elemento("td", "", fonte.pessoa),
            elemento("td", "", fonte.dataEmissao),
            elemento("td", "text-nowrap", fonte.valorTotal),
            celulaPontuacao(modo, fonte.pontuacao)
        );
        corpo.append(linha);
    });

    tabela.append(cabecalho, corpo);

    const container = elemento("div", "table-responsive");
    container.append(tabela);

    return container;
}

function adicionarResposta(pergunta, modo, resultado) {
    const card = elemento("section", "card shadow-sm mb-4");
    const cabecalho = elemento("div", "card-header d-flex flex-wrap gap-2 align-items-center");

    cabecalho.append(
        elemento("span", "titulo-card me-auto", pergunta),
        elemento(
            "span",
            `badge ${modo === "simples" ? "text-bg-secondary" : "text-bg-primary"}`,
            MODOS[modo].rotulo
        ),
        elemento("span", "badge text-bg-light", `${resultado.fontes.length} conta(s)`),
        elemento("span", "badge text-bg-light", `${resultado.tempo} s`)
    );

    const corpo = elemento("div", "card-body");

    corpo.append(
        elemento("h4", "h6", "Resposta do Gemini"),
        elemento("div", "resposta-rag mb-3", resultado.resposta)
    );

    if (resultado.fontes.length) {
        corpo.append(
            elemento("h4", "h6", `Fontes consultadas (${resultado.fontes.length})`),
            tabelaFontes(modo, resultado.fontes)
        );
    }

    card.append(cabecalho, corpo);
    respostas.prepend(card);

    semRespostas.hidden = true;
    botaoLimpar.hidden = false;
}

formConsulta.querySelectorAll("input[name=modo]").forEach((radio) => {
    radio.addEventListener("change", () => {
        explicacaoModo.textContent = MODOS[modoSelecionado()].explicacao;
    });
});

perguntaInput.addEventListener("input", () => {
    contador.textContent = perguntaInput.value.length;
});

formConsulta.addEventListener("submit", async (event) => {
    event.preventDefault();

    const pergunta = perguntaInput.value.trim();
    const apiKey = apiKeyInput.value.trim();
    const modo = modoSelecionado();

    if (!pergunta || !apiKey) {
        mostrarStatus(
            statusConsulta,
            "Digite a pergunta e a chave da API Gemini.",
            "status-chave-erro"
        );
        return;
    }

    botaoConsultar.disabled = true;
    mostrarStatus(
        statusConsulta,
        modo === "semantico"
            ? "Gerando embeddings e consultando o Gemini..."
            : "Buscando contas e consultando o Gemini..."
    );

    try {
        const resultado = await enviar("/consulta/perguntar", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ pergunta, modo, api_key: apiKey })
        });

        if (!resultado) {
            return;
        }

        adicionarResposta(pergunta, modo, resultado);
        mostrarStatus(statusConsulta, "Consulta conclu\u00edda.", "status-chave-sucesso");
    } catch (erro) {
        mostrarStatus(statusConsulta, erro.message, "status-chave-erro");
    } finally {
        botaoConsultar.disabled = false;

        // A busca semantica indexa as contas pendentes antes de buscar.
        if (modo === "semantico") {
            carregarIndice();
        }
    }
});

botaoIndice.addEventListener("click", async () => {
    const apiKey = apiKeyInput.value.trim();

    if (!apiKey) {
        mostrarStatus(
            statusIndice,
            "Informe a chave da API Gemini no formul\u00e1rio acima.",
            "status-chave-erro"
        );
        apiKeyInput.focus();
        return;
    }

    botaoIndice.disabled = true;
    mostrarStatus(statusIndice, "Gerando embeddings das contas...");

    try {
        const indice = await enviar("/consulta/indice", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ api_key: apiKey })
        });

        if (indice) {
            mostrarIndice(indice);
            mostrarStatus(statusIndice, "\u00cdndice atualizado.", "status-chave-sucesso");
        }
    } catch (erro) {
        mostrarStatus(statusIndice, erro.message, "status-chave-erro");
        // Lotes gravados antes do erro continuam no indice.
        await carregarIndice();
    } finally {
        botaoIndice.disabled = false;
    }
});

botaoLimpar.addEventListener("click", () => {
    respostas.replaceChildren();
    semRespostas.hidden = false;
    botaoLimpar.hidden = true;
});

explicacaoModo.textContent = MODOS[modoSelecionado()].explicacao;
carregarIndice();
