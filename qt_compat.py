"""Qt 互換レイヤー（AST全スキャン自動生成: PySide6 / PySide2 両対応）"""
try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import (QEvent, QMimeData, QObject, QPoint, QRect, QSettings, QSize, QThread, QTimer, Qt, Signal, Slot)
    from PySide6.QtGui import (QColor, QDrag, QIcon, QKeySequence, QPainter, QPen, QPixmap, QPolygon)
    from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QGraphicsDropShadowEffect, QHBoxLayout, QInputDialog, QLabel, QLayout, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton, QRadioButton, QScrollArea, QSizePolicy, QSlider, QSplitter, QVBoxLayout, QWidget, QWidgetAction)
    QT_BACKEND = "PySide6"
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets
    from PySide2.QtCore import (QEvent, QMimeData, QObject, QPoint, QRect, QSettings, QSize, QThread, QTimer, Qt, Signal, Slot)
    from PySide2.QtGui import (QColor, QDrag, QIcon, QKeySequence, QPainter, QPen, QPixmap, QPolygon)
    from PySide2.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QGraphicsDropShadowEffect, QHBoxLayout, QInputDialog, QLabel, QLayout, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton, QRadioButton, QScrollArea, QSizePolicy, QSlider, QSplitter, QVBoxLayout, QWidget, QWidgetAction)
    QT_BACKEND = "PySide2"

def exec_dialog(dlg):
    return dlg.exec() if hasattr(dlg, "exec") else dlg.exec_()
