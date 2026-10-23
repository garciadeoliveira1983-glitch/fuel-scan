class FiltroKalman1D:
    def __init__(self, variancia_processo, variancia_medicao, estimativa_inicial):
        self.Q = variancia_processo
        self.R = variancia_medicao
        self.x_hat = estimativa_inicial
        self.P = 1.0
        
    def atualizar(self, medicao):
        P_menos = self.P + self.Q
        K = P_menos / (P_menos + self.R)
        self.x_hat = self.x_hat + K * (medicao - self.x_hat)
        self.P = (1 - K) * P_menos
        return self.x_hat