🇧🇷 Português · [🇺🇸 English](README.en.md)

# Pomar Central de Notificações

Abre pelo clique na data e hora: histórico de notificações agrupado por app e widgets de calendário, relógio mundial, clima e lembretes.

Faz parte do **[Pomar OS](https://github.com/Pomar-OS/pomar-os)**, que dá o jeito do Mac a qualquer computador com Ubuntu 24.04, principalmente aos Macs antigos. O desenvolvimento acontece no `pomar-os`; este repositório é uma cópia sincronizada a cada versão, para quem quer estudar ou reaproveitar só este programa.

![Central de Notificações](https://raw.githubusercontent.com/Pomar-OS/pomar-os/main/docs/imagens/central-de-notificacoes.webp)

## O que faz

- Histórico agrupado por app, com tempo relativo, Limpar e Limpar Tudo; o clique abre o app
- Widgets: Calendário, Relógio Mundial, Clima (open-meteo, só com a cidade que você escolher) e Lembretes
- Ponto azul na barra quando há notificações não lidas
- Só observa: as notificações continuam sendo do Plasma
- Widgets também na Mesa: clique direito ▸ Editar Widgets…, tamanhos Pequeno, Médio e Grande, encaixe na grade e cores que se apagam quando uma janela os cobre

## Usar

O jeito mais simples é instalar o Pomar OS inteiro: veja o [guia de instalação](https://github.com/Pomar-OS/pomar-os/blob/main/docs/INSTALAR.md).

Para estudar ou rodar só este programa num Ubuntu 24.04 com KDE Plasma 5, o código está em `src/` (com `src/comum/`, a biblioteca comum dos apps). As dependências de cada app estão na etapa `75-macos.sh` do pomar-os.

Os nomes que aparecem na tela vêm do pacote de marca (`src/comum/marca.py`).

## Testes

Os arquivos `teste_*.py` rodam sem tela (`QT_QPA_PLATFORM=offscreen`), com dados e serviços falsos.

## Licença e autores

GPL-3.0. Criado por **Alan Grossi** e **Claude** (Anthropic), 2026.

