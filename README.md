# Ariete Personalidades 2.5

- Acadêmicos: Nathan Ritter Wendling, Marco Antônio Schons Santos, Eduardo Augusto Romio Nofre e Pedro Henrique Bender

Bot desenvolvido em **Python** para o [Robocode Tank
Royale](https://robocode.dev/), com estratégias adaptativas para
partidas com múltiplos adversários (**MELEE**) e confrontos individuais
(**DUELO**).

## Funcionalidades

-   Alternância automática entre MELEE e DUELO conforme a quantidade de
    inimigos vivos.
-   Cinco personalidades dinâmicas: **CAÇADOR**, **DUELISTA**,
    **EXECUTOR**, **FANTASMA** e **SOBREVIVENTE**.
-   Radar com varredura inicial de 360° e seleção inteligente de alvos.
-   Previsão de movimento dos adversários e mira adaptativa.
-   Escolha dinâmica da potência dos disparos.
-   Movimentação tática com esquiva, órbita, aproximação e prevenção de
    cercos.
-   Abalroamento seletivo em situações favoráveis.

## Modos de batalha

  -----------------------------------------------------------------------
  Modo                                Estratégia
  ----------------------------------- -----------------------------------
  **MELEE**                           Para dois ou mais adversários.
                                      Utiliza prioridades da versão 2.1,
                                      com foco ofensivo e atenção ao
                                      risco de fogo cruzado e cerco.

  **DUELO**                           Para um adversário. Preserva as
                                      prioridades e a movimentação da
                                      versão 2.0.
  -----------------------------------------------------------------------

## Personalidades

  -----------------------------------------------------------------------
  Personalidade                       Comportamento
  ----------------------------------- -----------------------------------
  **CAÇADOR**                         Busca e pressiona os adversários.

  **DUELISTA**                        Prioriza o combate individual.

  **EXECUTOR**                        Aproveita oportunidades para
                                      finalizar alvos enfraquecidos.

  **FANTASMA**                        Utiliza movimentação evasiva e
                                      fintas.

  **SOBREVIVENTE**                    Prioriza a sobrevivência sob
                                      pressão.
  -----------------------------------------------------------------------

As personalidades são escolhidas automaticamente conforme as condições
da batalha.

## Arquivos

``` text
.
├── ArietePersonalidades.py
└── ArietePersonalidades.json
```

Mantenha os dois arquivos no mesmo diretório: o código carrega
automaticamente o JSON correspondente para obter os metadados do bot.

## Requisitos e execução

-   Python 3.x
-   Robocode Tank Royale
-   API Python do Robocode Tank Royale

Configure o ambiente conforme a documentação oficial do Robocode Tank
Royale e inicie o bot pelo ambiente configurado.

## Versão

-   **Nome:** Ariete Personalidades
-   **Versão:** 2.5
-   **Autor:** Ariete
-   **Linguagem:** Python 3.x

**Destaque da versão 2.5:** MELEE utiliza as prioridades da versão 2.1
com perseguição mais ofensiva; DUELO mantém a lógica de prioridades e
movimentação da versão 2.0.
