# ===----------------------------------------------------------------------=== #
#
# This source file is part of the S.O.K open source project
#
# Copyright (c) 2026 Opale
# Licensed under the MIT License
#
# See LICENSE for license information
#
# ===----------------------------------------------------------------------=== #
"""
The scene: the selected item shown large, lit by its own color.

The signature of the Opale art direction. The poster, cover or book stands
on a dark stage, with a glow of its dominant color, a shadow on the floor and
the same color as a faint ambient light from the top. Below it: the title, a
muted line, a sheet of details joined by dotted leaders, the final path
("Will be stored here") and the actions, as small keys.
"""

import html
from dataclasses import dataclass, field
from enum import Enum

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
    QTextOption,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from sok.ui.components.base import KeyButton, parse_color
from sok.ui.components.media_visual import (
    dominant_color,
    rounded,
    standin_colors,
    standin_pixmap,
)
from sok.ui.motion import RISE, RISE_PX, STAGGER, animate, cascade, rise
from sok.ui.theme import Theme, ui_font
from sok.ui.tokens import RADIUS


class Shape(Enum):
    """How the item stands on the scene."""

    POSTER = "poster"  # 2:3, movies and TV shows
    COVER = "cover"  # square, music
    BOOK = "book"  # 2:3 with a spine


SIZES = {
    Shape.POSTER: QSize(228, 342),
    Shape.COVER: QSize(280, 280),
    Shape.BOOK: QSize(220, 330),
}

# Opacities from the art direction: glow 0.3, ambient light 0.16.
GLOW_ALPHA = 0.30
AMBIENT_ALPHA = 0.16


@dataclass
class SceneItem:
    """What the scene shows.

    Attributes:
        title: Title under the object.
        subtitle: Muted line ("2024 · Denis Villeneuve").
        image: Poster or cover; None draws the stand-in.
        year: Year written on the stand-in.
        shape: Poster, cover or book.
        fields: (label, value) rows of the dotted sheet.
        destination: Final path, under "Will be stored here" ("" hides it).
        warning: Sentence in the caution color when S.O.K does not know.
        note: Muted sentence under the sheet; a part in <b></b> is in the
            ink color. Plain text otherwise: no other markup.
        behind: The next volumes of a series, drawn behind the object and
            to its right (3 at most): (cover or None, title for the
            stand-in).
    """

    title: str
    subtitle: str = ""
    image: QPixmap | None = None
    year: str = ""
    shape: Shape = Shape.POSTER
    fields: list[tuple[str, str]] = field(default_factory=list)
    destination: str = ""
    warning: str = ""
    note: str = ""
    behind: list[tuple[QPixmap | None, str]] = field(default_factory=list)


SHADOW_BLUR = 80
_shadows: dict[tuple[int, int, int, int], QImage] = {}


def _soft_shadow(size: QSize, radius: float, color: QColor) -> QImage:
    """Return the blurred shadow of a rounded rectangle, with SHADOW_BLUR of margin.

    The shape is drawn, shrunk twenty times and enlarged back with smooth
    scaling: a soft blur without a blur effect. Results are kept by size and
    color.
    """
    key = (size.width(), size.height(), int(radius), color.rgba())
    if key not in _shadows:
        pad = SHADOW_BLUR
        image = QImage(
            size.width() + 2 * pad,
            size.height() + 2 * pad,
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(Qt.GlobalColor.transparent)
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(pad, pad, size.width(), size.height()), radius, radius)
        p.end()
        smooth = Qt.TransformationMode.SmoothTransformation
        small = image.scaled(
            image.width() // 20,
            image.height() // 20,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            smooth,
        )
        middle = small.scaled(
            image.width() // 2,
            image.height() // 2,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            smooth,
        )
        _shadows[key] = middle.scaled(
            image.size(), Qt.AspectRatioMode.IgnoreAspectRatio, smooth
        )
    return _shadows[key]


def _palette(widget: QWidget) -> dict[str, str]:
    return getattr(widget.window(), "c", None) or Theme.DARK


def _with_alpha(color: QColor, alpha: float) -> QColor:
    out = QColor(color)
    out.setAlphaF(alpha)
    return out


def paint_light(
    p: QPainter,
    rect: QRectF,
    color: QColor,
    obj: QRectF,
    area: QRectF | None = None,
) -> None:
    """The light of a scene: ambient light of the object's color from the
    top, and its glow around the object.

    Args:
        p: Painter of the scene.
        rect: Rectangle of the scene, which places the light.
        color: Dominant color of the object.
        obj: Rectangle of the object, in the same coordinates.
        area: Where to paint it (rect by default): the page paints the part
            that spills out of the scene with the same light.
    """
    fill = area if area is not None else rect
    # Ambient light (CSS: radial gradient at 50% 22%, fading out at 72%).
    center = QPointF(rect.x() + rect.width() / 2, rect.y() + rect.height() * 0.22)
    light = QRadialGradient(center, max(rect.width(), 420) * 0.72)
    light.setColorAt(0, _with_alpha(color, AMBIENT_ALPHA))
    light.setColorAt(1, _with_alpha(color, 0))
    p.fillRect(fill, light)
    # Glow around the object, 50px lower (CSS: 0 50px 110px, opacity 0.3).
    glow = QRadialGradient(obj.center() + QPointF(0, 50), obj.height() * 0.62)
    glow.setColorAt(0, _with_alpha(color, GLOW_ALPHA))
    glow.setColorAt(1, _with_alpha(color, 0))
    p.fillRect(fill, glow)


def paint_drop_shadow(p: QPainter, obj: QRectF, shape: Shape, color: QColor) -> None:
    """The soft shadow under an object (CSS: 0 20px 40px), blurred once."""
    size = QSize(round(obj.width()), round(obj.height()))
    radius = 6 if shape == Shape.BOOK else RADIUS["poster"]
    p.drawImage(
        obj.topLeft() + QPointF(-SHADOW_BLUR, 20 - SHADOW_BLUR),
        _soft_shadow(size, radius, color),
    )


class _Stage(QWidget):
    """The object on the floor: glow, shadows, the visual and its edges."""

    FLOOR_GAP = 18
    # A volume behind the one in front: this far to the right, this far
    # down, this much shorter, and darker (see paintEvent).
    STACK_STEP, STACK_DROP, STACK_SHORTER = 26, 6, 12
    STACK_MAX = 3

    def __init__(self, parent=None):
        super().__init__(parent)
        self._item: SceneItem | None = None
        self._visual: QPixmap | None = None
        self._behind: list[QPixmap] = []
        self._color = QColor(128, 128, 128)
        # Below 1, the object is drawn smaller (a low window).
        self._scale = 1.0
        # True while a picture of the object travels to it (motion.fly).
        self.object_hidden = False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def _size(self) -> QSize:
        assert self._item is not None
        full = SIZES[self._item.shape]
        return QSize(
            round(full.width() * self._scale), round(full.height() * self._scale)
        )

    def set_scale(self, scale: float) -> None:
        """Draw the object at this share of its full size."""
        if abs(scale - self._scale) < 0.01:
            return
        self._scale = scale
        self._visual = None
        self._behind = []
        self._fit()
        self.update()

    def _fit(self) -> None:
        height = self._size().height() if self._item else 0
        self.setFixedHeight(height + self.FLOOR_GAP + 18 if self._item else 0)

    def set_item(self, item: SceneItem | None, color: QColor) -> None:
        self._item = item
        self._color = color
        self._visual = None
        self._behind = []
        self._fit()
        self.update()

    def _stack_count(self) -> int:
        return min(len(self._item.behind), self.STACK_MAX) if self._item else 0

    def object_rect(self) -> QRectF:
        """Rectangle of the poster, cover or book in this widget (the one in
        front of a stack: the stack is centered as a whole)."""
        if not self._item:
            return QRectF()
        size = self._size()
        extra = self._stack_count() * self.STACK_STEP * self._scale
        left = (self.width() - size.width() - extra) / 2
        return QRectF(left, 0, size.width(), size.height())

    def _behind_pixmaps(self) -> list[QPixmap]:
        """The volumes behind, rounded, each a little shorter."""
        assert self._item is not None
        if not self._behind and self._stack_count():
            size = self._size()
            ratio = self.devicePixelRatioF()
            radius = 6 if self._item.shape == Shape.BOOK else RADIUS["poster"]
            for i, (image, title) in enumerate(self._item.behind[: self.STACK_MAX]):
                width = size.width()
                height = round(
                    size.height() - (i + 1) * self.STACK_SHORTER * self._scale
                )
                source = image or standin_pixmap(title, "", width, height, ratio)
                self._behind.append(rounded(source, width, height, radius))
        return self._behind

    def object_pixmap(self) -> QPixmap:
        """The poster, cover or book as drawn, rounded."""
        return self._object()

    def _object(self) -> QPixmap:
        assert self._item is not None
        size = self._size()
        if self._visual is None:
            ratio = self.devicePixelRatioF()
            source = self._item.image or standin_pixmap(
                self._item.title, self._item.year, size.width(), size.height(), ratio
            )
            radius = 6 if self._item.shape == Shape.BOOK else RADIUS["poster"]
            self._visual = rounded(source, size.width(), size.height(), radius)
        return self._visual

    def paintEvent(self, e):  # noqa: N802 - Qt API
        if not self._item or self.object_hidden:
            return
        size = self._size()
        rect = self.object_rect()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)

        # The glow of its own color is drawn by the Scene, behind this widget,
        # so that its edges are not cut.

        # Floor shadow: a flat oval under the object.
        extra = self._stack_count() * self.STACK_STEP * self._scale
        floor = QRectF(
            rect.center().x() + extra / 2 - (size.width() + extra - 28) / 2,
            rect.bottom() + self.FLOOR_GAP,
            size.width() + extra - 28,
            18,
        )
        shadow = QRadialGradient(floor.center(), floor.width() / 2)
        shadow.setColorAt(0, QColor(0, 0, 0, 217))
        shadow.setColorAt(1, QColor(0, 0, 0, 0))
        p.save()
        p.translate(floor.center())
        p.scale(1, floor.height() / floor.width())
        p.translate(-floor.center())
        p.setBrush(shadow)
        p.drawEllipse(floor.center(), floor.width() / 2, floor.width() / 2)
        p.restore()

        # The drop shadow is drawn by the Scene, behind this widget, so that
        # its blur is not cut at the bottom of the stage.
        radius = 6 if self._item.shape == Shape.BOOK else RADIUS["poster"]

        # The next volumes of a series, the farthest first, each further
        # right, lower, shorter and darker.
        behind = self._behind_pixmaps()
        for i in reversed(range(len(behind))):
            step = i + 1
            top_left = QPointF(
                rect.left() + step * self.STACK_STEP * self._scale,
                rect.top() + step * self.STACK_DROP * self._scale,
            )
            p.drawPixmap(top_left, behind[i])
            dark = QPainterPath()
            dark.addRoundedRect(
                QRectF(top_left, behind[i].deviceIndependentSize()), radius, radius
            )
            p.fillPath(dark, QColor(0, 0, 0, round(255 * (0.2 + 0.12 * step))))

        p.drawPixmap(rect.topLeft(), self._object())

        path = QPainterPath()
        path.addRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 31), 1))
        p.drawPath(path)
        # Light from above: a 1px line inside the top edge.
        p.setPen(QPen(QColor(255, 255, 255, 64), 1))
        p.drawLine(
            QPointF(rect.left() + radius, rect.top() + 1.5),
            QPointF(rect.right() - radius, rect.top() + 1.5),
        )

        if self._item.shape == Shape.BOOK:
            # The spine: a darker band and a fold line at the left.
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 70))
            spine = QPainterPath()
            spine.addRoundedRect(
                QRectF(rect.left(), rect.top(), 12, rect.height()), radius, radius
            )
            p.drawPath(spine)
            p.setPen(QPen(QColor(255, 255, 255, 40), 1))
            p.drawLine(
                QPointF(rect.left() + 12.5, rect.top() + 1),
                QPointF(rect.left() + 12.5, rect.bottom() - 1),
            )
        p.end()


class _Sheet(QWidget):
    """Details aligned with dotted leaders, like a library card."""

    ROW = 25

    def __init__(self, parent=None):
        super().__init__(parent)
        self._fields: list[tuple[str, str]] = []
        self._tones: dict[str, str] = {}
        self._tips: dict[str, str] = {}
        # While the rows come in one after the other (reveal()): the time
        # since the start, the delay of the first row and the gap between
        # two rows, in ms.
        self._elapsed: float | None = None
        self._first = 0
        self._step = STAGGER
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def reveal(self, delay: int = 0, step: int = STAGGER) -> int:
        """Bring the rows in one after the other, each rising 6px; returns
        the delay after the last one."""
        if not self._fields or self.isHidden():
            return delay
        self._first, self._step = delay, step
        total = delay + step * (len(self._fields) - 1) + RISE
        self._elapsed = 0.0

        def tick(ms: float) -> None:
            self._elapsed = ms
            self.update()

        def done() -> None:
            self._elapsed = None
            self.update()

        animate(self, total, tick, 0, total, done, QEasingCurve.Type.Linear)
        return delay + step * len(self._fields)

    def set_fields(
        self,
        fields: list[tuple[str, str]],
        tones: dict[str, str] | None = None,
        tips: dict[str, str] | None = None,
    ) -> None:
        """Show (label, value) rows; tones gives the palette color of the
        value of some labels (ink by default), tips the text shown under the
        mouse on some rows (a whole path whose value is shortened)."""
        self._fields = fields
        self._tones = tones or {}
        self._tips = tips or {}
        self.setFixedHeight(max(0, len(fields) * self.ROW - 4))
        self.setVisible(bool(fields))
        self.update()

    def tip_at(self, y: float) -> str:
        """The tip of the row at this height, or ""."""
        index = int(y // self.ROW)
        if 0 <= index < len(self._fields):
            return self._tips.get(self._fields[index][0], "")
        return ""

    def event(self, e):  # noqa: N802 - Qt API
        if e.type() == QEvent.Type.ToolTip:
            tip = self.tip_at(e.pos().y())
            if tip:
                QToolTip.showText(e.globalPos(), tip, self)
            else:
                QToolTip.hideText()
                e.ignore()
            return True
        return super().event(e)

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        label_font, value_font = ui_font(14), ui_font(13, 400, mono=True)
        p = QPainter(self)
        ease = QEasingCurve(QEasingCurve.Type.OutCubic)
        for i, (label, value) in enumerate(self._fields):
            baseline = i * self.ROW + 15
            if self._elapsed is not None:
                t = (self._elapsed - self._first - i * self._step) / RISE
                t = min(1.0, max(0.0, t))
                p.setOpacity(t)
                baseline += round(RISE_PX * (1 - ease.valueForProgress(t)))
            p.setFont(label_font)
            p.setPen(parse_color(c["ink-muted"]))
            p.drawText(0, baseline, label)
            label_w = QFontMetrics(label_font).horizontalAdvance(label)
            # A value too long for the line is shortened in the middle.
            value = QFontMetrics(value_font).elidedText(
                value, Qt.TextElideMode.ElideMiddle, max(0, self.width() - label_w - 24)
            )
            value_w = QFontMetrics(value_font).horizontalAdvance(value)
            p.setFont(value_font)
            p.setPen(parse_color(c[self._tones.get(label, "ink")]))
            p.drawText(self.width() - value_w, baseline, value)
            # Dotted leader between them, 4px above the baseline.
            pen = QPen(parse_color(c["line-strong"]), 1, Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([1, 2])
            p.setPen(pen)
            y = baseline - 4 + 0.5
            start, end = label_w + 8, self.width() - value_w - 8
            if end > start:
                p.drawLine(QPointF(start, y), QPointF(end, y))
        p.end()


class _Path(QWidget):
    """A path in Geist Mono, wrapped at spaces, or anywhere if a part is too
    long."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = ""
        self._font = ui_font(13, 400, mono=True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt API
        self._text = text
        self.updateGeometry()
        self.update()

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt API
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt API
        fm = QFontMetrics(self._font)
        rect = fm.boundingRect(
            0, 0, max(1, width), 10_000, int(Qt.TextFlag.TextWordWrap), self._text
        )
        return max(19, rect.height())

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(200, self.heightForWidth(self.width() or 360))

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        p.setFont(self._font)
        p.setPen(parse_color(c["ink"]))
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        p.drawText(QRectF(self.rect()), self._text, option)
        p.end()


class Scene(QWidget):
    """The right column of a media screen, showing the selected item.

    Add the actions of the item with add_action(); they are small keys,
    centered under the details.
    """

    # The light or the object moved: the page repaints what spills out.
    light_changed = Signal()

    def __init__(self, destination_label: str = "Will be stored here", parent=None):
        """Build an empty scene.

        Args:
            destination_label: Translated text above the final path.
            parent: Parent widget.
        """
        super().__init__(parent)
        self.setObjectName("Scene")
        self.setMinimumWidth(360)
        self._item: SceneItem | None = None
        self._color = QColor(128, 128, 128)
        # Height of the column the scene was last fitted to (0: none).
        self._fit_to = 0
        # True while the window paints the light (the scene beside the
        # list); False when the scene is drawn over the list, alone.
        self.inline_light = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(44, 72, 44, 36)
        layout.setSpacing(36)

        self._stage = _Stage()
        layout.addWidget(self._stage)

        details = QVBoxLayout()
        details.setSpacing(22)
        layout.addLayout(details)

        heading = QVBoxLayout()
        heading.setSpacing(6)
        # Small capitals above the title, such as "In progress".
        self._label = QLabel()
        label_font = ui_font(11, 600)
        label_font.setLetterSpacing(label_font.SpacingType.AbsoluteSpacing, 0.88)
        label_font.setCapitalization(label_font.Capitalization.AllUppercase)
        self._label.setFont(label_font)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setVisible(False)
        self._label_tone = "ink-faint"
        heading.addWidget(self._label)
        self._title = QLabel()
        title_font = ui_font(30, 650)
        title_font.setLetterSpacing(title_font.SpacingType.AbsoluteSpacing, -1.05)
        self._title.setFont(title_font)
        self._subtitle = QLabel()
        self._subtitle.setFont(ui_font(16))
        for label in (self._title, self._subtitle):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
            heading.addWidget(label)
        details.addLayout(heading)

        self._warning = QLabel()
        self._warning.setFont(ui_font(15, 500))
        self._warning.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._warning.setWordWrap(True)
        details.addWidget(self._warning)

        # A widget of the page, such as the episodes of a series.
        self._extra_slot = QVBoxLayout()
        self._extra_slot.setContentsMargins(0, 0, 0, 0)
        details.addLayout(self._extra_slot)
        self._extra: QWidget | None = None

        self._sheet = _Sheet()
        details.addWidget(self._sheet)

        self._note = QLabel()
        self._note.setFont(ui_font(13))
        self._note.setWordWrap(True)
        self._note.setTextFormat(Qt.TextFormat.RichText)
        self._note.setContentsMargins(0, 12, 0, 0)
        details.addWidget(self._note)

        self._destination = QWidget()
        dest_layout = QVBoxLayout(self._destination)
        dest_layout.setContentsMargins(0, 18, 0, 0)
        dest_layout.setSpacing(6)
        self._destination_label = QLabel(destination_label)
        self._destination_label.setFont(ui_font(13))
        self._path = _Path()
        dest_layout.addWidget(self._destination_label)
        dest_layout.addWidget(self._path)
        details.addWidget(self._destination)

        self._actions = QHBoxLayout()
        self._actions.setSpacing(10)
        self._actions.addStretch()
        self._actions.addStretch()
        # A second row, for the keys of a question of the page (a PDF:
        # comic or book?), under the keys every item has.
        self._more_actions = QHBoxLayout()
        self._more_actions.setSpacing(10)
        self._more_actions.addStretch()
        self._more_actions.addStretch()
        # (key, wraps_first) of the first row, in order; keys of the second.
        self._first_keys: list[tuple[KeyButton, bool]] = []
        self._second_keys: list[KeyButton] = []
        # The keys, in a widget of their own: in a column too low for the
        # whole scene, the page pins them under it (SceneScroll).
        self._details = details
        self._keys = QWidget()
        keys = QVBoxLayout(self._keys)
        keys.setContentsMargins(0, 0, 0, 0)
        keys.setSpacing(10)
        keys.addLayout(self._actions)
        keys.addLayout(self._more_actions)
        details.addWidget(self._keys)
        self._keys_pinned = False
        layout.addStretch()

        self.set_item(None)

    @property
    def color(self) -> QColor:
        """Dominant color of the item, used for its light."""
        return self._color

    def set_extra(self, widget: QWidget | None) -> None:
        """Show a widget of the page between the title and the details."""
        if self._extra is not None:
            self._extra_slot.removeWidget(self._extra)
            self._extra.hide()
            self._extra.deleteLater()
        self._extra = widget
        if widget is not None:
            self._extra_slot.addWidget(widget)
        if self._fit_to:
            self.fit_height(self._fit_to)

    def fit_height(self, height: int) -> None:
        """Make the object smaller when the column is low, so the title, the
        details and the keys stay in view (down to 45% of its size)."""
        self._fit_to = height
        if self._item is None:
            return
        full = SIZES[self._item.shape].height()
        layout = self.layout()
        rest = (layout.sizeHint().height() if layout else 0) - self._stage.height()
        room = height - rest - self._stage.FLOOR_GAP - 18
        self._stage.set_scale(max(0.45, min(1.0, room / full)))
        self.light_changed.emit()

    def content_height(self) -> int:
        """Height the whole scene needs at its width, keys included even
        while they are pinned under it."""
        layout = self.layout()
        if layout is None:
            return 0
        width = self.width()
        if layout.hasHeightForWidth():
            height = layout.heightForWidth(width)
        else:
            height = layout.sizeHint().height()
        if self._keys_pinned:
            height += self._keys.sizeHint().height() + self._details.spacing()
        return height

    def take_keys(self) -> QWidget:
        """The keys, out of the scene, for the page to pin under it."""
        if not self._keys_pinned:
            self._details.removeWidget(self._keys)
            self._keys_pinned = True
        return self._keys

    def keep_keys(self) -> None:
        """The keys back under the details."""
        if self._keys_pinned:
            self._keys_pinned = False
            self._details.addWidget(self._keys)
            self._keys.show()

    def set_label(self, text: str, tone: str = "ink-faint") -> None:
        """Small capitals above the title ("" hides them)."""
        self._label.setText(text)
        self._label.setVisible(bool(text))
        self._label_tone = tone
        self._restyle()

    def set_actions_visible(self, visible: bool) -> None:
        """Show or hide the keys under the details (hidden while renaming)."""
        for widget in self._action_keys():
            widget.setVisible(visible and self._item is not None)

    def _action_keys(self) -> list[QWidget]:
        return [
            widget
            for row in (self._actions, self._more_actions)
            for i in range(row.count())
            if (widget := row.itemAt(i).widget()) is not None
        ]

    def set_destination_label(self, text: str) -> None:
        self._destination_label.setText(text)

    def add_action(
        self, text: str = "", second_row: bool = False, wraps_first: bool = False
    ) -> KeyButton:
        """Add a small key under the details and return it; with
        second_row, on the row under the first one. A key of the first row
        goes to the row under when the row is too wide (fit_keys); with
        wraps_first, before the others."""
        button = KeyButton(text, small=True)
        if second_row:
            self._second_keys.append(button)
        else:
            self._first_keys.append((button, wraps_first))
        row = self._more_actions if second_row else self._actions
        row.insertWidget(row.count() - 1, button)
        return button

    def fit_keys(self, width: int) -> None:
        """Lay the keys of the first row out for a scene this wide: on one
        row while they fit, else the keys marked wraps_first, then the last
        ones, go to the row under."""
        layout = self.layout()
        if layout is not None:
            margins = layout.contentsMargins()
            width -= margins.left() + margins.right()
        room = width
        spacing = self._actions.spacing()
        shown = [(k, w) for k, w in self._first_keys if not k.isHidden()]

        def wide(keys) -> int:
            if not keys:
                return 0
            return sum(k.sizeHint().width() for k in keys) + spacing * (len(keys) - 1)

        first = [k for k, _ in shown]
        below: list[KeyButton] = []
        if wide(first) > room:
            below = [k for k, w in shown if w]
            first = [k for k in first if k not in below]
            while len(first) > 1 and wide(first) > room:
                below.insert(0, first.pop())
        moved = [k for k, _ in self._first_keys if k in below]
        hidden = [k for k, _ in self._first_keys if k.isHidden()]
        for row, keys in (
            (self._actions, [k for k in first] + hidden),
            (self._more_actions, moved + self._second_keys),
        ):
            for key in keys:
                row.removeWidget(key)
                row.insertWidget(row.count() - 1, key)

    def set_item(self, item: SceneItem | None) -> None:
        """Show an item, or nothing."""
        self._item = item
        if item is None:
            self._color = QColor(128, 128, 128)
        elif item.image is not None:
            self._color = dominant_color(item.image)
        else:
            self._color = standin_colors(item.title)[0]
        self._stage.set_item(item, self._color)
        self._title.setText(item.title if item else "")
        self._subtitle.setText(item.subtitle if item else "")
        self._subtitle.setVisible(bool(item and item.subtitle))
        self._warning.setText(item.warning if item else "")
        self._warning.setVisible(bool(item and item.warning))
        self._sheet.set_fields(item.fields if item else [])
        self._set_note(item.note if item else "")
        self._path.setText(item.destination if item else "")
        self._destination.setVisible(bool(item and item.destination))
        for widget in self._action_keys():
            widget.setVisible(item is not None)
        self._restyle()
        self.update()
        self.light_changed.emit()

    def _set_note(self, note: str) -> None:
        """The note, escaped, its <b></b> part in the ink color."""
        ink = _palette(self)["ink"]
        text = html.escape(note).replace(
            "&lt;b&gt;", f'<span style="color: {ink}; font-weight: 500;">'
        )
        self._note.setText(text.replace("&lt;/b&gt;", "</span>"))
        self._note.setVisible(bool(note))

    def poster(self) -> tuple[QPixmap, QRectF] | None:
        """The object as drawn and its rectangle in this widget (None
        without an item)."""
        if self._item is None:
            return None
        rect = self._stage.object_rect().translated(QPointF(self._stage.pos()))
        return self._stage.object_pixmap(), rect

    def hide_poster(self, hidden: bool) -> None:
        """Leave the place of the object empty while its picture travels."""
        self._stage.object_hidden = hidden
        self._stage.update()
        self.update()

    def arrive(self, delay: int = 0, with_object: bool = False) -> None:
        """Bring the texts, the details and the keys in, one after the
        other; the object too with with_object (else it comes by itself,
        see motion.fly)."""
        delay = cascade(
            [
                self._stage if with_object else None,
                self._label,
                self._title,
                self._subtitle,
                self._warning,
                self._extra,
            ],
            delay,
        )
        delay = self._sheet.reveal(delay)
        delay = cascade([self._note, self._destination], delay)
        for i in range(self._actions.count()):
            widget = self._actions.itemAt(i).widget()
            if widget is not None:
                rise(widget, delay)

    def light(self) -> tuple[QColor, QRectF] | None:
        """Color of the light and rectangle of the object, in this widget
        (None without an item)."""
        if self._item is None:
            return None
        return self._color, self._stage.object_rect().translated(
            QPointF(self._stage.pos())
        )

    def resizeEvent(self, e):  # noqa: N802 - Qt API
        super().resizeEvent(e)
        self.light_changed.emit()

    def paint_light_into(self, p: QPainter, offset: QPointF, area: QRectF) -> None:
        """Paint this light in another widget, this one at offset there."""
        light = self.light()
        if light is None:
            return
        color, obj = light
        rect = QRectF(offset, QRectF(self.rect()).size())
        paint_light(p, rect, color, obj.translated(offset), area)

    def _restyle(self) -> None:
        c = _palette(self)
        # Transparent, so that the light of the scene shows behind the texts.
        for label, role in (
            (self._label, self._label_tone),
            (self._title, "ink"),
            (self._subtitle, "ink-muted"),
            (self._warning, "caution"),
            (self._destination_label, "ink-muted"),
            (self._note, "ink-muted"),
        ):
            label.setStyleSheet(f"color: {c[role]}; background: transparent;")
        if self._item is not None:
            self._set_note(self._item.note)
        self._destination.setStyleSheet("background: transparent;")

    def changeEvent(self, e):  # noqa: N802 - Qt API
        super().changeEvent(e)
        if e.type() in (e.Type.StyleChange, e.Type.PaletteChange):
            self._restyle()

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        if not self.inline_light:
            p.fillRect(rect, parse_color(c["bg"]))
        if self._item:
            obj = self._stage.object_rect().translated(QPointF(self._stage.pos()))
            if not self.inline_light:
                paint_light(p, rect, self._color, obj)
        if self._item and not self._stage.object_hidden:
            paint_drop_shadow(
                p, obj, self._item.shape, parse_color(c["shadow-poster-drop"])
            )
        # A hairline separates the scene from the list.
        p.setPen(QPen(parse_color(c["line"]), 1))
        p.drawLine(QPointF(0.5, 0), QPointF(0.5, rect.height()))
        p.end()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(460, 900)


class SceneScroll(QScrollArea):
    """The scroll area of a scene: when the column is too low for the whole
    scene, its keys stay pinned at the bottom, out of the scroll, so they are
    always in view."""

    def __init__(self, scene: Scene, parent=None):
        super().__init__(parent)
        self._scene = scene
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(scene)
        self._bar = QWidget(self)
        self._bar_layout = QVBoxLayout(self._bar)
        # Same sides as the scene; room above and under the keys.
        self._bar_layout.setContentsMargins(44, 14, 44, 20)
        self._bar.hide()

    @property
    def pinned(self) -> bool:
        """True while the keys are pinned under the scene."""
        return not self._bar.isHidden()

    def fit(self) -> None:
        """Fit the object of the scene to the column, and pin the keys when
        the scene is still too high for it."""
        height = self.height()
        self._scene.fit_keys(self.width())
        if self.pinned:
            self._scene.keep_keys()
            self._bar.hide()
            self.setViewportMargins(0, 0, 0, 0)
        self._scene.fit_height(height)
        if self._scene.content_height() <= height:
            return
        keys = self._scene.take_keys()
        self._bar_layout.addWidget(keys)
        keys.show()
        self._bar.show()
        bar = self._bar.sizeHint().height()
        self.setViewportMargins(0, 0, 0, bar)
        self._place_bar()
        self._scene.fit_height(height - bar)

    def _place_bar(self) -> None:
        bar = self._bar.sizeHint().height()
        self._bar.setGeometry(0, self.height() - bar, self.width(), bar)

    def resizeEvent(self, e):  # noqa: N802 - Qt API
        super().resizeEvent(e)
        if self.pinned:
            self._place_bar()
