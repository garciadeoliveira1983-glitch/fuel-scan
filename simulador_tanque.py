import matplotlib.pyplot as plt
import numpy as np
import random

class FiltroKalman1D:
    def __init__(self, variancia_processo, variancia_medicao, estimativa_inicial):
        self.Q = variancia_processo  # Quão rápido o nível real pode mudar (Balanço/Abastecimento)
        self.R = variancia_medicao   # O nível de ruído/falha elétrica da boia do carro
        self.x_hat = estimativa_inicial
        self.P = 1.0
        
    def atualizar(self, medicao):
        # 1. Predição
        x_hat_menos = self.x_hat
        P_menos = self.P + self.Q
        
        # 2. Ganho de Kalman (Define se confia mais na matemática ou no sensor)
        K = P_menos / (P_menos + self.R)
        
        # 3. Atualização
        self.x_hat = x_hat_menos + K * (medicao - x_hat_menos)
        self.P = (1 - K) * P_menos
        
        return self.x_hat

# ==========================================
# 1. Gerar Dados Simulados (A "Mentira" do Sensor)
# ==========================================
tempos = np.arange(0, 100, 1) # 100 segundos de simulação num posto
nivel_real = []
nivel_com_ruido = []

for t in tempos:
    if t < 40:
        # Carro a chegar ao posto e a desligar o motor (15% de combustível)
        nivel_verdadeiro = 15.0
        # Ruído alto porque o líquido ainda está a balançar
        ruido = random.gauss(0, 2.5) 
    elif t < 50:
        # A abastecer (o nível sobe rapidamente para 75% em 10 segundos)
        nivel_verdadeiro = 15.0 + (t - 40) * 6.0
        ruido = random.gauss(0, 1.0)
    else:
        # Carro parado após abastecer (75% de combustível)
        nivel_verdadeiro = 75.0
        # Ruído elétrico constante da boia
        ruido = random.gauss(0, 1.5)
        
    nivel_real.append(nivel_verdadeiro)
    nivel_com_ruido.append(nivel_verdadeiro + ruido)

# ==========================================
# 2. Aplicar o Filtro de Kalman aos Dados Ruidosos
# ==========================================
# Ajuste: Q=0.05 permite que o filtro acompanhe o abastecimento, R=4.0 ignora o balanço
filtro = FiltroKalman1D(variancia_processo=0.05, variancia_medicao=4.0, estimativa_inicial=15.0)
nivel_filtrado = []

for medicao in nivel_com_ruido:
    estimativa = filtro.atualizar(medicao)
    nivel_filtrado.append(estimativa)

# ==========================================
# 3. Desenhar o Gráfico no Ecrã
# ==========================================
plt.figure(figsize=(12, 6))

# Pontos vermelhos: O que o cabo OBD2 entrega
plt.plot(tempos, nivel_com_ruido, 'ro', label='Leitura Bruta OBD2 (Com Ruído e Balanço)', alpha=0.3)

# Linha preta: A verdade absoluta
plt.plot(tempos, nivel_real, 'k--', label='Volume Real do Tanque (Oculto)', linewidth=2)

# Linha azul: A magia do nosso algoritmo
plt.plot(tempos, nivel_filtrado, 'b-', label='Filtro de Kalman (O valor que vai para a Nuvem)', linewidth=3)

plt.title('Simulador de Auditoria: Como a Matemática descobre a Fraude')
plt.xlabel('Tempo em segundos (Chegada ao posto -> Abastecimento -> Estabilização)')
plt.ylabel('Percentagem do Tanque (%)')
plt.legend(loc='upper left')
plt.grid(True)
plt.show()