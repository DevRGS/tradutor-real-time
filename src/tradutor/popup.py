"""Janelinha com a tradução. Fecha com Esc, clicando fora ou no ×."""

from html import escape

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QKeyEvent, QKeySequence, QPainter, QPainterPath, QPalette
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QToolButton, QVBoxLayout, QWidget

MAX_ORIGINAL_CHARS = 280
RADIUS = 10


class Popup(QWidget):
    copy_requested = Signal(str)

    def __init__(self, width: int, font_size: int, show_original: bool):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setWindowTitle("Tradutor")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedWidth(width)
        self._show_original = show_original
        self._was_active = False
        self._translation = ""

        pal = self.palette()
        self._bg = pal.color(QPalette.Window)
        self._border = pal.color(QPalette.Mid)
        muted = pal.color(QPalette.PlaceholderText).name()
        self._row_alt = pal.color(QPalette.AlternateBase).name()
        self._font_size = font_size

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 14)
        root.setSpacing(6)

        header = QHBoxLayout()
        self.status = QLabel()
        self.status.setStyleSheet(f"color: {muted}; font-size: {font_size - 2}pt;")
        header.addWidget(self.status, 1)
        self.copy_btn = QToolButton(text="Copiar", toolTip="Copiar tradução")
        self.copy_btn.setAutoRaise(True)
        self.copy_btn.clicked.connect(lambda: self.copy_requested.emit(self._translation))
        close_btn = QToolButton(text="✕", toolTip="Fechar (Esc)")
        close_btn.setAutoRaise(True)
        close_btn.clicked.connect(self.hide)
        header.addWidget(self.copy_btn)
        header.addWidget(close_btn)
        root.addLayout(header)

        self.original = QLabel(wordWrap=True)
        self.original.setStyleSheet(f"color: {muted}; font-size: {font_size - 2}pt;")
        self.original.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.original)

        line = QFrame(frameShape=QFrame.HLine)
        line.setStyleSheet(f"color: {self._border.name()};")
        self.separator = line
        root.addWidget(line)

        self.text = QLabel(wordWrap=True)
        f = QFont(self.font())
        f.setPointSize(font_size)
        self.text.setFont(f)
        self.text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.text.setAlignment(Qt.AlignTop | Qt.AlignLeft)

        # Vocabulário (só para textos em inglês): palavra → tradução
        self.vocab_title = QLabel("Vocabulário")
        self.vocab_title.setStyleSheet(f"color: {muted}; font-size: {font_size - 2}pt; font-weight: bold;")
        self.vocab = QLabel(wordWrap=True, textFormat=Qt.RichText)
        self.vocab.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.vocab.setAlignment(Qt.AlignTop | Qt.AlignLeft)

        self.body = QWidget()
        body_lay = QVBoxLayout(self.body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(6)
        body_lay.addWidget(self.text)
        body_lay.addSpacing(6)
        body_lay.addWidget(self.vocab_title)
        body_lay.addWidget(self.vocab)
        body_lay.addStretch(1)
        self._set_vocab_visible(False)

        self.scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.body)
        self.scroll.viewport().setAutoFillBackground(False)
        self.body.setAutoFillBackground(False)
        root.addWidget(self.scroll)

    # ---------- conteúdo ----------
    def start(self, status: str, original: str = "") -> None:
        """Abre (ou reabre) a janela para uma nova tradução."""
        self.hide()  # no Wayland, reabrir cria a janela de novo e o KWin a reposiciona no cursor
        self._translation = ""
        self.text.setText("")
        self._set_vocab_visible(False)
        self.copy_btn.setEnabled(False)
        self.set_original(original)
        self.status.setText(status)
        self._fit()
        self.show()

    def set_original(self, original: str) -> None:
        shown = self._show_original and bool(original)
        if shown:
            o = " ".join(original.split())
            self.original.setText(o if len(o) <= MAX_ORIGINAL_CHARS else o[:MAX_ORIGINAL_CHARS] + "…")
        self.original.setVisible(shown)
        self.separator.setVisible(shown)
        self._fit()

    def set_status(self, status: str) -> None:
        self.status.setText(status)

    def append(self, piece: str) -> None:
        self._translation += piece
        self.text.setText(self._translation)
        self._fit()

    def finish(self, status: str) -> None:
        self.status.setText(status)
        self.copy_btn.setEnabled(bool(self._translation.strip()))

    def _set_vocab_visible(self, visible: bool) -> None:
        self.vocab_title.setVisible(visible)
        self.vocab.setVisible(visible)

    def vocab_loading(self) -> None:
        self.vocab_title.setText("Vocabulário")
        self.vocab.setText("<i>buscando o significado das palavras…</i>")
        self._set_vocab_visible(True)
        self._fit()

    def set_vocab(self, pairs: list[tuple[str, str]]) -> None:
        if not pairs:
            self._set_vocab_visible(False)
            self._fit()
            return
        rows = []
        for i, (en, pt) in enumerate(pairs):
            bg = f' bgcolor="{self._row_alt}"' if i % 2 else ""
            rows.append(f"<tr{bg}><td width='40%'><b>{escape(en)}</b></td><td>{escape(pt) or '—'}</td></tr>")
        self.vocab_title.setText(f"Vocabulário ({len(pairs)} palavras)")
        self.vocab.setText(f"<table width='100%' cellspacing='0' cellpadding='3'>{''.join(rows)}</table>")
        self._set_vocab_visible(True)
        self._fit()

    def message(self, status: str, text: str) -> None:
        """Mostra um aviso/erro no lugar da tradução."""
        if not self.isVisible():
            self.start(status)
        self.status.setText(status)
        self.text.setText(text)
        self._fit()

    # ---------- tamanho ----------
    def _fit(self) -> None:
        screen = self.screen() or QGuiApplication.primaryScreen()
        max_text_h = int(screen.availableGeometry().height() * 0.7)
        inner_w = self.width() - 28 - self.scroll.verticalScrollBar().sizeHint().width()
        blay = self.body.layout()
        blay.invalidate()
        blay.activate()
        body_h = blay.heightForWidth(inner_w) if blay.hasHeightForWidth() else blay.sizeHint().height()
        self.scroll.setFixedHeight(min(max(body_h, self.text.fontMetrics().height()) + 4, max_text_h))
        lay = self.layout()
        lay.invalidate()
        lay.activate()
        h = lay.heightForWidth(self.width()) if lay.hasHeightForWidth() else lay.sizeHint().height()
        self.resize(self.width(), h)

    # ---------- comportamento ----------
    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() == Qt.Key_Escape:
            self.hide()
        elif e.matches(QKeySequence.StandardKey.Copy):
            self.copy_requested.emit(self.text.selectedText() or self._translation)
        else:
            super().keyPressEvent(e)

    def changeEvent(self, e: QEvent) -> None:
        if e.type() == QEvent.ActivationChange:
            if self.isActiveWindow():
                self._was_active = True
            elif self._was_active:  # clicou fora
                self._was_active = False
                self.hide()
        super().changeEvent(e)

    def hideEvent(self, e) -> None:
        self._was_active = False
        super().hideEvent(e)

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(self.rect().adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)
        bg = QColor(self._bg)
        bg.setAlpha(245)
        p.fillPath(path, bg)
        p.setPen(self._border)
        p.drawPath(path)
