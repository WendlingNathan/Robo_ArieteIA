"""Ariete Personalidades 2.5 - MELEE ofensivo seletivo / DUELO original v2.0.

No MELEE (2+ inimigos) usa prioridades v2.1 e movimento ofensivo calibrado.
No DUELO (1 inimigo vivo) mantem o movimento e as prioridades da v2.0.
Radar, previsao de tiro e API sao preservados da v2.0.
Nao usa set_max_speed nem muda a rotina de disparo original.

Personalidades: CACADOR, DUELISTA, EXECUTOR, FANTASMA, SOBREVIVENTE.

Os adversarios vivos sao contados por enemy_count (API oficial). O radar realiza
uma volta real de 360 graus para localizar os alvos antes de tentar trava-los.
Alterna automaticamente entre MELEE e DUELO quando restar apenas 1 adversario.
Estados: BUSCA, APROXIMA, ORBITA, ESQUIVA, ABALROA, ANTICERCO.
Potencia: retorno estimado; mira: interpola entre presente e futuro.
Tank Royale: 0 graus = leste e 90 graus = norte.
"""

import math
import random
from pathlib import Path

from robocode_tank_royale.bot_api import Bot, BotInfo
from robocode_tank_royale.bot_api.events import ScannedBotEvent


RAIO_TANQUE = 18.0
MARGEM_SEGURANCA = 72.0
# Constantes mantidas apenas para o planejador de fuga da v2.1.
FAIXA_BORDA_MIN = 92.0
FAIXA_BORDA_MAX = 154.0
DISTANCIA_BORDA_ALVO = 120.0
MARGEM_CANTO = 135.0
# Ajustes de agressividade. Aumentar LIMITE_ENERGIA_ALVO torna a batida
# mais frequente, mas tambem mais perigosa. Evite 100 (suicida).
LIMITE_ENERGIA_ALVO_ABALROAR = 35.0
MINHA_ENERGIA_MINIMA_ABALROAR = 47.0
VANTAGEM_MINIMA_ABALROAR = 25.0
DISTANCIA_MAX_ABALROAR = 245.0

# Parametros diferentes para a mesma IA, selecionados automaticamente.
# No melee, colisoes sao mais perigosas (outros tanques podem atirar em nos).
CONFIGURACOES = {
    'DUELO': {
        'distancia_ideal': 190.0,
        'ticks_foco': 120,
        'margem_troca': 120.0,
        'energia_max_alvo_batida': 38.0,
        'energia_min_propria_batida': 45.0,
        'vantagem_energia_batida': 22.0,
        'radar_ciclo': 0,
    },
    'MELEE': {
        'distancia_ideal': 205.0,
        'ticks_foco': 55,
        'margem_troca': 105.0,
        'energia_max_alvo_batida': 30.0,
        'energia_min_propria_batida': 55.0,
        'vantagem_energia_batida': 30.0,
        'radar_ciclo': 78,
    },
}


def limitar(valor, minimo, maximo):
    return max(minimo, min(maximo, valor))


def delta_angulo(destino, origem):
    """Menor rotacao assinada em graus (sentido anti-horario positivo)."""
    return (destino - origem + 180.0) % 360.0 - 180.0


def angulo_para(x1, y1, x2, y2):
    return math.degrees(math.atan2(y2 - y1, x2 - x1))


def distancia(x1, y1, x2, y2):
    return math.hypot(x2 - x1, y2 - y1)


def dano_tiro(potencia):
    return 4.0 * potencia + (2.0 * (potencia - 1.0) if potencia > 1.0 else 0.0)


class ArietePersonalidades(Bot):
    def __init__(self):
        info = Path(__file__).with_suffix('.json')
        super().__init__(BotInfo.from_file(str(info)))
        self.inimigos = {}
        self.alvo_id = None
        self.sentido_orbita = 1
        self.proxima_mudanca = 75
        self.trava_alvo_ate = 0
        self.abalroar_ate = 0
        self.abalroar_cooldown_ate = 0
        self.impactos_abalroando = 0
        self.esquiva_ate = 0
        self.parede_ate = 0
        self.ultimo_impacto = -100
        self.sentido_deslocamento = 1
        self.ultimo_angulo_mov = None
        self.estado = 'BUSCA'
        self.aleatorio = random.Random(2026)
        self.modo_batalha = None
        self.varredura_inicial_completa = False
        self.varredura_inicial_graus = 0.0
        self.radar_direcao_anterior = None
        self.inimigos_mapeados = set()
        self.ultimo_log_tiro = -100
        # Rota de saida mantida por alguns ticks, para evitar girar sem sair.
        self.cerco_ate = 0
        self.rota_fuga = None
        self.recalcular_fuga_em = 0
        self.ultima_mensagem_cerco = -100
        # Modelo por adversario: onde o inimigo fica, entre a posicao
        # atual e a prevista, quando a nossa bala o alcanca.
        self.memorias_mira = {'MELEE': {}, 'DUELO': {}}
        self.padroes_esquiva = self.memorias_mira['MELEE']
        self.ondas_disparos = []
        self.tiro_pendente = None
        self.plano_mira = None
        self.ultimo_log_dispersao = -100
        # Somente escolhas taticas; nenhum controle extra de velocidade.
        self.personalidade = 'CACADOR'
        self.personalidade_ate = 0
        self.fantasma_ate = 0
        self.proxima_finta = 0
        self.offset_finta = 0.0
        # Trava de recuperacao: movimento nunca depende de existir alvo.
        self.posicao_anterior = None
        self.ticks_parado = 0
        self.destravar_ate = 0
        # Estado EXCLUSIVO do multiplayer v2.1.
        self.historico_movimento = []
        self.desbloqueio_angulo = None
        self.parede_defensiva = None
        self.ponto_defensivo = None
        self.reavaliar_parede_em = 0
        self.ultima_mensagem_borda = -100
        self.sentido_patrulha = 1

    def selecionar_personalidade(self, alvo):
        """MELEE utiliza integralmente a prioridade v2.1; DUELO a da v2.0."""
        if self.modo_batalha == 'MELEE':
            return self.selecionar_personalidade_v21(alvo)
        return self.selecionar_personalidade_v20(alvo)


    def configurar_modo(self):
        """Usa enemy_count: nunca confundir numero de scans com inimigos vivos."""
        vivos = int(self.enemy_count)
        novo = 'MELEE' if vivos >= 2 else ('DUELO' if vivos == 1 else 'ENCERRADO')
        if novo != self.modo_batalha:
            anterior = self.modo_batalha
            self.modo_batalha = novo
            self.trava_alvo_ate = 0
            self.personalidade_ate = 0
            self.personalidade = 'CACADOR'
            if novo in self.memorias_mira:
                self.padroes_esquiva = self.memorias_mira[novo]
            if anterior is not None:
                # Nao levar estrategia da borda, anticerco nem finta para o duelo.
                self.abalroar_ate = 0
                self.abalroar_cooldown_ate = 0
                self.cerco_ate = 0
                self.rota_fuga = None
                self.recalcular_fuga_em = 0
                self.esquiva_ate = 0
                self.fantasma_ate = 0
                self.proxima_finta = 0
                self.offset_finta = 0.0
                self.ultimo_angulo_mov = None
                self.posicao_anterior = None
                self.ticks_parado = 0
                self.destravar_ate = 0
                self.historico_movimento.clear()
                self.desbloqueio_angulo = None
                self.parede_defensiva = None
                self.ponto_defensivo = None
                self.reavaliar_parede_em = 0
                self.sentido_patrulha = self.sentido_orbita
                self.ondas_disparos.clear()
                self.tiro_pendente = None
                self.plano_mira = None
            print(f'[Ariete P2.5] {anterior or "INICIO"} -> {novo} | inimigos vivos={vivos}', flush=True)
        return novo


    def configuracao(self):
        return CONFIGURACOES.get(self.modo_batalha, CONFIGURACOES['MELEE'])

    def atualizar_varredura_inicial(self):
        """Integra angulo REAL percorrido pelo radar (360 graus, mesmo cruzando 0)."""
        direcao = float(self.radar_direction)
        if self.radar_direcao_anterior is not None and not self.varredura_inicial_completa:
            movimento = abs(delta_angulo(direcao, self.radar_direcao_anterior))
            self.varredura_inicial_graus += movimento
            if self.varredura_inicial_graus >= 359.0:
                self.varredura_inicial_completa = True
                print('[Ariete Auto] Varredura inicial concluida: '
                      f'{len(self.inimigos_mapeados)} alvo(s) localizados.', flush=True)
        self.radar_direcao_anterior = direcao

    def on_scanned_bot(self, e: ScannedBotEvent) -> None:
        if self.is_teammate(e.scanned_bot_id):
            return
        if not self.varredura_inicial_completa:
            self.inimigos_mapeados.add(e.scanned_bot_id)

        atual = self.inimigos.get(e.scanned_bot_id)
        giro = 0.0
        if atual is not None:
            dt = e.turn_number - atual['t']
            if 1 <= dt <= 8:
                giro_instantaneo = limitar(delta_angulo(e.direction, atual['direcao']) / dt, -8.0, 8.0)
                giro = 0.65 * giro_instantaneo + 0.35 * atual['giro']
                # Em duelo, perda de energia entre scans pode indicar tiro inimigo.
                # Somente indicador: pode ter sido colisao ou dano recebido.
                queda = atual['energia'] - e.energy
                if (self.enemy_count == 1 and 0.1 <= queda <= 3.0
                        and self.turn_number >= self.esquiva_ate
                        and e.turn_number - self.ultimo_impacto > 2):
                    self.inverter_orbita(20)
                    self.fantasma_ate = max(self.fantasma_ate, self.turn_number + 28)
        # IA online: quantifica quao diferente foi a posicao REAL do alvo
        # em relacao ao que o modelo havia previsto no scan anterior.
        # O valor e uma estimativa, nao uma taxa real de acerto de balas.
        erro_previsao = 2.0
        surpresa_rumo = 0.0
        surpresa_vel = 0.0
        amostras = 0
        if atual is not None:
            erro_previsao = atual['erro_previsao']
            surpresa_rumo = atual['surpresa_rumo']
            surpresa_vel = atual['surpresa_vel']
            amostras = atual['amostras']
            dt = e.turn_number - atual['t']
            if 1 <= dt <= 12:
                px, py = self.prever_inimigo(atual, dt)
                erro = limitar(distancia(px, py, e.x, e.y) / dt, 0.0, 24.0)
                # Mudancas no giro sao imprevisibilidade; girar de forma
                # REGULAR em circulo nao deve ser tratado como aleatorio.
                rumo_esperado = atual['direcao'] + atual['giro'] * dt
                mudanca = abs(delta_angulo(e.direction, rumo_esperado)) / dt
                dv = abs(float(e.speed) - atual['velocidade']) / dt
                alpha = 0.36 if dt <= 4 else 0.24
                erro_previsao += alpha * (erro - erro_previsao)
                surpresa_rumo += alpha * (limitar(mudanca, 0.0, 12.0) - surpresa_rumo)
                surpresa_vel += alpha * (limitar(dv, 0.0, 5.0) - surpresa_vel)
                amostras = min(30, amostras + 1)
        self.aprender_com_disparos(e, atual)
        self.inimigos[e.scanned_bot_id] = {
            'x': float(e.x), 'y': float(e.y), 'direcao': float(e.direction),
            'velocidade': float(e.speed), 'energia': float(e.energy),
            't': int(e.turn_number), 'giro': giro,
            'erro_previsao': erro_previsao,
            'surpresa_rumo': surpresa_rumo,
            'surpresa_vel': surpresa_vel,
            'amostras': amostras,
        }

    def on_bot_death(self, e) -> None:
        """Libera o alvo imediatamente quando outro tanque morre."""
        morto = e.victim_id
        self.inimigos.pop(morto, None)
        self.inimigos_mapeados.discard(morto)
        self.ondas_disparos = [w for w in self.ondas_disparos if w['alvo_id'] != morto]
        self.padroes_esquiva.pop(morto, None)
        if self.plano_mira and self.plano_mira['alvo_id'] == morto:
            self.plano_mira = None
        if morto == self.alvo_id:
            self.alvo_id = None
            self.trava_alvo_ate = 0
            self.abalroar_ate = 0

    def on_hit_by_bullet(self, e) -> None:
        del e
        self.ultimo_impacto = self.turn_number
        self.fantasma_ate = max(self.fantasma_ate, self.turn_number + 30)
        if self.turn_number >= self.esquiva_ate:
            self.inverter_orbita(23)
        if self.estado == 'ABALROA' and self.energy < 45:
            self.abalroar_ate = 0
            self.abalroar_cooldown_ate = self.turn_number + 70

    def on_hit_wall(self, e) -> None:
        del e
        self.parede_ate = self.turn_number + 24
        self.sentido_orbita *= -1
        self.ultimo_impacto = self.turn_number
        self.abalroar_ate = 0
        self.abalroar_cooldown_ate = self.turn_number + 65
        # Se bateu na parede, nao repetir a direcao que causou o choque.
        self.cerco_ate = max(self.cerco_ate, self.turn_number + 22)
        self.rota_fuga = None
        self.recalcular_fuga_em = 0

    def on_hit_bot(self, e) -> None:
        self.ultimo_impacto = self.turn_number
        if self.estado == 'ABALROA' and getattr(e, 'victim_id', None) == self.alvo_id:
            # Ao acertar um ariete planejado, continuar pressionando brevemente.
            # Apos 3 contatos, permitir a rota escapar e usar canhao novamente.
            self.impactos_abalroando += 1
            if self.impactos_abalroando <= 2 and self.energy >= 24:
                return
            self.abalroar_ate = 0
            self.abalroar_cooldown_ate = self.turn_number + 65
        self.parede_ate = max(self.parede_ate, self.turn_number + 10)
        self.sentido_orbita *= -1
        # Evita colisoes repetidas com um inimigo que esta nos bloqueando.
        self.cerco_ate = max(self.cerco_ate, self.turn_number + 16)
        self.rota_fuga = None
        self.recalcular_fuga_em = 0

    def on_bullet_fired(self, e) -> None:
        """A onda virtual so nasce quando o servidor confirma o tiro."""
        p = self.tiro_pendente
        self.tiro_pendente = None
        if p is None or abs(int(e.turn_number) - p['turno']) > 3:
            return
        # Usamos a origem do comando, pois ela permanece consistente com
        # a previsao daquele tick mesmo se o bot avancar durante o disparo.
        nova = dict(p)
        nova['turno'] = int(e.turn_number)
        self.ondas_disparos.append(nova)
        if len(self.ondas_disparos) > 35:
            self.ondas_disparos = self.ondas_disparos[-35:]
        modelo = self.padroes_esquiva.setdefault(p['alvo_id'],
            {'hist': [0.0] * 15, 'amostras': 0, 'disparos': 0})
        modelo['disparos'] += 1
        self.plano_mira = None

    def aprender_com_disparos(self, e, anterior):
        """Registra onde o alvo ESTAVA quando uma bala virtual o alcancaria.

        Com dois scans sucessivos, interpola o instante de cruzamento da
        frente de onda. Assim a IA aprende inclusive esquivas feitas DEPOIS
        do tiro. Sao observacoes de movimento, nao hits confirmados.
        """
        agora = int(e.turn_number)
        pendentes = []
        for w in self.ondas_disparos:
            if agora - w['turno'] > 110:
                continue
            if w['alvo_id'] != e.scanned_bot_id:
                pendentes.append(w)
                continue
            if anterior is None or anterior['t'] < w['turno'] - 1:
                pendentes.append(w)
                continue
            t0 = int(anterior['t'])
            t1 = agora
            if t1 <= t0:
                pendentes.append(w)
                continue
            def frente(t, x, y):
                return w['velocidade_bala'] * (t - w['turno']) - distancia(
                    w['x'], w['y'], x, y)
            f0 = frente(t0, anterior['x'], anterior['y'])
            f1 = frente(t1, float(e.x), float(e.y))
            if f1 < 0:
                pendentes.append(w)
                continue
            # A leitura anterior pode ja estar alem do instante relevante;
            # descarta para nao "aprender" com uma posicao errada.
            if f0 > 0 or t1 - t0 > 10:
                continue
            xa, ya = anterior['x'], anterior['y']
            xb, yb = float(e.x), float(e.y)
            lo, hi = 0.0, 1.0
            for _ in range(13):
                a = (lo + hi) / 2.0
                xm = xa + (xb - xa) * a
                ym = ya + (yb - ya) * a
                if frente(t0 + (t1 - t0) * a, xm, ym) < 0:
                    lo = a
                else:
                    hi = a
            a = (lo + hi) * 0.5
            xreal = xa + (xb - xa) * a
            yreal = ya + (yb - ya) * a
            ax, ay = w['presente_x'], w['presente_y']
            bx, by = w['futuro_x'], w['futuro_y']
            dx, dy = bx - ax, by - ay
            comprimento2 = dx * dx + dy * dy
            if comprimento2 < 16.0 ** 2:
                continue  # parado: presente e futuro praticamente coincidem
            # Projecao da posicao realmente observada no segmento P->F.
            # 0 = estava no presente; 1 = atingiu o futuro previsto.
            t_real = limitar(((xreal-ax)*dx + (yreal-ay)*dy) / comprimento2, 0.0, 1.0)
            # Ignora observacoes muito fora da faixa de deslocamento,
            # pois indicariam outra manobra em vez de frear/continuar.
            xproj, yproj = ax + t_real * dx, ay + t_real * dy
            erro_lateral = distancia(xreal, yreal, xproj, yproj)
            if erro_lateral > max(30.0, math.sqrt(comprimento2) * 0.35):
                continue
            modelo = self.padroes_esquiva.setdefault(w['alvo_id'],
                {'hist': [0.0] * 15, 'amostras': 0, 'disparos': 0})
            modelo['hist'] = [n * 0.975 for n in modelo['hist']]
            idx = int(limitar(round(t_real * 14), 0, 14))
            modelo['hist'][idx] += 1.0
            if idx > 0: modelo['hist'][idx - 1] += 0.25
            if idx < 14: modelo['hist'][idx + 1] += 0.25
            modelo['amostras'] += 1
        self.ondas_disparos = pendentes

    def planejar_dispersao(self, alvo_id, inimigo, dist, presente, futuro):
        """Seleciona SOMENTE pontos entre P (agora) e F (futuro previsto).

        t=1: mira preditiva; t=0: mira no presente; 0<t<1: dispersao
        no segmento P--F. Sorteamos t UMA vez por disparo; nao a cada tick.
        """
        if self.plano_mira and self.plano_mira['alvo_id'] == alvo_id:
            return self.plano_mira
        dx, dy = futuro[0] - presente[0], futuro[1] - presente[1]
        separacao = math.hypot(dx, dy)
        modelo = self.padroes_esquiva.get(alvo_id)
        observacoes = modelo['amostras'] if modelo else 0
        disparos = modelo['disparos'] if modelo else 0
        ruido = self.imprevisibilidade(inimigo)
        t = 1.0
        tipo = 'PRECISA'
        # Nao dispersar alvos parados, faixas curtas ou tiros longos/caros.
        pode_explorar = (separacao >= 18.0 and dist <= 390.0
                         and self.energy >= 17.0 and inimigo['amostras'] >= 5)
        if pode_explorar and observacoes >= 6:
            hist = modelo['hist']
            # Preferencia leve por t=1 (acerto para o movimento previsto).
            pontuacoes = [hist[i] + 0.8 * (i / 14.0) ** 4 for i in range(15)]
            vencedor = max(range(15), key=lambda i: pontuacoes[i])
            if vencedor < 13 and hist[vencedor] > hist[14] + 1.0:
                t_aprendido = vencedor / 14.0
                confianca = limitar((observacoes - 3) / 12.0, 0.0, 0.90)
                t = 1.0 - confianca * (1.0 - t_aprendido)
                tipo = 'ADAPTATIVA'
        # Sondagem nao substitui todas as balas: apenas 1 em cada 3
        # disparos nos alvos menos previsiveis, dentro do segmento.
        if (tipo == 'PRECISA' and pode_explorar and ruido > 0.27
                and disparos % 3 == 1):
            t = self.aleatorio.uniform(0.20, 0.90)
            tipo = 'DISPERSAO'
        self.plano_mira = {
            'alvo_id': alvo_id,
            'fator': limitar(t, 0.0, 1.0),
            'tipo': tipo,
        }
        return self.plano_mira

    def inverter_orbita(self, duracao):
        self.sentido_orbita *= -1
        self.esquiva_ate = self.turn_number + duracao
        self.proxima_mudanca = self.turn_number + self.aleatorio.randint(48, 85)

    def prever_inimigo(self, inimigo, tempo):
        """Previsao circular limitada a arena; velocidade e giro constantes."""
        x, y = inimigo['x'], inimigo['y']
        rumo = inimigo['direcao']
        velocidade = inimigo['velocidade']
        giro = inimigo['giro'] if abs(velocidade) > 0.7 else 0.0
        tempo = limitar(tempo, 0, 85)
        inteiros = int(tempo)
        for _ in range(inteiros):
            rumo += giro
            rad = math.radians(rumo)
            nx = x + velocidade * math.cos(rad)
            ny = y + velocidade * math.sin(rad)
            if not (RAIO_TANQUE < nx < self.arena_width - RAIO_TANQUE):
                nx = limitar(nx, RAIO_TANQUE, self.arena_width - RAIO_TANQUE)
                velocidade *= 0.65  # evita extrapolar infinitamente para fora
            if not (RAIO_TANQUE < ny < self.arena_height - RAIO_TANQUE):
                ny = limitar(ny, RAIO_TANQUE, self.arena_height - RAIO_TANQUE)
                velocidade *= 0.65
            x, y = nx, ny
        fracao = tempo - inteiros
        rad = math.radians(rumo + giro * fracao)
        x = limitar(x + velocidade * math.cos(rad) * fracao,
                    RAIO_TANQUE, self.arena_width - RAIO_TANQUE)
        y = limitar(y + velocidade * math.sin(rad) * fracao,
                    RAIO_TANQUE, self.arena_height - RAIO_TANQUE)
        return x, y

    def escolher_alvo(self):
        """No melee, escolhe um inimigo e o mantem em foco.

        So troca quando ele morre/some ou outra oportunidade e claramente melhor.
        """
        agora = self.turn_number
        candidatos = {}
        for chave, inimigo in list(self.inimigos.items()):
            idade = agora - inimigo['t']
            if idade > 65 or inimigo['energia'] <= 0:
                if idade > 65:
                    self.inimigos.pop(chave, None)
                continue
            # Dados relativamente recentes ainda servem para perseguir.
            if idade > 24:
                continue
            px, py = self.prever_inimigo(inimigo, idade)
            d = distancia(self.x, self.y, px, py)
            # Proximidade pesa mais; inimigos fracos sao oportunidades de finalizacao.
            custo = d + 0.90 * inimigo['energia']
            if inimigo['energia'] < 36:
                custo -= 55
            candidatos[chave] = (custo, chave, inimigo, px, py, d, idade)
        if not candidatos:
            self.alvo_id = None
            return None

        melhor = min(candidatos.values(), key=lambda item: item[0])
        atual = candidatos.get(self.alvo_id)
        if atual is not None:
            # Janela de foco evita alternancia toda vez que o radar ve outro bot.
            if (agora < self.trava_alvo_ate
                    or atual[0] <= melhor[0] + self.configuracao()['margem_troca']):
                escolhido = atual
            else:
                escolhido = melhor
        else:
            escolhido = melhor
        if escolhido[1] != self.alvo_id:
            self.alvo_id = escolhido[1]
            self.trava_alvo_ate = agora + self.configuracao()['ticks_foco']
            self.abalroar_ate = 0  # nao abalroar por engano outro bot
        return escolhido[1:]

    def pode_abalroar(self, alvo):
        """Oportunidade de ariete, nunca ordem de bater em qualquer inimigo."""
        if alvo is None:
            return False
        chave, inimigo, ex, ey, d, idade = alvo
        folga = min(self.x, self.y, self.arena_width - self.x,
                    self.arena_height - self.y)
        folga_inimigo = min(ex, ey, self.arena_width - ex,
                            self.arena_height - ey)
        if (idade > 7 or self.turn_number <= self.parede_ate
                or folga < 86 or folga_inimigo < 60 or self.energy < 24):
            return False

        # Nao tentar atravessar aglomeracoes de robos no battle royale.
        for outro_id, outro in self.inimigos.items():
            if outro_id == chave or self.turn_number - outro['t'] > 12:
                continue
            ox, oy = self.prever_inimigo(outro, self.turn_number - outro['t'])
            if distancia(self.x, self.y, ox, oy) < 140:
                return False

        if self.abalroar_ate and self.turn_number >= self.abalroar_ate:
            self.abalroar_ate = 0
            self.abalroar_cooldown_ate = self.turn_number + 65
        if self.turn_number < self.abalroar_ate:
            return d < 295 and self.energy >= inimigo['energia'] + 12
        if self.turn_number < self.abalroar_cooldown_ate:
            return False
        vantagem = self.energy - inimigo['energia']
        parametros = self.configuracao()
        if (d < DISTANCIA_MAX_ABALROAR
                and inimigo['energia'] <= parametros['energia_max_alvo_batida']
                and self.energy >= parametros['energia_min_propria_batida']
                and vantagem >= parametros['vantagem_energia_batida']):
            self.abalroar_ate = self.turn_number + 34
            self.impactos_abalroando = 0
            return True
        return False

    def imprevisibilidade(self, inimigo):
        """Indice 0..1 observado nos scans: 0=regular, 1=erratico.

        Aprende por alvo e por round. Nao depende de uma suposta leitura de
        'intencao' do adversario, que o radar nao fornece.
        """
        erro = limitar(inimigo.get('erro_previsao', 2.0) / 5.0, 0.0, 1.0)
        rumo = limitar(inimigo.get('surpresa_rumo', 0.0) / 4.5, 0.0, 1.0)
        velocidade = limitar(inimigo.get('surpresa_vel', 0.0) / 1.5, 0.0, 1.0)
        estimativa = 0.57 * erro + 0.29 * rumo + 0.14 * velocidade
        # Com poucas observacoes, nao assumir alvo perfeitamente previsivel.
        amostras = inimigo.get('amostras', 0)
        confianca = limitar(amostras / 8.0, 0.0, 1.0)
        return (1.0 - confianca) * 0.33 + confianca * estimativa

    def estimar_chance_acerto(self, inimigo, tempo_voo, idade):
        """Chance HEURISTICA de acertar o casco (raio ~18 px).

        Aproxima incerteza de posicao como uma distribuicao 2D. O desvio
        cresce com tempo de voo, velocidade e mudancas de trajetoria que
        surpreenderam o modelo em scans anteriores. Nao equivale a uma
        probabilidade estatisticamente calibrada em partidas reais.
        """
        imprevisibilidade = self.imprevisibilidade(inimigo)
        amostras = inimigo.get('amostras', 0)
        sigma_inicial = 5.0 + 4.0 / (1.0 + amostras * 0.35)
        fracao_vel = limitar(abs(inimigo['velocidade']) / 8.0, 0.0, 1.0)
        crescimento = 0.12 + 0.24 * fracao_vel + 2.45 * imprevisibilidade
        horizonte = limitar(tempo_voo + max(0, idade) * 0.7, 0.0, 100.0)
        sigma = math.hypot(sigma_inicial, crescimento * horizonte)
        chance = 1.0 - math.exp(-(RAIO_TANQUE ** 2) / (2.0 * sigma ** 2))
        return limitar(chance, 0.015, 0.985)

    def limite_potencia(self, energia_inimigo):
        """Reserva energia e limita a potencia necessaria para eliminar."""
        limite = 3.0
        if self.energy < 30:
            limite = min(limite, 1.45)
        if self.energy < 15:
            limite = min(limite, 0.85)
        if self.energy < 7:
            limite = min(limite, 0.4)

        # Nao desperdice 3 de energia para eliminar um alvo com 1 de vida.
        if energia_inimigo > 0:
            letal = ((energia_inimigo + 0.4) / 4.0 if energia_inimigo <= 4.0
                     else (energia_inimigo + 2.4) / 6.0)
            limite = min(limite, max(0.1, letal)) if dano_tiro(letal) >= energia_inimigo else limite

        reserva = 0.7 if self.energy < 12 else 2.0
        return limitar(limite, 0.0, max(0.0, self.energy - reserva))

    def calcular_impacto(self, inimigo, idade, potencia):
        """Posicao prevista do alvo quando a bala chegar (linear/circular)."""
        velocidade_bala = 20.0 - 3.0 * potencia
        d = distancia(self.x, self.y, inimigo['x'], inimigo['y'])
        tempo_voo = d / velocidade_bala
        px, py = inimigo['x'], inimigo['y']
        for _ in range(3):
            px, py = self.prever_inimigo(inimigo, idade + tempo_voo)
            tempo_voo = distancia(self.x, self.y, px, py) / velocidade_bala
        px, py = self.prever_inimigo(inimigo, idade + tempo_voo)
        return px, py, tempo_voo

    def escolher_potencia(self, inimigo, idade):
        """Escolhe potencia que maximiza retorno esperado e nao apenas dano.

        Custo de errar e de aquecimento influenciam escolha: balas fortes
        sao boas contra alvos previsiveis, mas lentas contra alvos erraticos.
        """
        limite = self.limite_potencia(inimigo['energia'])
        if limite < 0.1:
            return 0.0, 0.0, (inimigo['x'], inimigo['y'])

        possibilidades = (0.4, 0.7, 1.0, 1.35, 1.7, 2.0, 2.35, 2.7, 3.0)
        potencias = sorted(set(round(min(p, limite), 3) for p in possibilidades if min(p, limite) >= 0.1))
        if limite >= 0.1:
            potencias.append(round(limite, 3))
        potencias = sorted(set(potencias))
        vencedor = None
        for potencia in potencias:
            px, py, tempo_voo = self.calcular_impacto(inimigo, idade, potencia)
            chance = self.estimar_chance_acerto(inimigo, tempo_voo, idade)
            # Dano potencial + recuperacao parcial de energia quando acerta,
            # subtraindo perda de energia quando erra. O fator 1+p/5
            # penaliza tiros que deixam o canhao mais tempo aquecido.
            custo_erro = 2.15 if self.energy >= 30 else 3.0
            recompensa = chance * (dano_tiro(potencia) + 1.30 * potencia)
            custo = (1.0 - chance) * potencia * custo_erro
            pontuacao = (recompensa - custo) / (1.0 + potencia / 5.0)
            # Em empate, preserva energia e favorece balas mais rapidas.
            chave = (pontuacao, -potencia)
            if vencedor is None or chave > vencedor[0]:
                vencedor = (chave, potencia, chance, (px, py))
        return vencedor[1], vencedor[2], vencedor[3]

    def mirar(self, alvo):
        # A API mantem set_fire ativo ate ser alterado: cancelar todo tick.
        self.set_fire(0)
        if alvo is None:
            self.set_turn_gun_left(18)
            return

        chave, inimigo, _, _, d, idade = alvo
        potencia, chance, futuro = self.escolher_potencia(inimigo, idade)
        if potencia < 0.1:
            return
        presente = self.prever_inimigo(inimigo, idade)
        plano = self.planejar_dispersao(chave, inimigo, d, presente, futuro)
        t = plano['fator']
        # Ponto aleatorio SEMPRE no segmento fechado entre presente e futuro.
        alvo_x = presente[0] + t * (futuro[0] - presente[0])
        alvo_y = presente[1] + t * (futuro[1] - presente[1])
        direcao_tiro = angulo_para(self.x, self.y, alvo_x, alvo_y)
        erro = delta_angulo(direcao_tiro, self.gun_direction)
        self.set_turn_gun_left(erro)

        largura_angular = math.degrees(math.atan2(12, max(1.0, d)))
        tolerancia = limitar(largura_angular * 1.15, 1.8, 6.0)
        if (idade <= 5 and self.gun_heat <= 0.0001
                and abs(erro) <= tolerancia and self.energy > potencia + 0.25):
            self.set_fire(potencia)
            # Aprender somente a partir de tiro confirmado em on_bullet_fired.
            self.tiro_pendente = {
                'turno': int(self.turn_number), 'alvo_id': chave,
                'x': float(self.x), 'y': float(self.y),
                'velocidade_bala': 20.0 - 3.0 * potencia,
                'presente_x': presente[0], 'presente_y': presente[1],
                'futuro_x': futuro[0], 'futuro_y': futuro[1],
                'fator_tiro': t,
            }
            if self.turn_number >= self.ultimo_log_tiro + 20:
                print(f'[Ariete P2.5] {self.modo_batalha} | alvo={chave} | '
                      f'dist={d:.0f}px | tiro={potencia:.2f} | '
                      f'chance ESTIMADA={chance:.0%} | '
                      f'imprevisibilidade={self.imprevisibilidade(inimigo):.2f} | '
                      f'mira={plano["tipo"]} (P={t:.2f})', flush=True)
                self.ultimo_log_tiro = self.turn_number

    def radar(self, alvo):
        # Primeiramente, faz uma volta REAL de 360 graus; nao abandona a busca
        # apenas porque ja encontrou 1 robô. Movimento, canhao e tiro continuam.
        if not self.varredura_inicial_completa:
            self.set_turn_radar_right(float('inf'))
            return

        # Melee: foco prolongado no alvo + uma volta geral a cada ciclo.
        # No 1x1, o radar fica no unico alvo, salvo se perder sua posicao.
        ciclo = self.configuracao()['radar_ciclo']
        giro_geral = (self.modo_batalha == 'MELEE'
                      and ciclo > 0 and self.turn_number % ciclo < 9)
        if alvo is None or giro_geral:
            self.set_turn_radar_right(float('inf'))
            return
        _, _, x, y, _, idade = alvo
        if idade > 9:
            self.set_turn_radar_right(float('inf'))
            return
        angulo = angulo_para(self.x, self.y, x, y)
        erro = delta_angulo(angulo, self.radar_direction)
        excesso = 16 if erro >= 0 else -16
        self.set_turn_radar_left(erro + excesso)

    def prever_movimento(self, angulo_viagem, passos=14, registrar=False):
        """Prevê chassi com inércia, giro limitado e aceleração realista.

        registrar=True tambem retorna os pontos do CAMINHO para detectar
        colisoes entre o comeco e o fim da previsao.
        """
        diferenca = delta_angulo(angulo_viagem, self.direction)
        sinal = 1 if abs(diferenca) <= 90 else -1
        rumo_desejado = angulo_viagem if sinal == 1 else angulo_viagem + 180
        x, y = self.x, self.y
        rumo = self.direction
        velocidade = self.speed
        menor_parede = min(x, y, self.arena_width - x, self.arena_height - y)
        caminho = []
        for tick in range(1, passos + 1):
            giro_max = max(4.0, 10.0 - 0.75 * abs(velocidade))
            rumo += limitar(delta_angulo(rumo_desejado, rumo), -giro_max, giro_max)
            alvo_vel = 8 * sinal
            if velocidade * alvo_vel < 0:
                velocidade += limitar(alvo_vel - velocidade, -2, 2)
            elif abs(alvo_vel) > abs(velocidade):
                velocidade += sinal
            velocidade = limitar(velocidade, -8, 8)
            x += math.cos(math.radians(rumo)) * velocidade
            y += math.sin(math.radians(rumo)) * velocidade
            folga = min(x, y, self.arena_width - x, self.arena_height - y)
            menor_parede = min(menor_parede, folga)
            if registrar:
                caminho.append((tick, x, y, folga))
        if registrar:
            return x, y, menor_parede, sinal, caminho
        return x, y, menor_parede, sinal

    def adversarios_para_fuga(self):
        """Ultimas posicoes validas de TODOS os inimigos, nao so do alvo."""
        agora = self.turn_number
        vistos = []
        for chave, inimigo in self.inimigos.items():
            idade = agora - inimigo['t']
            if 0 <= idade <= 22 and inimigo['energia'] > 0:
                vistos.append((chave, inimigo, idade))
        return vistos

    def avaliar_cerco(self, adversarios):
        if self.modo_batalha != 'MELEE':
            return self.avaliar_cerco_v20(adversarios)
        risco, causa = self.avaliar_cerco_v21(adversarios)
        if not risco or causa not in ('FOGO CRUZADO', 'AGLOMERACAO'):
            return risco, causa
        distancias = []
        for _, inimigo, idade in adversarios:
            ex, ey = self.prever_inimigo(inimigo, idade)
            distancias.append(distancia(self.x, self.y, ex, ey))
        if causa == 'FOGO CRUZADO' and sum(d < 155 for d in distancias) < 2:
            return False, None
        if causa == 'AGLOMERACAO' and sum(d < 175 for d in distancias) < 3:
            return False, None
        return risco, causa


    def liberdade_local(self, x, y, adversarios_previstos):
        """Conta espaco util em 12 direcoes a partir de um ponto futuro.

        Uma rota em direcao a um beco sem saida recebe nota menor que
        uma rota com varias saidas, mesmo que ambas terminem longe da parede.
        """
        qualidade = 0.0
        for i in range(12):
            ang = math.radians(i * 30)
            ux, uy = math.cos(ang), math.sin(ang)
            trecho_livre = 0
            for raio in (35, 70, 105, 140):
                px, py = x + ux * raio, y + uy * raio
                if not (30 <= px <= self.arena_width - 30
                        and 30 <= py <= self.arena_height - 30):
                    break
                if any((px - ex) ** 2 + (py - ey) ** 2 < 58 ** 2
                       for ex, ey in adversarios_previstos):
                    break
                trecho_livre = raio
            qualidade += trecho_livre / 140.0
        return qualidade

    def encontrar_saida_cerco(self, adversarios, principal):
        if self.modo_batalha == 'MELEE':
            return self.encontrar_saida_cerco_v21(adversarios, principal)
        return self.encontrar_saida_cerco_v20(adversarios, principal)


    def executar_deslocamento(self, angulo, sinal):
        """Emite as mesmas ordens de movimento da V3.2."""
        self.ultimo_angulo_mov = angulo
        self.sentido_deslocamento = sinal
        rumo_chassi = angulo if sinal == 1 else angulo + 180
        self.set_turn_left(delta_angulo(rumo_chassi, self.direction))
        if sinal == 1:
            self.set_forward(float('inf'))
        else:
            self.set_back(float('inf'))

    def decidir_movimento(self, alvo):
        # Nenhum if de prioridade pode pular comandos de movimento.
        if self.modo_batalha == 'MELEE':
            return self.decidir_movimento_v25(alvo)
        return self.decidir_movimento_v20(alvo)


    def selecionar_personalidade_v20(self, alvo):
        """Escolha pequena e barata; NUNCA bloqueia go(), radar ou disparo."""
        agora = self.turn_number
        proximos = 0
        for inimigo in self.inimigos.values():
            idade = agora - inimigo['t']
            if 0 <= idade <= 12 and inimigo['energia'] > 0:
                # Sem extrapolacao pesada: evita aumentar custo do tick.
                ex = inimigo['x'] + inimigo['velocidade'] * math.cos(math.radians(inimigo['direcao'])) * min(idade, 5)
                ey = inimigo['y'] + inimigo['velocidade'] * math.sin(math.radians(inimigo['direcao'])) * min(idade, 5)
                if distancia(self.x, self.y, ex, ey) < 185:
                    proximos += 1

        pressao = (self.energy < 28 or
                   (self.enemy_count >= 3 and proximos >= 2) or
                   (self.energy < 43 and self.enemy_count > 1 and proximos >= 2))
        executar = False
        if alvo is not None:
            _, inimigo, _, _, d, idade = alvo
            executar = (idade <= 8 and d < 265 and inimigo['energia'] <= 28
                        and self.energy > max(43, inimigo['energia'] + 24)
                        and proximos <= 1)
        if pressao:
            desejada = 'SOBREVIVENTE'
        elif agora < self.fantasma_ate:
            desejada = 'FANTASMA'
        elif executar:
            desejada = 'EXECUTOR'
        elif self.enemy_count == 1:
            desejada = 'DUELISTA'
        else:
            desejada = 'CACADOR'

        urgente = desejada in ('SOBREVIVENTE', 'FANTASMA') or (
            self.personalidade == 'EXECUTOR' and not executar)
        if (desejada != self.personalidade and not urgente and
                agora < self.personalidade_ate):
            return self.personalidade
        if desejada != self.personalidade:
            anterior = self.personalidade
            self.personalidade = desejada
            self.personalidade_ate = agora + 18
            if desejada in ('SOBREVIVENTE', 'FANTASMA'):
                self.abalroar_ate = 0
                self.proxima_mudanca = min(self.proxima_mudanca, agora + 23)
            print(f'[Ariete P2] {anterior} -> {desejada} | '
                  f'energia={self.energy:.0f} | inimigos={self.enemy_count}', flush=True)
        return self.personalidade


    def selecionar_personalidade_v21(self, alvo):
        """Escolha pequena e barata; NUNCA bloqueia go(), radar ou disparo."""
        agora = self.turn_number
        proximos = 0
        for inimigo in self.inimigos.values():
            idade = agora - inimigo['t']
            if 0 <= idade <= 12 and inimigo['energia'] > 0:
                # Sem extrapolacao pesada: evita aumentar custo do tick.
                ex = inimigo['x'] + inimigo['velocidade'] * math.cos(math.radians(inimigo['direcao'])) * min(idade, 5)
                ey = inimigo['y'] + inimigo['velocidade'] * math.sin(math.radians(inimigo['direcao'])) * min(idade, 5)
                if distancia(self.x, self.y, ex, ey) < 185:
                    proximos += 1

        pressao = (self.energy < 32 or
                   (self.enemy_count >= 3 and proximos >= 2) or
                   (self.energy < 50 and self.enemy_count > 1 and proximos >= 2))
        executar = False
        if alvo is not None:
            _, inimigo, _, _, d, idade = alvo
            executar = (idade <= 8 and d < 265 and inimigo['energia'] <= 28
                        and self.energy > max(43, inimigo['energia'] + 24)
                        and proximos <= 1 and (self.enemy_count == 1 or d < 135))
        if pressao:
            desejada = 'SOBREVIVENTE'
        elif agora < self.fantasma_ate:
            desejada = 'FANTASMA'
        elif executar:
            desejada = 'EXECUTOR'
        elif self.enemy_count == 1:
            desejada = 'DUELISTA'
        else:
            desejada = 'CACADOR'

        urgente = desejada in ('SOBREVIVENTE', 'FANTASMA') or (
            self.personalidade == 'EXECUTOR' and not executar)
        if (desejada != self.personalidade and not urgente and
                agora < self.personalidade_ate):
            return self.personalidade
        if desejada != self.personalidade:
            anterior = self.personalidade
            self.personalidade = desejada
            self.personalidade_ate = agora + 18
            if desejada in ('SOBREVIVENTE', 'FANTASMA'):
                self.abalroar_ate = 0
                self.proxima_mudanca = min(self.proxima_mudanca, agora + 23)
            print(f'[Ariete P2.1] {anterior} -> {desejada} | '
                  f'energia={self.energy:.0f} | inimigos={self.enemy_count}', flush=True)
        return self.personalidade


    def avaliar_cerco_v20(self, adversarios):
        """Percebe risco ANTES de bater na parede ou ficar cercado.

        Retorna (necessita_fuga, razao). Uma parede a menos de 105 px ja
        exige uma rota melhor; dois lados proximos formam um canto.
        Inimigos muito proximos podem bloquear um corredor mesmo no centro.
        """
        dparedes = [self.x, self.arena_width - self.x,
                    self.y, self.arena_height - self.y]
        margem = min(dparedes)
        paredes_proximas = sum(p < 145 for p in dparedes)
        proximos = []
        for _, inimigo, idade in adversarios:
            ex, ey = self.prever_inimigo(inimigo, idade)
            d = distancia(self.x, self.y, ex, ey)
            if d < 240:
                proximos.append((d, ex, ey))
        muito_perto = sum(d < 150 for d, _, _ in proximos)
        # Canto: a fuga pela diagonal pode ser bloqueada por inimigo.
        if paredes_proximas >= 2 and margem < 145:
            return True, 'CANTO'
        if margem < 105:
            return True, 'PAREDE'
        if margem < 155 and proximos and min(d for d, _, _ in proximos) < 215:
            return True, 'PAREDE+INIMIGO'
        if muito_perto >= 2:
            # Importante no melee: adversarios podem fechar dois lados.
            return True, 'INIMIGOS'
        return False, None


    def avaliar_cerco_v21(self, adversarios):
        """Risco REAL de ficar encurralado, nao 'estar perto de uma parede'.

        Uma parede sozinha e cobertura estrategica. O perigo aparece quando
        inimigos conseguem fechar nossas saidas ou bloquear o canto proximo.
        """
        paredes = (self.x, self.arena_width - self.x,
                   self.y, self.arena_height - self.y)
        folga = min(paredes)
        no_canto = sum(p < 142 for p in paredes) >= 2
        proximos = []
        for _, inimigo, idade in adversarios:
            ex, ey = self.prever_inimigo(inimigo, idade)
            d = distancia(self.x, self.y, ex, ey)
            if d < 260:
                proximos.append((d, angulo_para(self.x, self.y, ex, ey)))
        proximos.sort()
        if not proximos:
            return False, None
        if no_canto and proximos[0][0] < 220:
            return True, 'CANTO BLOQUEADO'
        if folga < 66 and proximos[0][0] < 190:
            return True, 'SEM ESPACO'
        if proximos[0][0] < 88:
            return True, 'COLISAO PROXIMA'
        # Dois inimigos juntos no mesmo angulo nao necessariamente nos cercam.
        perigosos = [a for d, a in proximos if d < 215]
        if len(perigosos) >= 2:
            for i, a in enumerate(perigosos):
                for b in perigosos[i + 1:]:
                    separacao = abs(delta_angulo(a, b))
                    if separacao >= 55:
                        return True, 'FOGO CRUZADO'
            if len(perigosos) >= 3:
                return True, 'AGLOMERACAO'
        return False, None


    def encontrar_saida_cerco_v20(self, adversarios, principal):
        """Escolhe direcao com menor risco ao longo dos PROXIMOS 26 TICKS.

        O custo considera parede, trajetoria de cada inimigo e abertura
        posterior. Evita simplesmente apontar para o centro com inimigos
        bloqueando a passagem.
        """
        horizonte = 26
        previsoes = []
        for _, inimigo, idade in adversarios:
            # Cache para nao recalcular a trajetoria de cada inimigo a
            # cada rumo candidato.
            pontos = [self.prever_inimigo(inimigo, idade + t)
                      for t in range(horizonte + 1)]
            previsoes.append(pontos)
        futuros = [pontos[-1] for pontos in previsoes]
        cx, cy = self.arena_width / 2, self.arena_height / 2
        centro = angulo_para(self.x, self.y, cx, cy)
        # Cobertura global: inclui corredores paralelos às paredes e
        # retorno de re, mesmo quando o inimigo esta na frente.
        direcoes = [i * 22.5 for i in range(16)]
        direcoes += [principal, centro, centro - 35, centro + 35]
        if self.rota_fuga is not None:
            direcoes.append(self.rota_fuga)
        if self.ultimo_angulo_mov is not None:
            direcoes.append(self.ultimo_angulo_mov)
        melhor = None
        for angulo in direcoes:
            xf, yf, folga_min, sinal, caminho = self.prever_movimento(
                angulo, passos=horizonte, registrar=True)
            custo = 0.0
            # A fuga precisa ser segura durante todo o movimento, nao so
            # no ponto de destino. Simular fisica de chassi e inercia.
            for tick, px, py, folga in caminho:
                if folga < RAIO_TANQUE + 3:
                    custo += 500000 + 8000 * max(0, RAIO_TANQUE + 3 - folga)
                elif folga < 52:
                    custo += (52 - folga) ** 2 * 2.4
                # Avalia todos os adversarios, mesmo fora do alvo atual.
                for pontos in previsoes:
                    ex, ey = pontos[tick]
                    d = distancia(px, py, ex, ey)
                    if d < 39:
                        custo += 90000 + 1200 * (39 - d)
                    elif d < 85:
                        custo += 6.5 * (85 - d) ** 2
                    elif d < 135:
                        custo += 0.52 * (135 - d) ** 2
            folga_final = min(xf, yf, self.arena_width - xf, self.arena_height - yf)
            custo += 1.1 * max(0.0, 145 - folga_final) ** 2
            custo -= 1500 * self.liberdade_local(xf, yf, futuros)
            # Como ultimo desempate, manter o rumo anterior evita ficar
            # trocando esquerda/direita a cada tick sem sair do canto.
            if self.rota_fuga is not None and self.turn_number < self.recalcular_fuga_em:
                custo += 24 * abs(delta_angulo(angulo, self.rota_fuga))
            if sinal != self.sentido_deslocamento:
                custo += 50
            # Pequena preferencia pelo rumo principal se as saidas forem
            # igualmente seguras, sem impedir o contorno lateral.
            custo += 1.0 * abs(delta_angulo(angulo, principal))
            if melhor is None or custo < melhor[0]:
                melhor = (custo, angulo, sinal, folga_min, (xf, yf))
        return melhor


    def encontrar_saida_cerco_v21(self, adversarios, principal):
        """Escolhe direcao com menor risco ao longo dos PROXIMOS 26 TICKS.

        O custo considera parede, trajetoria de cada inimigo e abertura
        posterior. Evita simplesmente apontar para o centro com inimigos
        bloqueando a passagem.
        """
        horizonte = 26
        previsoes = []
        for _, inimigo, idade in adversarios:
            # Cache para nao recalcular a trajetoria de cada inimigo a
            # cada rumo candidato.
            pontos = [self.prever_inimigo(inimigo, idade + t)
                      for t in range(horizonte + 1)]
            previsoes.append(pontos)
        futuros = [pontos[-1] for pontos in previsoes]
        cx, cy = self.arena_width / 2, self.arena_height / 2
        centro = angulo_para(self.x, self.y, cx, cy)
        # Cobertura global: inclui corredores paralelos às paredes e
        # retorno de re, mesmo quando o inimigo esta na frente.
        direcoes = [i * 22.5 for i in range(16)]
        direcoes += [principal, centro, centro - 35, centro + 35]
        if self.rota_fuga is not None:
            direcoes.append(self.rota_fuga)
        if self.ultimo_angulo_mov is not None:
            direcoes.append(self.ultimo_angulo_mov)
        melhor = None
        for angulo in direcoes:
            xf, yf, folga_min, sinal, caminho = self.prever_movimento(
                angulo, passos=horizonte, registrar=True)
            custo = 0.0
            # A fuga precisa ser segura durante todo o movimento, nao so
            # no ponto de destino. Simular fisica de chassi e inercia.
            for tick, px, py, folga in caminho:
                if folga < RAIO_TANQUE + 3:
                    custo += 500000 + 8000 * max(0, RAIO_TANQUE + 3 - folga)
                elif folga < 52:
                    custo += (52 - folga) ** 2 * 2.4
                # Avalia todos os adversarios, mesmo fora do alvo atual.
                for pontos in previsoes:
                    ex, ey = pontos[tick]
                    d = distancia(px, py, ex, ey)
                    if d < 39:
                        custo += 90000 + 1200 * (39 - d)
                    elif d < 85:
                        custo += 6.5 * (85 - d) ** 2
                    elif d < 135:
                        custo += 0.52 * (135 - d) ** 2
            folga_final = min(xf, yf, self.arena_width - xf, self.arena_height - yf)
            # Nao confundir proximidade de parede com encurralamento.
            # Fuga pode seguir em paralelo ao muro, mantendo cobertura.
            custo += 1.5 * max(0.0, 69 - folga_final) ** 2
            custo -= 190 * self.liberdade_local(xf, yf, futuros)
            if self.parede_defensiva is not None:
                custo += 0.06 * max(0, self.folga_parede_escolhida(xf, yf) - 195) ** 2
            # Como ultimo desempate, manter o rumo anterior evita ficar
            # trocando esquerda/direita a cada tick sem sair do canto.
            if self.rota_fuga is not None and self.turn_number < self.recalcular_fuga_em:
                custo += 24 * abs(delta_angulo(angulo, self.rota_fuga))
            if sinal != self.sentido_deslocamento:
                custo += 50
            # Pequena preferencia pelo rumo principal se as saidas forem
            # igualmente seguras, sem impedir o contorno lateral.
            custo += 1.0 * abs(delta_angulo(angulo, principal))
            if melhor is None or custo < melhor[0]:
                melhor = (custo, angulo, sinal, folga_min, (xf, yf))
        return melhor


    def decidir_movimento_v20(self, alvo):
        tempo = self.turn_number
        if tempo >= self.proxima_mudanca:
            self.sentido_orbita *= -1
            if self.personalidade == 'FANTASMA':
                self.proxima_mudanca = tempo + self.aleatorio.randint(29, 43)
            else:
                self.proxima_mudanca = tempo + self.aleatorio.randint(52, 92)
        if self.personalidade == 'FANTASMA' and tempo >= self.proxima_finta:
            # Pequena finta angular, SEM frear o tanque.
            self.offset_finta = self.aleatorio.choice((-16.0, -9.0, 9.0, 16.0))
            self.proxima_finta = tempo + self.aleatorio.randint(16, 24)

        cx, cy = self.arena_width / 2, self.arena_height / 2
        # Falha operacional por encalhe: sempre volta a tentar mover.
        if self.posicao_anterior is not None and tempo > 18 and distancia(
                self.x, self.y, *self.posicao_anterior) < 0.35:
            self.ticks_parado += 1
        else:
            self.ticks_parado = 0
        self.posicao_anterior = (self.x, self.y)
        if self.ticks_parado >= 16 and tempo >= self.destravar_ate:
            self.destravar_ate = tempo + 16
            self.ticks_parado = 0
            print('[Ariete P2] Recuperacao anti-parada iniciada', flush=True)
        if tempo < self.destravar_ate:
            centro = angulo_para(self.x, self.y, cx, cy)
            adversarios = self.adversarios_para_fuga()
            _, angulo, sinal, _, _ = self.encontrar_saida_cerco(adversarios, centro)
            self.estado = 'DESTRAVA'
            self.executar_deslocamento(angulo, sinal)
            return

        borda = min(self.x, self.y, self.arena_width - self.x,
                    self.arena_height - self.y)
        # Antes de pensar em atacar ou bater, evita ser encurralado.
        # A fuga nao perde foco de radar nem de canhao: apenas muda chassi.
        adversarios = self.adversarios_para_fuga()
        risco_cerco, razao_cerco = self.avaliar_cerco(adversarios)
        if risco_cerco:
            self.cerco_ate = max(self.cerco_ate, tempo + 17)
        anticerco = risco_cerco or tempo < self.cerco_ate
        if anticerco:
            centro_ang = angulo_para(self.x, self.y, cx, cy)
            direcao_referencia = self.rota_fuga if self.rota_fuga is not None else centro_ang
            custo, angulo, sinal, _, _ = self.encontrar_saida_cerco(
                adversarios, direcao_referencia)
            if (self.rota_fuga is None or tempo >= self.recalcular_fuga_em
                    or abs(delta_angulo(angulo, self.rota_fuga)) > 110):
                self.rota_fuga = angulo
                self.recalcular_fuga_em = tempo + 10
            self.estado = 'ANTICERCO'
            self.abalroar_ate = 0
            self.abalroar_cooldown_ate = max(self.abalroar_cooldown_ate, tempo + 20)
            if tempo - self.ultima_mensagem_cerco >= 32:
                print(f'[Ariete P2] ANTICERCO: {razao_cerco or "saida segura"} '
                      f'| folga={borda:.0f}px | rumo={angulo:.0f}°', flush=True)
                self.ultima_mensagem_cerco = tempo
            self.executar_deslocamento(angulo, sinal)
            return
        # Fora de risco, mantém integralmente o comportamento ofensivo.
        self.rota_fuga = None
        emergencia = borda < 57 or tempo <= self.parede_ate
        permite_abalroar = self.personalidade not in ('FANTASMA', 'SOBREVIVENTE')
        abalroar = permite_abalroar and not emergencia and self.pode_abalroar(alvo)
        id_alvo = alvo[0] if alvo else None

        if alvo is None:
            principal = (angulo_para(self.x, self.y, cx, cy)
                         if borda < 115 else self.direction + 24 * self.sentido_orbita)
            distancia_desejada = 190
            alvo_xy = None
            self.estado = 'BUSCA'
        else:
            _, inimigo, ex, ey, d, idade = alvo
            alvo_xy = (ex, ey)
            angulo_alvo = angulo_para(self.x, self.y, ex, ey)
            distancia_desejada = self.configuracao()['distancia_ideal']
            if self.personalidade == 'DUELISTA':
                distancia_desejada = 205.0
            elif self.personalidade == 'SOBREVIVENTE':
                distancia_desejada = 265.0
            elif self.personalidade == 'FANTASMA':
                distancia_desejada = 215.0
            elif self.personalidade == 'EXECUTOR':
                distancia_desejada = 140.0
            if abalroar:
                # A frente do tanque aponta para a posicao futura da presa.
                antecipacao = limitar(d / 17.0, 2, 13)
                px, py = self.prever_inimigo(inimigo, idade + antecipacao)
                principal = angulo_para(self.x, self.y, px, py)
                alvo_xy = (px, py)
                distancia_desejada = 30
                self.estado = 'ABALROA'
            else:
                # Longe: avanca em diagonal; perto: desvia lateralmente.
                # Ao contrario da V2, melee NAO tenta ficar a 345 px.
                if self.personalidade == 'SOBREVIVENTE':
                    ang_orbita = 118 if d < 270 else (88 if d < 390 else 55)
                    self.estado = 'REPOSICIONA'
                elif self.personalidade == 'FANTASMA':
                    ang_orbita = (98 if d < 240 else 70) + self.offset_finta
                    self.estado = 'ESQUIVA'
                elif self.personalidade == 'DUELISTA':
                    ang_orbita = 94 if d < 260 else 46
                    self.estado = 'ORBITA' if d < 260 else 'APROXIMA'
                elif self.personalidade == 'EXECUTOR':
                    ang_orbita = 63 if d < 200 else 25
                    self.estado = 'ORBITA' if d < 200 else 'APROXIMA'
                elif d > 295:
                    ang_orbita = 26
                    self.estado = 'APROXIMA'
                elif d > 225:
                    ang_orbita = 42
                    self.estado = 'APROXIMA'
                elif d > 130:
                    ang_orbita = 76
                    self.estado = 'ORBITA'
                else:
                    ang_orbita = 108
                    self.estado = 'ORBITA'
                principal = angulo_alvo + self.sentido_orbita * ang_orbita
                if tempo < self.esquiva_ate:
                    self.estado = 'ESQUIVA'

        if emergencia:
            self.estado = 'FUGA_PAREDE'
            principal = angulo_para(self.x, self.y, cx, cy)
            abalroar = False
            self.abalroar_ate = 0
            self.abalroar_cooldown_ate = max(self.abalroar_cooldown_ate, tempo + 30)

        candidatos = [principal + a for a in (0, -20, 20, -45, 45, -75, 75, 135, -135, 180)]
        centro = angulo_para(self.x, self.y, cx, cy)
        candidatos.extend([centro, centro - 35, centro + 35])
        if self.ultimo_angulo_mov is not None:
            candidatos.append(self.ultimo_angulo_mov)

        # Cache: evita recalcular o movimento de dezenas de inimigos para
        # cada angulo candidato, o que poderia estourar o tempo do tick.
        pos_outros = []
        for chave, inimigo in self.inimigos.items():
            idade = tempo - inimigo['t']
            if idade > 20 or inimigo['energia'] <= 0:
                continue
            ix, iy = self.prever_inimigo(inimigo, idade + 8)
            pos_outros.append((chave, ix, iy))

        melhor = None
        for ang in candidatos:
            px, py, folga, sinal = self.prever_movimento(ang, passos=14)
            # Parede sempre tem prioridade sobre ataque e abalroamento.
            custo = 12.0 * max(0.0, MARGEM_SEGURANCA - folga) ** 2
            if folga < RAIO_TANQUE + 5:
                custo += 110000
            elif folga < 43:
                custo += 12000

            # Outros inimigos sao obstaculos, exceto alvo de abalroamento.
            for chave, ix, iy in pos_outros:
                if abalroar and chave == id_alvo:
                    continue
                di = distancia(px, py, ix, iy)
                raio = 78 if chave == id_alvo else 68
                if self.personalidade == 'SOBREVIVENTE':
                    raio += 30
                custo += 1.2 * max(0.0, raio - di) ** 2

            if alvo_xy is not None:
                dist_final = distancia(px, py, *alvo_xy)
                if abalroar:
                    custo += 1.6 * max(0.0, dist_final - 35) ** 2
                else:
                    custo += (0.95 * max(0.0, dist_final - distancia_desejada) ** 2
                              + 1.20 * max(0.0, distancia_desejada - 15 - dist_final) ** 2)
            elif borda < 120:
                custo += 0.50 * distancia(px, py, cx, cy) ** 2

            if self.enemy_count > 2 and not abalroar:
                custo += 0.025 * max(0.0, 135 - distancia(px, py, cx, cy)) ** 2
            custo += 1.5 * abs(delta_angulo(ang, principal))
            custo += 18 if sinal != self.sentido_deslocamento else 0
            if emergencia:
                custo += 5.5 * abs(delta_angulo(ang, centro))

            if melhor is None or custo < melhor[0]:
                melhor = (custo, ang, sinal)

        _, angulo, sinal = melhor
        self.ultimo_angulo_mov = angulo
        self.sentido_deslocamento = sinal
        rumo_chassi = angulo if sinal == 1 else angulo + 180
        self.set_turn_left(delta_angulo(rumo_chassi, self.direction))
        if sinal == 1:
            self.set_forward(float('inf'))
        else:
            self.set_back(float('inf'))


    def decidir_movimento_v25(self, alvo):
        tempo = self.turn_number
        if tempo >= self.proxima_mudanca:
            self.sentido_orbita *= -1
            if self.personalidade == 'FANTASMA':
                self.proxima_mudanca = tempo + self.aleatorio.randint(29, 43)
            else:
                self.proxima_mudanca = tempo + self.aleatorio.randint(52, 92)
        if self.personalidade == 'FANTASMA' and tempo >= self.proxima_finta:
            # Pequena finta angular, SEM frear o tanque.
            self.offset_finta = self.aleatorio.choice((-16.0, -9.0, 9.0, 16.0))
            self.proxima_finta = tempo + self.aleatorio.randint(16, 24)

        cx, cy = self.arena_width / 2, self.arena_height / 2
        # Recuperacao anti-parada. Mantem a movimentacao do 2.2, sem a
        # recuperacao frequente por oscilacao da patrulha de borda.
        if self.posicao_anterior is not None and tempo > 18 and distancia(
                self.x, self.y, *self.posicao_anterior) < 0.35:
            self.ticks_parado += 1
        else:
            self.ticks_parado = 0
        self.posicao_anterior = (self.x, self.y)
        if self.ticks_parado >= 16 and tempo >= self.destravar_ate:
            self.destravar_ate = tempo + 16
            self.ticks_parado = 0
            print('[Ariete P2.5] Recuperacao anti-parada iniciada', flush=True)
        if tempo < self.destravar_ate:
            centro = angulo_para(self.x, self.y, cx, cy)
            adversarios = self.adversarios_para_fuga()
            _, angulo, sinal, _, _ = self.encontrar_saida_cerco(adversarios, centro)
            self.estado = 'DESTRAVA'
            self.executar_deslocamento(angulo, sinal)
            return

        borda = min(self.x, self.y, self.arena_width - self.x,
                    self.arena_height - self.y)
        # Antes de pensar em atacar ou bater, evita ser encurralado.
        # A fuga nao perde foco de radar nem de canhao: apenas muda chassi.
        adversarios = self.adversarios_para_fuga()
        risco_cerco, razao_cerco = self.avaliar_cerco(adversarios)
        if risco_cerco:
            self.cerco_ate = max(self.cerco_ate, tempo + 9)
        anticerco = risco_cerco or tempo < self.cerco_ate
        if anticerco:
            centro_ang = angulo_para(self.x, self.y, cx, cy)
            direcao_referencia = self.rota_fuga if self.rota_fuga is not None else centro_ang
            custo, angulo, sinal, _, _ = self.encontrar_saida_cerco(
                adversarios, direcao_referencia)
            if (self.rota_fuga is None or tempo >= self.recalcular_fuga_em
                    or abs(delta_angulo(angulo, self.rota_fuga)) > 110):
                self.rota_fuga = angulo
                self.recalcular_fuga_em = tempo + 10
            self.estado = 'ANTICERCO'
            self.abalroar_ate = 0
            self.abalroar_cooldown_ate = max(self.abalroar_cooldown_ate, tempo + 20)
            if tempo - self.ultima_mensagem_cerco >= 32:
                print(f'[Ariete P2.5] ANTICERCO: {razao_cerco or "saida segura"} '
                      f'| folga={borda:.0f}px | rumo={angulo:.0f}°', flush=True)
                self.ultima_mensagem_cerco = tempo
            self.executar_deslocamento(angulo, sinal)
            return
        # Fora de risco, mantém integralmente o comportamento ofensivo.
        self.rota_fuga = None
        emergencia = borda < 57 or tempo <= self.parede_ate
        # Bater em um tanque no melee expoe as costas a outros atacantes.
        # So o EXECUTOR pode aproveitar um abate extremamente favoravel.
        permite_abalroar = self.personalidade == 'EXECUTOR'
        abalroar = permite_abalroar and not emergencia and self.pode_abalroar(alvo)
        id_alvo = alvo[0] if alvo else None

        if alvo is None:
            principal = (angulo_para(self.x, self.y, cx, cy)
                         if borda < 115 else self.direction + 24 * self.sentido_orbita)
            distancia_desejada = 190
            alvo_xy = None
            self.estado = 'BUSCA'
        else:
            _, inimigo, ex, ey, d, idade = alvo
            alvo_xy = (ex, ey)
            angulo_alvo = angulo_para(self.x, self.y, ex, ey)
            distancia_desejada = self.configuracao()['distancia_ideal']
            if self.personalidade == 'DUELISTA':
                distancia_desejada = 205.0
            elif self.personalidade == 'SOBREVIVENTE':
                distancia_desejada = 265.0
            elif self.personalidade == 'FANTASMA':
                distancia_desejada = 215.0
            elif self.personalidade == 'EXECUTOR':
                distancia_desejada = 140.0
            if abalroar:
                # A frente do tanque aponta para a posicao futura da presa.
                antecipacao = limitar(d / 17.0, 2, 13)
                px, py = self.prever_inimigo(inimigo, idade + antecipacao)
                principal = angulo_para(self.x, self.y, px, py)
                alvo_xy = (px, py)
                distancia_desejada = 30
                self.estado = 'ABALROA'
            else:
                # Longe: avanca em diagonal; perto: desvia lateralmente.
                # Ao contrario da V2, melee NAO tenta ficar a 345 px.
                if self.personalidade == 'SOBREVIVENTE':
                    ang_orbita = 118 if d < 270 else (88 if d < 390 else 55)
                    self.estado = 'REPOSICIONA'
                elif self.personalidade == 'FANTASMA':
                    ang_orbita = (98 if d < 240 else 70) + self.offset_finta
                    self.estado = 'ESQUIVA'
                elif self.personalidade == 'DUELISTA':
                    ang_orbita = 94 if d < 260 else 46
                    self.estado = 'ORBITA' if d < 260 else 'APROXIMA'
                elif self.personalidade == 'EXECUTOR':
                    ang_orbita = 63 if d < 200 else 25
                    self.estado = 'ORBITA' if d < 200 else 'APROXIMA'
                elif d > 295:
                    ang_orbita = 26
                    self.estado = 'APROXIMA'
                elif d > 225:
                    ang_orbita = 42
                    self.estado = 'APROXIMA'
                elif d > 130:
                    ang_orbita = 76
                    self.estado = 'ORBITA'
                else:
                    ang_orbita = 108
                    self.estado = 'ORBITA'
                principal = angulo_alvo + self.sentido_orbita * ang_orbita
                if tempo < self.esquiva_ate:
                    self.estado = 'ESQUIVA'

        if emergencia:
            self.estado = 'FUGA_PAREDE'
            principal = angulo_para(self.x, self.y, cx, cy)
            abalroar = False
            self.abalroar_ate = 0
            self.abalroar_cooldown_ate = max(self.abalroar_cooldown_ate, tempo + 30)

        candidatos = [principal + a for a in (0, -20, 20, -45, 45, -75, 75, 135, -135, 180)]
        centro = angulo_para(self.x, self.y, cx, cy)
        candidatos.extend([centro, centro - 35, centro + 35])
        if self.ultimo_angulo_mov is not None:
            candidatos.append(self.ultimo_angulo_mov)

        # Cache: evita recalcular o movimento de dezenas de inimigos para
        # cada angulo candidato, o que poderia estourar o tempo do tick.
        pos_outros = []
        for chave, inimigo in self.inimigos.items():
            idade = tempo - inimigo['t']
            if idade > 20 or inimigo['energia'] <= 0:
                continue
            ix, iy = self.prever_inimigo(inimigo, idade + 8)
            pos_outros.append((chave, ix, iy))

        melhor = None
        for ang in candidatos:
            px, py, folga, sinal = self.prever_movimento(ang, passos=14)
            # Parede sempre tem prioridade sobre ataque e abalroamento.
            custo = 12.0 * max(0.0, MARGEM_SEGURANCA - folga) ** 2
            if folga < RAIO_TANQUE + 5:
                custo += 110000
            elif folga < 43:
                custo += 12000

            # Outros inimigos sao obstaculos, exceto alvo de abalroamento.
            for chave, ix, iy in pos_outros:
                if abalroar and chave == id_alvo:
                    continue
                di = distancia(px, py, ix, iy)
                raio = 78 if chave == id_alvo else 68
                if self.personalidade == 'SOBREVIVENTE':
                    raio += 30
                custo += 1.2 * max(0.0, raio - di) ** 2

            if alvo_xy is not None:
                dist_final = distancia(px, py, *alvo_xy)
                if abalroar:
                    custo += 1.6 * max(0.0, dist_final - 35) ** 2
                else:
                    custo += (0.95 * max(0.0, dist_final - distancia_desejada) ** 2
                              + 1.20 * max(0.0, distancia_desejada - 15 - dist_final) ** 2)
            elif borda < 120:
                custo += 0.50 * distancia(px, py, cx, cy) ** 2

            if self.enemy_count > 2 and not abalroar:
                custo += 0.025 * max(0.0, 135 - distancia(px, py, cx, cy)) ** 2
                # V2.5: preferencia leve por flanco, SEM rota obrigatoria
                # ate a borda. O alvo continua sendo prioridade.
                # Nunca forca trajeto ate a parede. Mantem toda logica do
                # V2.0 quando resta 1 ou 2 inimigos, inclusive rotas anticerco.
                # O ponto final continua livre para seguir/atacar o alvo.
                folgas = sorted((px, py,
                                 self.arena_width - px, self.arena_height - py))
                # Prefere um pouco os flancos, sem sair do combate por isso.
                # A faixa 175-230 e apenas preferencia, nao objetivo fixo.
                custo += 0.035 * max(0.0, folgas[0] - 230.0) ** 2
                # Evita aproximar-se simultaneamente de duas paredes (cantos).
                custo += 0.45 * max(0.0, 145.0 - folgas[1]) ** 2
            # Em multiplayer, preservar distancia de OUTROS inimigos nao
            # pode impedir perseguir o alvo escolhido. Risco moderado.
            if not abalroar:
                for chave, ix, iy in pos_outros:
                    if chave != id_alvo:
                        di = distancia(px, py, ix, iy)
                        custo += 0.055 * max(0.0, 180.0 - di) ** 2
            custo += 1.5 * abs(delta_angulo(ang, principal))
            custo += 18 if sinal != self.sentido_deslocamento else 0
            if emergencia:
                custo += 5.5 * abs(delta_angulo(ang, centro))

            if melhor is None or custo < melhor[0]:
                melhor = (custo, ang, sinal)

        _, angulo, sinal = melhor
        self.executar_deslocamento(angulo, sinal)


    def selecionar_borda(self, adversarios):
        """Escolhe uma faixa proxima de uma parede distante de aglomeracoes.

        Evita cantos e troca desnecessaria de lado. Pontos de parada nao sao
        usados: o tanque continuara se deslocando paralelo a borda escolhida.
        """
        w, h = self.arena_width, self.arena_height
        folga = min(DISTANCIA_BORDA_ALVO, w * 0.23, h * 0.23)
        mx = min(MARGEM_CANTO, w * 0.30)
        my = min(MARGEM_CANTO, h * 0.30)
        candidatos = []
        for nome in ('OESTE', 'LESTE', 'SUL', 'NORTE'):
            if nome in ('OESTE', 'LESTE'):
                x = folga if nome == 'OESTE' else w - folga
                ys = (limitar(self.y, my, h - my), h * 0.35, h * 0.65)
                pontos = [(x, y) for y in ys]
            else:
                y = folga if nome == 'SUL' else h - folga
                xs = (limitar(self.x, mx, w - mx), w * 0.35, w * 0.65)
                pontos = [(x, y) for x in xs]
            for px, py in pontos:
                custo = 0.38 * distancia(self.x, self.y, px, py)
                for _, inimigo, idade in adversarios:
                    ex, ey = self.prever_inimigo(inimigo, idade + 12)
                    d = distancia(px, py, ex, ey)
                    custo += 0.0032 * max(0.0, 410 - d) ** 2
                    if d < 135:
                        custo += 140
                # Histerese: permanecer na parede segura economiza travessias.
                if nome == self.parede_defensiva:
                    custo -= 85
                candidatos.append((custo, nome, (px, py)))
        _, nome, ponto = min(candidatos, key=lambda item: item[0])
        if nome != self.parede_defensiva:
            self.ultimo_angulo_mov = None
            self.parede_defensiva = nome
            self.sentido_patrulha = self.sentido_orbita
        self.ponto_defensivo = ponto
        # Durante o radar inicial, recalcular cedo com os inimigos descobertos.
        self.reavaliar_parede_em = self.turn_number + (7 if not self.varredura_inicial_completa else 42)
        if self.turn_number - self.ultima_mensagem_borda >= 75:
            print(f'[Ariete P2.1] Borda defensiva: {nome} | ponto {ponto}', flush=True)
            self.ultima_mensagem_borda = self.turn_number


    def folga_parede_escolhida(self, x, y):
        if self.parede_defensiva == 'OESTE':
            return x
        if self.parede_defensiva == 'LESTE':
            return self.arena_width - x
        if self.parede_defensiva == 'SUL':
            return y
        if self.parede_defensiva == 'NORTE':
            return self.arena_height - y
        return min(x, y, self.arena_width - x, self.arena_height - y)


    def rumo_patrulha_borda(self):
        """Mantem movimento tangencial em vez de parar ou mirar o centro."""
        if self.parede_defensiva in ('OESTE', 'LESTE'):
            t = self.y
            limite_inf = MARGEM_CANTO
            limite_sup = self.arena_height - MARGEM_CANTO
            if t < limite_inf + 18:
                self.sentido_patrulha = 1
            elif t > limite_sup - 18:
                self.sentido_patrulha = -1
            return 90.0 if self.sentido_patrulha > 0 else 270.0
        t = self.x
        limite_inf = MARGEM_CANTO
        limite_sup = self.arena_width - MARGEM_CANTO
        if t < limite_inf + 18:
            self.sentido_patrulha = 1
        elif t > limite_sup - 18:
            self.sentido_patrulha = -1
        return 0.0 if self.sentido_patrulha > 0 else 180.0


    def run(self) -> None:
        # Cada round deve recomecar com memoria tatica limpa.
        self.inimigos.clear()
        self.alvo_id = None
        self.trava_alvo_ate = 0
        self.abalroar_ate = 0
        self.abalroar_cooldown_ate = 0
        self.impactos_abalroando = 0
        self.sentido_orbita = self.aleatorio.choice((-1, 1))
        self.proxima_mudanca = 70
        self.esquiva_ate = 0
        self.parede_ate = 0
        self.ultimo_impacto = -100
        self.sentido_deslocamento = 1
        self.ultimo_angulo_mov = None
        self.estado = 'BUSCA'
        self.modo_batalha = None
        self.varredura_inicial_completa = False
        self.varredura_inicial_graus = 0.0
        self.radar_direcao_anterior = None
        self.inimigos_mapeados.clear()
        self.ultimo_log_tiro = -100
        self.cerco_ate = 0
        self.rota_fuga = None
        self.recalcular_fuga_em = 0
        self.ultima_mensagem_cerco = -100
        self.memorias_mira['MELEE'].clear()
        self.memorias_mira['DUELO'].clear()
        self.padroes_esquiva = self.memorias_mira['MELEE']
        self.ondas_disparos.clear()
        self.tiro_pendente = None
        self.plano_mira = None
        self.ultimo_log_dispersao = -100
        self.personalidade = 'CACADOR'
        self.personalidade_ate = 0
        self.fantasma_ate = 0
        self.proxima_finta = 0
        self.offset_finta = 0.0
        self.posicao_anterior = None
        self.ticks_parado = 0
        self.destravar_ate = 0
        # Limpeza de estado entre rodadas; multiplayer nao vaza para duelo.
        self.historico_movimento.clear()
        self.desbloqueio_angulo = None
        self.parede_defensiva = None
        self.ponto_defensivo = None
        self.reavaliar_parede_em = 0
        self.ultima_mensagem_borda = -100
        self.sentido_patrulha = self.sentido_orbita
        self.set_fire_assist(False)
        while self.running:
            self.configurar_modo()
            self.atualizar_varredura_inicial()
            alvo = self.escolher_alvo()
            self.selecionar_personalidade(alvo)
            self.radar(alvo)
            self.decidir_movimento(alvo)
            self.mirar(alvo)
            self.go()  # envia chassi, radar, canhao e tiro no mesmo tick


if __name__ == '__main__':
    ArietePersonalidades().start()
