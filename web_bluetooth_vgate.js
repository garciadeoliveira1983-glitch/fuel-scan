/**
 * Ponte Web Bluetooth (Chrome Android) -> Vgate iCar Pro BLE -> FastAPI (Render)
 * Requer HTTPS e acionamento via clique do usuário.
 */
class FuelScanWebBluetooth {
  constructor(apiBaseUrl, apiToken, onAtualizacaoUI) {
    this.apiBaseUrl = apiBaseUrl.replace(/\/$/, "");
    this.apiToken = apiToken;
    this.onAtualizacaoUI = onAtualizacaoUI;

    // UUIDs completos de 128 bits (obrigatório para Bluefy iOS e compatível com Chrome Android)
    this.SERVICE_UUID = "0000fff0-0000-1000-8000-00805f9b34fb";
    this.NOTIFY_UUID = "0000fff1-0000-1000-8000-00805f9b34fb";
    this.WRITE_UUID = "0000fff2-0000-1000-8000-00805f9b34fb";

    this.device = null;
    this.writeChar = null;
    this.notifyChar = null;
    this.sessaoId = null;
    this.buffer = "";
    this.resolverComandoAtual = null;
    this.pollingTimer = null;
    this.encoder = new TextEncoder();
    this.decoder = new TextDecoder();
  }

  async conectarEIniciar({ veiculo, capacidadeTanque, postoNome, cidade }) {
    if (!navigator.bluetooth) {
      throw new Error("Web Bluetooth não suportado neste navegador (use Chrome no Android).");
    }

    // 1. Cria a sessão no backend FastAPI
    const respSessao = await fetch(`${this.apiBaseUrl}/api/v1/telemetria/sessoes`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${this.apiToken}`,
      },
      body: JSON.stringify({
        veiculo,
        capacidade_tanque_litros: capacidadeTanque,
        posto_nome: postoNome,
        cidade,
      }),
    });

    if (!respSessao.ok) {
      throw new Error(`Falha ao criar sessão na API (HTTP ${respSessao.status}).`);
    }
    const dadosSessao = await respSessao.json();
    this.sessaoId = dadosSessao.sessao_id;

    // 2. Abre o seletor Bluetooth nativo do Android
    this.device = await navigator.bluetooth.requestDevice({
      filters: [{ services: [this.SERVICE_UUID] }],
      optionalServices: [this.SERVICE_UUID],
    });

    const server = await this.device.gatt.connect();
    const service = await server.getPrimaryService(this.SERVICE_UUID);
    this.notifyChar = await service.getCharacteristic(this.NOTIFY_UUID);
    this.writeChar = await service.getCharacteristic(this.WRITE_UUID);

    await this.notifyChar.startNotifications();
    this.notifyChar.addEventListener("characteristicvaluechanged", (e) =>
      this._aoReceberDadosBLE(e)
    );

    // 3. Inicialização ELM327
    for (const cmd of ["ATZ", "ATE0", "ATL0", "ATSP0"]) {
      await this.enviarComandoOBD(cmd);
    }

    // 4. Loop de leitura do PID 01 2F (Nível do Tanque) a cada 1 segundo
    this.pollingTimer = setInterval(() => this._cicloLeitura(), 1000);
  }

  _aoReceberDadosBLE(event) {
    const chunk = this.decoder.decode(event.target.value);
    this.buffer += chunk;

    if (this.buffer.includes(">") && this.resolverComandoAtual) {
      const respostaCompleta = this.buffer.replace(">", "").trim();
      this.buffer = "";
      const resolver = this.resolverComandoAtual;
      this.resolverComandoAtual = null;
      resolver(respostaCompleta);
    }
  }

  enviarComandoOBD(comando, timeoutMs = 2500) {
    return new Promise((resolve, reject) => {
      if (!this.writeChar) return reject(new Error("Scanner BLE desconectado."));

      const timer = setTimeout(() => {
        this.resolverComandoAtual = null;
        reject(new Error(`Timeout no comando OBD2: ${comando}`));
      }, timeoutMs);

      this.resolverComandoAtual = (resposta) => {
        clearTimeout(timer);
        resolve(resposta);
      };

      this.writeChar
        .writeValue(this.encoder.encode(`${comando}\r`))
        .catch((err) => {
          clearTimeout(timer);
          this.resolverComandoAtual = null;
          reject(err);
        });
    });
  }

  _extrairPercentualTanque(respostaOBD) {
    // Resposta esperada para "01 2F": "41 2F XX" -> (parseInt(XX, 16) * 100) / 255
    const limpo = respostaOBD.replace(/\s+/g, "").toUpperCase();
    const idx = limpo.indexOf("412F");
    if (idx === -1 || limpo.length < idx + 6) return null;
    const hexByte = limpo.substring(idx + 4, idx + 6);
    const valor = parseInt(hexByte, 16);
    if (Number.isNaN(valor)) return null;
    return Number(((valor * 100) / 255).toFixed(2));
  }

  async _cicloLeitura() {
    if (!this.sessaoId || this.resolverComandoAtual) return;
    try {
      const resposta = await this.enviarComandoOBD("012F");
      const nivelPct = this._extrairPercentualTanque(resposta);
      if (nivelPct === null) return;

      const respApi = await fetch(
        `${this.apiBaseUrl}/api/v1/telemetria/sessoes/${this.sessaoId}/leituras`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${this.apiToken}`,
          },
          body: JSON.stringify({
            nivel_bruto_pct: nivelPct,
            timestamp_ms: Date.now(),
          }),
        }
      );

      if (respApi.ok) {
        const filtrado = await respApi.json();
        if (this.onAtualizacaoUI) this.onAtualizacaoUI(filtrado);
      }
    } catch (err) {
      console.warn("Falha transitória no ciclo de leitura:", err.message);
    }
  }

  async finalizarAuditoria(litrosPagos) {
    if (this.pollingTimer) clearInterval(this.pollingTimer);
    if (this.device && this.device.gatt.connected) {
      this.device.gatt.disconnect();
    }

    const resp = await fetch(
      `${this.apiBaseUrl}/api/v1/telemetria/sessoes/${this.sessaoId}/finalizar`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${this.apiToken}`,
        },
        body: JSON.stringify({ litros_pagos: litrosPagos }),
      }
    );

    if (!resp.ok) {
      throw new Error(`Erro ao finalizar auditoria (HTTP ${resp.status}).`);
    }
    return await resp.json();
  }
}