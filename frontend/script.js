const API_BASE_URL = (window.SCAAR_API_BASE_URL || "http://127.0.0.1:5000").replace(/\/$/, "");
let requestInProgress = false;

// Limiares de Alerta (os mesmos usados no backend/literatura)
const LIMITE_ALERTA = 80.0;
const LIMITE_CRITICO = 95.0;
const PENDING_LOGS_KEY = "scaar_pending_frontend_logs";

function numero(valor, casas = 1) {
    if (valor === null || valor === undefined || valor === "") return "N/D";
    const n = Number(valor);
    return Number.isFinite(n) ? n.toLocaleString("pt-BR", { minimumFractionDigits: 0, maximumFractionDigits: casas }) : "N/D";
}

function dataHora(valor) {
    if (!valor) return "Sem registro";
    const data = new Date(String(valor).replace(" ", "T"));
    return Number.isNaN(data.getTime()) ? String(valor) : data.toLocaleString("pt-BR");
}

function toggleMachine(element) {
    const container = element.closest('.machine-container');
    container.classList.toggle('expanded');
    const btn = container.querySelector('.toggle-btn');
    btn.textContent = container.classList.contains('expanded') ? 'Recolher ▲' : 'Expandir ▼';
}

function minimizarTodasAsMaquinas(container) {
    const cartoes = container.querySelectorAll('.machine-container');
    cartoes.forEach(cartao => {
        cartao.classList.remove('expanded');
        const btn = cartao.querySelector('.toggle-btn');
        if (btn) btn.textContent = 'Expandir ▼';
    });
}

function setTxt(parent, className, value) {
    const el = parent.querySelector(`.${className}`);
    if (el) el.textContent = value;
}

function aplicarCorAlerta(parent, className, valorNumerico) {
    const el = parent.querySelector(`.${className}`);
    if (!el) return;

    el.style.backgroundColor = '#e2e8f0';
    el.style.color = '#555';

    if (valorNumerico == null) return;

    if (valorNumerico >= LIMITE_CRITICO) {
        el.style.backgroundColor = '#fee2e2';
        el.style.color = '#b91c1c';
        el.style.fontWeight = 'bold';
    } else if (valorNumerico >= LIMITE_ALERTA) {
        el.style.backgroundColor = '#fef3c7';
        el.style.color = '#b45309';
        el.style.fontWeight = 'bold';
    } else {
        el.style.fontWeight = 'normal';
    }
}

function classificarErroPadrao(error, moduloPadrao) {
    if (error && error.codigo) {
        return {
            codigo: error.codigo,
            titulo: error.titulo || "Falha no servidor",
            mensagem: error.mensagem || "O servidor retornou uma resposta inesperada.",
            modulo: error.modulo || moduloPadrao,
            horario: error.horario || new Date().toLocaleString("pt-BR")
        };
    }

    return {
        codigo: "SCAAR-NET-001",
        titulo: "Conexão interrompida",
        mensagem: "Não foi possível estabelecer comunicação com o servidor de monitoramento.",
        modulo: moduloPadrao,
        horario: new Date().toLocaleString("pt-BR")
    };
}

function montarHtmlErro(infoErro, avisoReconexao = true) {
    const dica = avisoReconexao
        ? `<p class="error-box-hint">O painel tentará reconectar automaticamente em alguns segundos.</p>`
        : "";

    return `
        <div class="error-box error-message" role="alert">
            <div class="error-box-header">
                <h3 class="error-box-title">${infoErro.titulo}</h3>
                <span class="error-code-pill">${infoErro.codigo}</span>
            </div>
            <p class="error-box-message">${infoErro.mensagem}</p>
            ${dica}
            <div class="error-box-meta">
                <span><strong>Módulo:</strong> ${infoErro.modulo}</span>
                <span><strong>Horário:</strong> ${infoErro.horario}</span>
            </div>
        </div>
    `;
}

function salvarErroPendente(infoErro) {
    try {
        const fila = JSON.parse(localStorage.getItem(PENDING_LOGS_KEY) || "[]");
        // Evita duplicar o mesmo erro várias vezes seguidas enquanto o servidor continua offline
        const ultimo = fila[fila.length - 1];
        if (ultimo && ultimo.codigo === infoErro.codigo && ultimo.modulo === infoErro.modulo) {
            return;
        }
        fila.push({
            codigo: infoErro.codigo,
            modulo: infoErro.modulo,
            mensagem: infoErro.mensagem,
            horario: infoErro.horario
        });
        localStorage.setItem(PENDING_LOGS_KEY, JSON.stringify(fila.slice(-50)));
    } catch (e) {
        console.warn("Não foi possível salvar erro pendente no localStorage:", e);
    }
}

async function sincronizarErrosPendentes() {
    let fila = [];
    try {
        fila = JSON.parse(localStorage.getItem(PENDING_LOGS_KEY) || "[]");
    } catch (_) {
        return;
    }

    if (!fila.length) return;

    try {
        const resp = await fetch(`${API_BASE_URL}/api/logs/frontend`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ logs: fila })
        });
        if (resp.ok) {
            localStorage.removeItem(PENDING_LOGS_KEY);
        }
    } catch (_) {
        // Mantém na fila para tentar novamente na próxima reconexão
    }
}

async function updateDashboard() {
    if (requestInProgress) return;
    requestInProgress = true;

    const containerPrincipal = document.getElementById("all-machines-container");
    const template = document.getElementById("machine-template");

    try {
        const response = await fetch(`${API_BASE_URL}/api/estado`, { cache: "no-store" });

        if (!response.ok) {
            let erroServidor = null;
            try {
                erroServidor = await response.json();
            } catch (_) {
                erroServidor = null;
            }

            const erroFormatado = {
                codigo: (erroServidor && erroServidor.codigo) || `SCAAR-API-${response.status}`,
                titulo: (erroServidor && erroServidor.titulo) || "Falha na comunicação",
                mensagem: (erroServidor && erroServidor.mensagem) || "O servidor retornou uma resposta inesperada.",
                modulo: (erroServidor && erroServidor.modulo) || "Dashboard (/api/estado)",
                horario: (erroServidor && erroServidor.horario) || new Date().toLocaleString("pt-BR")
            };
            throw erroFormatado;
        }

        const maquinas = await response.json();

        // Conexão reestabelecida: envia eventuais erros SCAAR-NET-001 acumulados offline
        sincronizarErrosPendentes();

        const loadingMsg = document.getElementById("loading-message");
        if (loadingMsg) loadingMsg.remove();

        const msgErro = containerPrincipal.querySelector('.error-message');
        if (msgErro) msgErro.remove();

        const idsOnline = maquinas.map(m => String(m.host.id_host));

        const cartoesNaTela = containerPrincipal.querySelectorAll('.machine-container');
        cartoesNaTela.forEach(cartao => {
            if (!idsOnline.includes(cartao.dataset.hostId)) {
                cartao.remove();
            }
        });

        const noMachinesId = "no-machines-msg";
        let msgVazia = document.getElementById(noMachinesId);

        if (maquinas.length === 0) {
            if (!msgVazia) {
                containerPrincipal.innerHTML = `<div id="${noMachinesId}" style="text-align: center; padding: 50px; color: #6b7280;">Nenhuma máquina online no momento. Aguardando conexões...</div>`;
            }
            return;
        } else if (msgVazia) {
            msgVazia.remove();
        }

        let novaMaquinaInserida = false;

        maquinas.forEach((maq) => {
            const host = maq.host || {};
            const hw = maq.hardware || {};
            const net = maq.teste_rede || {};
            const idHost = host.id_host;

            const cpu = hw.cpu_percentual;
            const ramUsada = hw.memoria_usada_mb;
            const ramTotal = hw.memoria_total_mb;
            const ramPct = Number(ramTotal) > 0 ? (Number(ramUsada) / Number(ramTotal)) * 100 : null;

            let machineDiv = containerPrincipal.querySelector(`.machine-container[data-host-id="${idHost}"]`);

            if (!machineDiv) {
                novaMaquinaInserida = true;
                const clone = template.content.cloneNode(true);
                machineDiv = clone.querySelector('.machine-container');
                machineDiv.dataset.hostId = idHost;

                containerPrincipal.appendChild(clone);
                machineDiv = containerPrincipal.querySelector(`.machine-container[data-host-id="${idHost}"]`);
            }

            setTxt(machineDiv, "host-name", host.nome_maquina || "Host Desconhecido");
            setTxt(machineDiv, "host-ip", host.endereco_ip || "Sem IP");
            setTxt(machineDiv, "quick-cpu", cpu != null ? `${numero(cpu)}%` : "N/D");
            setTxt(machineDiv, "quick-ram", ramPct != null ? `${numero(ramPct)}%` : "N/D");

            aplicarCorAlerta(machineDiv, "cpu-badge", cpu);
            aplicarCorAlerta(machineDiv, "ram-badge", ramPct);

            const dot = machineDiv.querySelector('.status-dot');
            if (dot) dot.style.backgroundColor = "#22c55e";

            setTxt(machineDiv, "last-updated", dataHora(hw.data_hora_coleta));
            setTxt(machineDiv, "host-os", host.sistema_operacional || "SO desconhecido");
            setTxt(machineDiv, "summary-cpu", cpu != null ? `${numero(cpu)}%` : "—");
            setTxt(machineDiv, "cpu-circle", cpu != null ? `${numero(cpu)}%` : "—");

            const cpuBar = machineDiv.querySelector('.cpu-progress');
            if (cpuBar) cpuBar.style.width = `${Math.min(100, Math.max(0, cpu || 0))}%`;

            setTxt(machineDiv, "summary-ram", ramPct != null ? `${numero(ramPct)}%` : "—");
            setTxt(machineDiv, "summary-ram-detail", ramTotal != null ? `${numero(ramUsada / 1024, 2)} / ${numero(ramTotal / 1024, 2)} GB` : "—");
            setTxt(machineDiv, "ram-percentage", ramPct != null ? `${numero(ramPct)}%` : "—");

            const ramBar = machineDiv.querySelector('.ram-progress');
            if (ramBar) ramBar.style.width = `${Math.min(100, Math.max(0, ramPct || 0))}%`;

            setTxt(machineDiv, "summary-download", net.download_mbps != null ? `${numero(net.download_mbps)} Mbps` : "—");
            setTxt(machineDiv, "summary-upload", net.upload_mbps != null ? `${numero(net.upload_mbps)} Mbps` : "—");
            setTxt(machineDiv, "summary-ping-jitter", net.ping_ms != null ? `${numero(net.ping_ms)} ms / ${numero(net.jitter_ms)} ms` : "—");
            setTxt(machineDiv, "test-status", net.id_teste_rede ? "CONCLUÍDO" : "SEM TESTE");
            setTxt(machineDiv, "speedtest-server", net.data_hora_teste ? `Último teste: ${dataHora(net.data_hora_teste)}` : "Sem registro de Speedtest");

            setTxt(machineDiv, "errors-in", hw.erros_rede_in != null ? hw.erros_rede_in : "—");
            setTxt(machineDiv, "errors-out", hw.erros_rede_out != null ? hw.erros_rede_out : "—");
            setTxt(machineDiv, "packets-loss-interface", net.pacotes_descartados != null ? net.pacotes_descartados : "—");
        });

        // Sempre que uma nova máquina entrar online, minimiza todas para visão geral
        if (novaMaquinaInserida) {
            minimizarTodasAsMaquinas(containerPrincipal);
        }

    } catch (error) {
        const infoErro = classificarErroPadrao(error, "Dashboard (/api/estado)");
        if (infoErro.codigo === "SCAAR-NET-001") {
            salvarErroPendente(infoErro);
        }
        console.error(`[${infoErro.codigo}] Falha em ${infoErro.modulo} às ${infoErro.horario}:`, error);
        containerPrincipal.innerHTML = montarHtmlErro(infoErro, true);
    } finally {
        requestInProgress = false;
    }
}

updateDashboard();
window.setInterval(updateDashboard, 15000);
