try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import (Qt, QTimer, QThread, Signal, Slot, QUrl, QRect, QRectF, QPointF, QSize,
        QEvent, QObject, QMimeData, QPoint, QSettings)
    from PySide6.QtGui import (QIcon, QPixmap, QImage, QPainter, QColor, QFont, QPen, QBrush,
        QLinearGradient, QPainterPath, QAction, QKeySequence, QShortcut, QGuiApplication,
        QDrag, QFontMetrics, QPolygon)
    from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLayout,
        QLabel, QLineEdit, QPushButton, QComboBox, QCheckBox, QScrollArea, QFrame, QMessageBox,
        QFileDialog, QInputDialog, QDialog, QDialogButtonBox, QMenu, QProgressDialog, QSizePolicy,
        QToolTip, QListWidget, QListWidgetItem, QAbstractItemView)
    QT_BACKEND = "PySide6"
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets
    from PySide2.QtCore import (Qt, QTimer, QThread, Signal, Slot, QUrl, QRect, QRectF, QPointF, QSize,
        QEvent, QObject, QMimeData, QPoint, QSettings)
    from PySide2.QtGui import (QIcon, QPixmap, QImage, QPainter, QColor, QFont, QPen, QBrush,
        QLinearGradient, QPainterPath, QKeySequence, QGuiApplication, QDrag, QFontMetrics, QPolygon)
    from PySide2.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLayout,
        QLabel, QLineEdit, QPushButton, QComboBox, QCheckBox, QScrollArea, QFrame, QMessageBox,
        QFileDialog, QInputDialog, QDialog, QDialogButtonBox, QMenu, QProgressDialog, QSizePolicy,
        QToolTip, QListWidget, QListWidgetItem, QAbstractItemView, QAction, QShortcut)
    QT_BACKEND = "PySide2"

def exec_dialog(dlg):
    return dlg.exec() if hasattr(dlg, "exec") else dlg.exec_()
