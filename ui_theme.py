from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPolygon, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLayout, QPushButton

class FlowLayout(QLayout):
    def __init__(self, parent=None, margin=0, spacing=6):
        super().__init__(parent)
        self.setContentsMargins(margin, margin, margin, margin)
        self._spacing = spacing
        self._items = []

    def addItem(self, item): self._items.append(item)
    def count(self): return len(self._items)
    def itemAt(self, index): return self._items[index] if 0 <= index < len(self._items) else None
    def takeAt(self, index): return self._items.pop(index) if 0 <= index < len(self._items) else None
    def expandingDirections(self): return Qt.Orientation(0)
    def hasHeightForWidth(self): return True
    def heightForWidth(self, width): return self._do_layout(QRect(0, 0, width, 0), True)
    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)
    def sizeHint(self): return self.minimumSize()
    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        effective = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_height = effective.x(), effective.y(), 0
        for item in self._items:
            next_x = x + item.sizeHint().width() + self._spacing
            if next_x - self._spacing > effective.right() and line_height > 0:
                x = effective.x()
                y = y + line_height + self._spacing
                next_x = x + item.sizeHint().width() + self._spacing
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), item.sizeHint()))
            x = next_x
            line_height = max(line_height, item.sizeHint().height())
        return y + line_height - rect.y() + m.bottom()


class RichTagChip(QPushButton):
    def __init__(self, word_text: str, count_str: str = "", count_color: str = "", parent=None, hint_str: str = "", hint_color: str = ""):
        super().__init__(parent)
        base_px = max(12, self.fontMetrics().height() - 3)
        pad_x = max(8, int(round(base_px * 0.65)))
        gap = max(3, int(round(base_px * 0.25)))

        lay = QHBoxLayout(self)
        lay.setContentsMargins(pad_x, 0, pad_x, 0)
        lay.setSpacing(gap)
        lay.addStretch()

        self.lbl_word = QLabel(word_text)
        self.lbl_word.setObjectName("ChipWord")
        self.lbl_word.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay.addWidget(self.lbl_word)

        if hint_str:
            self.lbl_hint = QLabel(hint_str)
            self.lbl_hint.setObjectName("ChipHint")
            self.lbl_hint.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.lbl_hint.setStyleSheet(f"color: {hint_color};")
            lay.addWidget(self.lbl_hint)

        if count_str:
            self.lbl_cnt = QLabel(count_str)
            self.lbl_cnt.setObjectName("ChipCount")
            self.lbl_cnt.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.lbl_cnt.setStyleSheet(f"color: {count_color};")
            lay.addWidget(self.lbl_cnt)

        lay.addStretch()

    def sizeHint(self):
        fm = self.fontMetrics()
        base_px = max(12, fm.height() - 3)
        pad_x = max(8, int(round(base_px * 0.65)))
        gap = max(3, int(round(base_px * 0.25)))
        w_w = int(fm.horizontalAdvance(self.lbl_word.text()) * 1.18)
        h_w = (int(fm.horizontalAdvance(self.lbl_hint.text()) * 0.94) + gap) if hasattr(self, "lbl_hint") else 0
        c_w = (fm.horizontalAdvance(self.lbl_cnt.text()) + gap) if hasattr(self, "lbl_cnt") else 0
        return QSize(w_w + h_w + c_w + pad_x * 2 + 4, fm.height() + max(10, int(round(base_px * 0.85))))

def make_vector_icon(kind: str, color_hex: str) -> QIcon:
    pm = QPixmap(16, 16)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(color_hex), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    if kind == "pin":
        p.drawRect(5, 2, 8, 7)
        p.setBrush(QColor(color_hex))
        p.drawRect(2, 6, 8, 7)
    elif kind == "gear":
        p.drawEllipse(5, 5, 6, 6)
        for dx, dy in [(8, 2), (8, 14), (2, 8), (14, 8), (4, 4), (12, 12), (12, 4), (4, 12)]:
            p.drawPoint(dx, dy)
    elif kind == "zoom":
        p.drawEllipse(3, 3, 7, 7)
        p.drawLine(9, 9, 14, 14)
    elif kind == "theme":
        p.drawEllipse(4, 4, 8, 8)
        p.drawLine(8, 1, 8, 2)
        p.drawLine(8, 14, 8, 15)
        p.drawLine(1, 8, 2, 8)
        p.drawLine(14, 8, 15, 8)
    elif kind == "bolt":
        p.setBrush(QColor(color_hex))
        poly = QPolygon([QPoint(9, 1), QPoint(3, 9), QPoint(8, 9), QPoint(7, 15), QPoint(13, 7), QPoint(8, 7)])
        p.drawPolygon(poly)
    elif kind == "slider":
        p.drawLine(2, 5, 14, 5)
        p.drawLine(2, 11, 14, 11)
        p.setBrush(QColor(color_hex))
        p.drawEllipse(9, 3, 4, 4)
        p.drawEllipse(4, 9, 4, 4)
    elif kind == "mic":
        # スタジオコンデンサーマイク風の洗練デザイン（グリルスリット＋U字マウント＋台座）
        p.setPen(QPen(QColor(color_hex), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawRoundedRect(5, 1, 6, 9, 3.0, 3.0)
        p.drawLine(6, 4, 10, 4)
        p.drawLine(6, 6, 10, 6)
        p.drawArc(3, 4, 10, 8, 180 * 16, 180 * 16)
        p.drawLine(8, 12, 8, 15)
        p.drawLine(5, 15, 11, 15)
    p.end()
    return QIcon(pm)

def get_stylesheet(dark: bool, drag_hover: bool = False, zoom_pct: int = 100) -> str:
    s = max(0.75, min(2.00, zoom_pct / 100.0))
    def px(val: float) -> int:
        return max(1, int(round(val * s)))

    if not dark:
        bg, card, btn, btn_hov = "#E8EAEE", "#F4F5F7", "#E2E5EB", "#D0E5FA"
        txt, sub_txt, inp_bg, inp_bd = "#1E2229", "#5C6470", "#FFFFFF", "#C8CDD6"
        prev_bg, prev_bd, prev_txt = "rgba(74, 163, 240, 0.14)", "rgba(74, 163, 240, 0.35)", "#0C4A6E"
        bevel_top, bevel_bot = "#FFFFFF", "#B8BFC9"
    else:
        bg, card, btn, btn_hov = "#2A2E37", "#353A45", "#444A57", "#335887"
        txt, sub_txt, inp_bg, inp_bd = "#F8FAFC", "#E2E8F0", "#22252D", "#525968"
        prev_bg, prev_bd, prev_txt = "rgba(74, 163, 240, 0.20)", "rgba(74, 163, 240, 0.50)", "#E0F2FE"
        bevel_top, bevel_bot = "#5B6273", "#1F2229"

    outer_border = "2px solid #4AA3F0" if drag_hover else "none"

    _zf = (zoom_pct / 100.0) if zoom_pct > 10 else float(zoom_pct)
    _chip_css = f'QLabel#ChipWord {{ font-size: {int(round(14*_zf))}px; font-weight: 600; background: transparent; border: none; }} QLabel#ChipHint {{ font-size: {int(round(11*_zf))}px; background: transparent; border: none; }} QLabel#ChipCount {{ font-size: {int(round(12*_zf))}px; font-weight: bold; background: transparent; border: none; }} QToolTip {{ font-size: {int(round(12 + (_zf - 1.0) * 4))}px; padding: 4px 8px; }}'
    return _chip_css + f"""
        QMainWindow, QWidget#CentralWidget {{
            background-color: {bg}; color: {txt}; border: {outer_border};
            font-family: -apple-system, "Hiragino Sans", "Yu Gothic UI", sans-serif;
        }}
        QWidget#SectionCard {{
            background-color: {card}; border: 1px solid {inp_bd}; border-radius: {px(14)}px;
        }}
        QWidget#PreviewBox {{
            background-color: {prev_bg}; border: 1px solid {prev_bd}; border-radius: {px(10)}px;
        }}
        QCheckBox {{ color: {txt}; font-size: {px(11)}px; spacing: {px(4)}px; }}
        QCheckBox:disabled {{ color: {'#64748B' if dark else '#9CA3AF'}; }}
        QCheckBox::indicator:disabled {{
            border: 1px solid {'#475569' if dark else '#CBD5E1'};
            background-color: {'#32363F' if dark else '#E2E8F0'};
            border-radius: 3px;
        }}
        QCheckBox::indicator:checked:disabled {{
            border: 1px solid {'#475569' if dark else '#CBD5E1'};
            background-color: {'#475569' if dark else '#CBD5E1'};
            border-radius: 3px;
        }}
        QLabel {{ color: {txt}; font-size: {px(11)}px; }}
        QMenu {{
            background-color: {card}; color: {txt}; border: 1px solid {inp_bd};
            border-radius: {px(8)}px; padding: {px(4)}px; font-size: {px(12)}px;
        }}
        QMenu::item {{ padding: {px(5)}px {px(12)}px; border-radius: {px(5)}px; }}
        QMenu::item:selected {{ background-color: #4AA3F0; color: #FFFFFF; }}
        QLineEdit {{
            background-color: {inp_bg}; border: 1px solid {inp_bd}; border-radius: {px(9)}px;
            padding: {px(6)}px {px(10)}px; font-size: {px(14)}px; color: {txt};
        }}
        QLineEdit:focus {{ border: 1.5px solid #4AA3F0; }}
        QScrollArea {{ border: none; background-color: transparent; }}
        QScrollArea > QWidget > QWidget {{ background-color: transparent; }}
        QScrollBar:vertical {{ border: none; background: transparent; width: {px(6)}px; margin: 2px 0; }}
        QScrollBar::handle:vertical {{ background: rgba(203, 213, 225, 0.55); border-radius: 3px; min-height: 16px; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
        QPushButton#TagChip {{
            background-color: {btn};
            border-top: 1px solid {bevel_top}; border-left: 1px solid {bevel_top};
            border-right: 1px solid {bevel_bot}; border-bottom: 1.5px solid {bevel_bot};
            border-radius: {px(9)}px; padding: {px(5)}px {px(10)}px; font-size: {px(12)}px; color: {txt};
        }}
        QPushButton#TagChip:hover {{ background-color: {btn_hov}; }}
        QPushButton#RelChip {{
            background-color: {"#5E4352" if dark else "#FDF2F8"};
            border-top: 1px solid {"#7D5A6E" if dark else "#FFFFFF"};
            border-left: 1px solid {"#7D5A6E" if dark else "#FFFFFF"};
            border-right: 1px solid {"#3B2933" if dark else "#F9D8E6"};
            border-bottom: 1.5px solid {"#3B2933" if dark else "#F9D8E6"};
            border-radius: {px(9)}px; padding: {px(5)}px {px(10)}px; font-size: {px(12)}px;
            color: {"#F8FAFC" if dark else "#1E2229"};
        }}
        QPushButton#RelChip:hover {{ background-color: {"#704F61" if dark else "#FCE7F3"}; }}
        QPushButton#TagChipSelected {{
            background-color: #4AA3F0;
            border-top: 1px solid #8CC8FA; border-bottom: 1.5px solid #1D6FB8;
            border-radius: {px(9)}px; padding: {px(5)}px {px(10)}px; font-size: {px(12)}px; font-weight: bold; color: #FFFFFF;
        }}
        QPushButton#ActiveChip {{
            background-color: #4AA3F0;
            border-top: 1px solid #8CC8FA; border-bottom: 1.5px solid #1D6FB8;
            border-radius: {px(8)}px; padding: {px(4)}px {px(9)}px; font-size: {px(12)}px; font-weight: bold; color: #FFFFFF;
        }}
        QPushButton#ActionBtn {{
            background-color: #2B3440; color: #FFFFFF;
            border-top: 1px solid #4B586B; border-bottom: 1.5px solid #161B22;
            border-radius: {px(9)}px; padding: {px(7)}px {px(12)}px; font-size: {px(12)}px; font-weight: bold;
        }}
        QPushButton#ActionBtn:hover {{ background-color: #3A7BC8; }}
        QPushButton#SubBtn {{
            background-color: {btn}; color: {txt};
            border-top: 1px solid {bevel_top}; border-left: 1px solid {bevel_top};
            border-right: 1px solid {bevel_bot}; border-bottom: 1.5px solid {bevel_bot};
            border-radius: {px(8)}px; padding: {px(6)}px {px(9)}px; font-size: {px(11)}px;
        }}
        QPushButton#SubBtn:hover {{ background-color: {btn_hov}; }}
        QLabel#SectionTitle {{ font-size: {px(11)}px; font-weight: bold; color: {sub_txt}; }}
        QLabel#RelSectionTitle {{ font-size: {px(11)}px; font-weight: bold; color: {"#FFF5F7" if dark else "#831843"}; }}
        QLabel#QueryText {{
            font-family: "SF Mono", "Menlo", "Consolas", monospace;
            font-size: {px(13)}px; font-weight: bold; color: {prev_txt};
        }}
    """
