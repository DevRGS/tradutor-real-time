"""Seleção de área: tela congelada e escurecida; o usuário arrasta um retângulo e, ao soltar, traduz.

Esc ou botão direito cancelam. Sem barra de ferramentas e sem confirmar com Enter.
"""

import numpy as np
from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QKeyEvent, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

TITLE = "Tradutor — seleção"  # o script do KWin usa o título para tratar esta janela à parte
MIN_SIZE = 8  # arrastos menores que isso são ignorados (clique acidental)


class RegionSelector(QWidget):
    finished = Signal(object)  # recorte em BGR (np.ndarray) ou None se cancelou

    def __init__(self, image_bgr: np.ndarray):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setWindowTitle(TITLE)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setCursor(Qt.CrossCursor)
        self.setMouseTracking(True)
        self._img = image_bgr
        h, w = image_bgr.shape[:2]
        qimg = QImage(image_bgr.data, w, h, image_bgr.strides[0], QImage.Format_BGR888)
        self._pix = QPixmap.fromImage(qimg.copy())  # copy(): o QImage não pode depender do array
        self._start: QPoint | None = None
        self._end: QPoint | None = None
        self._done = False
        self._accent = self.palette().color(self.palette().ColorRole.Highlight)
        screen = QGuiApplication.primaryScreen()
        self.setGeometry(screen.geometry())

    def start(self) -> None:
        self.showFullScreen()
        self.activateWindow()
        self.raise_()

    # ---------- seleção ----------
    def _rect(self) -> QRect:
        if self._start is None or self._end is None:
            return QRect()
        return QRect(self._start, self._end).normalized()

    def _finish(self, crop: np.ndarray | None) -> None:
        if self._done:
            return
        self._done = True
        self.hide()
        self.finished.emit(crop)
        self.close()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.RightButton:
            self._finish(None)
            return
        if e.button() == Qt.LeftButton:
            self._start = self._end = e.position().toPoint()
            self.update()

    def mouseMoveEvent(self, e) -> None:
        if self._start is not None:
            self._end = e.position().toPoint()
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        if e.button() != Qt.LeftButton or self._start is None:
            return
        self._end = e.position().toPoint()
        r = self._rect()
        if r.width() < MIN_SIZE or r.height() < MIN_SIZE:
            self._start = self._end = None  # clique sem arrastar: continua selecionando
            self.update()
            return
        # widget (pixels lógicos) -> imagem (pixels nativos)
        sx = self._img.shape[1] / self.width()
        sy = self._img.shape[0] / self.height()
        x0, y0 = int(r.left() * sx), int(r.top() * sy)
        x1, y1 = int((r.right() + 1) * sx), int((r.bottom() + 1) * sy)
        self._finish(np.ascontiguousarray(self._img[y0:y1, x0:x1]))

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() == Qt.Key_Escape:
            self._finish(None)

    def closeEvent(self, e) -> None:
        self._finish(None)  # fechada por fora (ex.: KWin): conta como cancelamento
        super().closeEvent(e)

    # ---------- desenho ----------
    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.drawPixmap(self.rect(), self._pix)
        r = self._rect()
        dim = QPainterPath()
        dim.addRect(QRectF(self.rect()))
        if not r.isEmpty():
            hole = QPainterPath()
            hole.addRect(QRectF(r))
            dim = dim.subtracted(hole)
        p.fillPath(dim, QColor(0, 0, 0, 120))

        if not r.isEmpty():
            p.setPen(QPen(self._accent, 2))
            p.drawRect(r.adjusted(-1, -1, 0, 0))
            label = f"{r.width()} × {r.height()}"
            f = QFont(self.font())
            f.setPointSize(9)
            p.setFont(f)
            fm = p.fontMetrics()
            lw, lh = fm.horizontalAdvance(label) + 12, fm.height() + 6
            ly = r.top() - lh - 4 if r.top() - lh - 4 > 0 else r.bottom() + 4
            box = QRect(r.left(), ly, lw, lh)
            p.fillRect(box, QColor(0, 0, 0, 170))
            p.setPen(Qt.white)
            p.drawText(box, Qt.AlignCenter, label)
        else:
            hint = "Arraste para selecionar o texto  ·  Esc cancela"
            f = QFont(self.font())
            f.setPointSize(12)
            p.setFont(f)
            fm = p.fontMetrics()
            w, h = fm.horizontalAdvance(hint) + 32, fm.height() + 16
            box = QRect((self.width() - w) // 2, 40, w, h)
            path = QPainterPath()
            path.addRoundedRect(QRectF(box), 8, 8)
            p.setRenderHint(QPainter.Antialiasing)
            p.fillPath(path, QColor(0, 0, 0, 180))
            p.setPen(Qt.white)
            p.drawText(box, Qt.AlignCenter, hint)
