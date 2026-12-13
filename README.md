# Tradutor

Tradutor de tela para **português do Brasil**, que roda 100% local. Você aperta um atalho, desenha um retângulo em volta de um texto em qualquer lugar da tela (mangá, jogo, vídeo, site, programa) e a tradução aparece numa janelinha perto do cursor. Também traduz o texto selecionado.

Foi feito para traduzir de inglês, alemão, japonês, coreano e outros idiomas, usando um modelo de linguagem **pequeno (≤1B parâmetros)** que roda rápido numa GPU modesta. Quando o texto está em inglês, mostra também uma **tabela de vocabulário** (palavra → significado) para ajudar a aprender inglês.

## Uso

| Atalho | O que faz |
|---|---|
| **Meta+S** | Congela e escurece a tela. Arraste um retângulo sobre o texto e, ao soltar, ele é lido (OCR) e traduzido. Esc ou botão direito cancelam |
| **Meta+Shift+T** | Traduz o texto selecionado com o mouse (se não houver seleção, usa o que está no Ctrl+C) |

A janelinha com a tradução:

- aparece perto do cursor e mostra em cinza o texto original lido;
- copia a tradução para o clipboard automaticamente;
- para textos em inglês, lista abaixo da tradução cada palavra com o significado no contexto;
- fecha com Esc, clicando fora ou no ✕.

Os atalhos só existem enquanto o app está aberto (ícone na bandeja do sistema). Ao fechar o app, as teclas voltam a ficar livres.

```bash
uv run tradutor              # abre o app na bandeja
uv run tradutor --sair       # fecha o app
uv run tradutor --traduzir "Hello there"   # traduz um texto direto (teste rápido)
uv run tradutor --selecionar # o mesmo que Meta+S
uv run tradutor --texto      # o mesmo que Meta+Shift+T
```

Depois da primeira execução, ele também aparece no menu de aplicativos do KDE como **Tradutor**.

## Como funciona

```mermaid
flowchart LR
    A["Meta+S"] --> B["Captura da tela<br/>(KWin ScreenShot2)"]
    B --> C["Tela congelada:<br/>usuário arrasta o retângulo"]
    C --> D["OCR<br/>(RapidOCR / PP-OCR)"]
    T["Meta+Shift+T"] --> S["Texto selecionado<br/>(wl-paste)"]
    D --> E["Tradução em streaming<br/>(Ollama + Gemma 3 1B)"]
    S --> E
    E --> F["Janelinha perto do cursor<br/>+ clipboard"]
    E --> G["Vocabulário EN → PT<br/>(só para inglês)"]
    G --> F
```

1. **Atalhos globais:** o app registra os atalhos pelo portal XDG `GlobalShortcuts`, a forma oficial no Wayland. Eles são liberados quando o app fecha.
2. **Seleção da área (Meta+S):** o app pede ao KWin uma imagem da tela (`org.kde.KWin.ScreenShot2.CaptureActiveScreen`) e mostra essa imagem em tela cheia, escurecida. O retângulo arrastado é recortado direto da imagem. Por isso o que você vê na seleção é exatamente o que vai para o OCR, mesmo que a tela por baixo mude (um vídeo, por exemplo).
3. **OCR:** o recorte vai para o RapidOCR. Primeiro tenta o modelo multilíngue PP-OCRv6 (inglês, alemão, japonês, chinês…). Se a confiança ficar baixa, tenta o modelo coreano PP-OCRv5, porque o multilíngue não lê Hangul. As linhas lidas são agrupadas em parágrafos pela distância vertical entre elas. Japonês e chinês são unidos sem espaço.
4. **Texto selecionado (Meta+Shift+T):** num app sem foco, o Qt não consegue ler a seleção no Wayland. Por isso o app usa o `wl-paste --primary`, que usa o protocolo *data-control* do KWin. Sem o `wl-clipboard`, ele cai no Klipper e lê só o Ctrl+C.
5. **Tradução:** o texto é dividido em pedaços de até cerca de 400 caracteres, porque modelos de 1B pioram com entradas longas. Cada pedaço vai para o Ollama com um prompt de sistema e três exemplos de tradução (*few-shot*). Um desses exemplos é uma pergunta, para ensinar o modelo a traduzir perguntas em vez de respondê-las. A resposta chega em streaming e aparece na janela enquanto é gerada. Se o modelo entrar em loop repetindo uma frase, o que pode acontecer com OCR ruim, o pedaço é cortado com "[…]".
6. **Vocabulário:** se o texto for detectado como inglês, as palavras únicas (até 40) vão para o mesmo modelo, junto com a frase original. A saída é JSON forçado por *schema* do Ollama, com uma chave obrigatória por palavra, então nenhuma fica de fora. Assim a tradução de cada palavra segue o sentido usado na frase.
7. **Janelinha perto do cursor:** no Wayland, um app não sabe onde está o cursor nem pode posicionar a própria janela. Um pequeno script do KWin (`kwin_placement.js`), carregado só enquanto o app roda, posiciona a janela no cursor, mantém dentro da tela e dá foco a ela.

### Por que um executável próprio do Python?

A captura de tela do KWin (`ScreenShot2`) é restrita. O KWin só atende o executável declarado num arquivo `.desktop` com `X-KDE-DBUS-Restricted-Interfaces=org.kde.KWin.ScreenShot2`. Se a permissão fosse dada ao Python do sistema, qualquer script Python poderia capturar a tela.

Por isso, ao iniciar, o app se reexecuta com uma **cópia própria do interpretador** (`.venv/bin/tradutor-python`). O `~/.local/share/applications/tradutor.desktop`, criado automaticamente, autoriza só esse executável.

## Tecnologias

| Parte | Tecnologia |
|---|---|
| Linguagem / pacotes | Python 3.12, [uv](https://docs.astral.sh/uv/) |
| Interface (bandeja, janelinha, seleção) | [PySide6](https://doc.qt.io/qtforpython-6/) (Qt 6) |
| Modelo de tradução | [Gemma 3 1B](https://ai.google.dev/gemma) instruct, quantizado em 8 bits (`gemma3:1b-it-q8_0`) |
| Servidor do modelo | [Ollama](https://ollama.com), API `/api/chat` com streaming e *structured outputs* (JSON schema) |
| Aceleração | GPU AMD via Vulkan (testado numa RX 580 8 GB). Também roda só na CPU |
| OCR | [RapidOCR](https://github.com/RapidAI/RapidOCR) + [ONNX Runtime](https://onnxruntime.ai) (CPU), modelos PP-OCRv6 multilíngue e PP-OCRv5 coreano |
| Integração com o desktop | D-Bus via [dbus-fast](https://github.com/Bluetooth-Devices/dbus-fast): portal XDG GlobalShortcuts, KWin ScreenShot2 e KWin Scripting |
| Clipboard / seleção | [wl-clipboard](https://github.com/bugaevc/wl-clipboard) (`wl-paste`, `wl-copy`), com o Klipper como alternativa |
| HTTP | [httpx](https://www.python-httpx.org) |

### Por que Gemma 3 1B?

Comparei tradutores de até 1B com 20 frases de teste (interface, jogo, gíria, notícia e mangá, em inglês, alemão, japonês e coreano). O corpus está em `bench/corpus.json`.

| Candidato | Resultado |
|---|---|
| **gemma3:1b-it-q8_0 + few-shot** | ✅ Português do Brasil natural, menos erros, ~0,4 s por frase |
| gemma3:1b (4 bits) / QAT | Mesma velocidade, mais erros de sentido |
| gemma3:1b fp16 | Mais lento e não melhor que o de 8 bits |
| NLLB-200 600M (Meta) | Escreve em português de Portugal ("tens", "diz-me") e erra gírias |
| qwen3:0.6b | Saída quebrada (trechos em inglês, loops) |

Inglês e alemão saem bons. Japonês e coreano ficam compreensíveis, mas erram nuances em cerca de 1 a cada 4 frases, o limite de um modelo desse tamanho. Para medir de novo:

```bash
uv run bench/run.py                          # modelo padrão
uv run bench/run.py gemma3:1b-it-q8_0 outro  # compara modelos do Ollama
```

## Instalação

Requisitos: **KDE Plasma 6 no Wayland**, [uv](https://docs.astral.sh/uv/) e [Ollama](https://ollama.com).

```bash
sudo apt install wl-clipboard          # recomendado (ler a seleção sem Ctrl+C)
ollama pull gemma3:1b-it-q8_0           # modelo de tradução (~1 GB)
git clone https://github.com/DevRGS/tradutor-real-time.git
cd tradutor-real-time
uv run tradutor
```

Os modelos de OCR (~30 MB) são baixados automaticamente pelo `rapidocr` na primeira execução. Nessa primeira vez, o KDE também pode pedir para confirmar os atalhos.

**Meta+S no KDE:** por padrão essa tecla é usada por "Parar a atividade atual" (Atividades do Plasma). É preciso liberá-la em *Configurações do Sistema → Teclado → Atalhos → plasmashell* para o Tradutor usar.

## Configuração

O arquivo `~/.config/tradutor/config.toml` é criado na primeira execução:

```toml
[atalhos]          # sugestão enviada ao KDE só na primeira vez
janela = "LOGO+s"
texto = "LOGO+SHIFT+t"

[tradutor]
modelo = "gemma3:1b-it-q8_0"
ollama_url = "http://localhost:11434"

[janela]
largura = 520
tamanho_fonte = 12
mostrar_original = true

[vocabulario]
ativo = true
max_palavras = 40
```

Depois do primeiro registro, os atalhos são trocados em *Configurações do Sistema → Teclado → Atalhos → Tradutor*. O log fica em `~/.local/state/tradutor/tradutor.log`.

## Estrutura

```
src/tradutor/
├── app.py              # app Qt: bandeja, fluxo dos atalhos, linha de comando
├── desktop.py          # D-Bus: atalhos globais (portal), captura de tela e script do KWin
├── selector.py         # tela congelada para arrastar o retângulo
├── popup.py            # janelinha com tradução e tabela de vocabulário
├── ocr.py              # RapidOCR + agrupamento das linhas em parágrafos
├── translate.py        # tradução via Ollama (few-shot, pedaços, streaming, anti-loop)
├── vocab.py            # detecção de inglês e glossário palavra → tradução
├── capture.py          # texto selecionado e clipboard (wl-clipboard / Klipper)
├── config.py           # leitura do config.toml
└── kwin_placement.js   # script do KWin que posiciona a janelinha
bench/
├── corpus.json         # 20 frases de teste em 4 idiomas
├── run.py              # benchmark com o mesmo código do app
└── results.md          # último resultado
```

## Limitações

- Feito para **KDE Plasma 6 no Wayland**: depende do KWin (captura, posicionamento) e do portal de atalhos do KDE.
- O OCR erra com texto vertical em japonês (mangá) e com fontes muito estilizadas. A janelinha mostra o texto lido, para separar erro de leitura de erro de tradução.
- A tabela de vocabulário erra cerca de 1 a cada 10 palavras, principalmente em verbos de duas partes ("sign in" virou "sign = signar, in = novamente").
- Um monitor por vez: a seleção usa a tela onde está o mouse.
