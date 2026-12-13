// Script do KWin carregado pelo Tradutor enquanto ele está aberto (descarregado ao sair).
// No Wayland um app não sabe onde está o cursor nem pode posicionar a própria janela;
// o KWin pode: coloca a janelinha perto do cursor, dentro da tela, e dá foco a ela.
const APP_ID = "tradutor";
const SELECTOR_TITLE = "Tradutor — seleção";
const OFFSET = 18;
const areas = {};

function areaAt(pos) {
    let output = workspace.activeScreen;
    try {
        if (workspace.screenAt) output = workspace.screenAt(pos) || output;
    } catch (e) {}
    return workspace.clientArea(KWin.PlacementArea, output, workspace.currentDesktop);
}

function keepInside(w) {
    const a = areas[w.internalId];
    if (!a) return;
    const g = w.frameGeometry;
    const bottom = a.y + a.height;
    if (g.y + g.height > bottom) {
        const y = Math.max(a.y, bottom - g.height);
        if (y !== g.y) w.frameGeometry = {x: g.x, y: y, width: g.width, height: g.height};
    }
}

function place(w) {
    if (w.resourceClass !== APP_ID || !w.normalWindow) return;
    if (w.caption === SELECTOR_TITLE) {  // tela de seleção (tela cheia): só foco e por cima
        w.keepAbove = true;
        w.skipTaskbar = true;
        w.skipSwitcher = true;
        workspace.activeWindow = w;
        return;
    }
    const c = workspace.cursorPos;
    const a = areaAt(c);
    areas[w.internalId] = a;
    const g = w.frameGeometry;
    let x = c.x + OFFSET;
    let y = c.y + OFFSET;
    if (x + g.width > a.x + a.width) x = Math.max(a.x, c.x - OFFSET - g.width);
    if (y + g.height > a.y + a.height) y = Math.max(a.y, a.y + a.height - g.height);
    w.frameGeometry = {x: x, y: y, width: g.width, height: g.height};
    w.keepAbove = true;
    w.skipTaskbar = true;
    w.skipPager = true;
    w.skipSwitcher = true;
    workspace.activeWindow = w;
    // A janela cresce enquanto a tradução chega: se passar do fim da tela, sobe.
    w.frameGeometryChanged.connect(() => keepInside(w));
    w.closed.connect(() => { delete areas[w.internalId]; });
}

workspace.windowAdded.connect(place);
