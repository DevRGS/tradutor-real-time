# Tradutor

Traduz para **português do Brasil** uma área da tela ou o texto selecionado, com modelos locais pequenos (tradutor ≤1B).

| Atalho | O que faz |
|---|---|
| **Meta+S** | A tela congela e escurece: arraste um retângulo sobre o texto. Ao soltar, vêm o OCR e a tradução (Esc ou botão direito cancelam) |
| **Meta+Shift+T** | Traduz o texto selecionado (ou o do Ctrl+C, se não houver seleção) |

Os atalhos só funcionam com o app aberto (ícone na bandeja). A tradução aparece numa janelinha perto do cursor e vai para o clipboard. Esc, clicar fora ou ✕ fecham a janela.

Quando o texto está em **inglês**, aparece abaixo da tradução uma tabela **Vocabulário** com cada palavra e o significado dela naquele contexto, para estudo. Pode ser desligada em `[vocabulario]` no config.

## Rodar

```bash
uv run tradutor            # abre o app (bandeja)
uv run tradutor --sair     # fecha
uv run tradutor --traduzir "Hello there"   # teste rápido
```

Também aparece no menu do KDE como **Tradutor** (o `.desktop` é criado na primeira execução).

Requisitos: KDE Plasma 6 no Wayland, Ollama com `gemma3:1b-it-q8_0` (`ollama pull gemma3:1b-it-q8_0`). Recomendado: `wl-clipboard` (`sudo apt install wl-clipboard`). Sem ele o atalho de texto só lê o Ctrl+C.

## Como funciona

- **Atalhos:** portal XDG GlobalShortcuts, registrados ao abrir e liberados ao fechar. Para trocar a tecla, use *Configurações do Sistema → Teclado → Atalhos → Tradutor*.
- **Seleção de área:** captura a tela com `CaptureActiveScreen` do KWin (org.kde.KWin.ScreenShot2), mostra a imagem congelada em tela cheia (`selector.py`) e recorta o retângulo arrastado. Essa interface é restrita: o KWin só atende o executável declarado num `.desktop` com `X-KDE-DBUS-Restricted-Interfaces`. Por isso o app se reexecuta com uma cópia própria do Python (`.venv/bin/tradutor-python`), e o `~/.local/share/applications/tradutor.desktop` autoriza só esse executável.
- **Texto selecionado:** `wl-paste --primary`.
- **OCR:** RapidOCR. Usa o PP-OCRv6 multilíngue (inglês, alemão, japonês…) e, quando a confiança fica baixa, o PP-OCRv5 coreano.
- **Tradução:** Ollama + `gemma3:1b-it-q8_0` com prompt few-shot, em pedaços de até cerca de 400 caracteres. Se o modelo entrar em loop repetindo uma frase (acontece com OCR ruim), o pedaço é cortado com "[…]".
- **Vocabulário:** o mesmo modelo, com saída em JSON garantida por schema (uma chave por palavra, nenhuma fica de fora). Leva cerca de 1 a 1,5 s depois da tradução. Erra às vezes em verbos de duas partes ("sign in").
- **Posição da janela:** um script do KWin (`src/tradutor/kwin_placement.js`), carregado só enquanto o app roda. No Wayland um app não pode se posicionar sozinho.
- **Config:** `~/.config/tradutor/config.toml`. **Log:** `~/.local/state/tradutor/tradutor.log`.

## Benchmark dos tradutores

`uv run --group bench bench/run.py` compara os candidatos (corpus em `bench/corpus.json`, resultado em `bench/results.md`). Resumo de 2026-12-13: o Gemma 3 1B q8_0 com few-shot venceu. O NLLB-600M escreve em português de Portugal e o qwen3:0.6b produz saída quebrada.
