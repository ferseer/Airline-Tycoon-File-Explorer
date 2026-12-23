# -*- coding: utf-8 -*-
"""
Airline Tycoon File Explorer - Windows Edition
Pierwszy natywny prototyp. Odczyt archiwów GLIB2 i eksport grafik.
"""

import os
import struct
import sys
import zipfile
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QImage
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFileDialog, QMessageBox,
    QVBoxLayout, QHBoxLayout, QSplitter, QTableWidget, QTableWidgetItem,
    QLabel, QPushButton, QSlider, QTabWidget, QTextEdit, QGroupBox,
    QHeaderView, QLineEdit, QStatusBar
)


class GLIReader:
    """Czytnik GLIB2 oparty na sprawdzonym parserze z wersji 0.4.2."""

    def __init__(self, filepath):
        self.filepath = filepath
        with open(filepath, "rb") as f:
            self.data = f.read()
        self.resources = []
        self.parse()

    def parse(self):
        data = self.data
        if data[:5] != b"GLIB2":
            raise ValueError("Nieznany format archiwum!")

        pos = 0x48
        record_size = 17

        while pos + record_size <= len(data):
            raw_name = data[pos:pos + 8]
            if raw_name == bytes(8):
                break

            name = raw_name.split(b"\0")[0].decode("ascii", errors="replace")
            offset = struct.unpack_from("<I", data, pos + 8)[0]

            if offset + 76 > len(data):
                break

            header_size, data_size, width, height = struct.unpack_from("<4I", data, offset)

            if header_size != 76:
                break
            if not (0 < width <= 8192 and 0 < height <= 8192):
                break
            if data_size == 0:
                break
            if offset + header_size + data_size > len(data):
                break

            pixel_format = None
            if data_size == width * height * 2:
                pixel_format = "RGB565"
            elif data_size == width * height * 3:
                pixel_format = "RGB888"

            self.resources.append({
                "name": name,
                "offset": offset,
                "header_size": header_size,
                "data_size": data_size,
                "width": width,
                "height": height,
                "format": pixel_format
            })
            pos += record_size

    def extract_image(self, resource_name):
        resource = next((r for r in self.resources if r["name"] == resource_name), None)
        if resource is None:
            raise ValueError("Nie znaleziono zasobu!")
        if resource["format"] is None:
            raise ValueError("Nieznany format grafiki!")

        offset = resource["offset"] + resource["header_size"]
        width, height = resource["width"], resource["height"]
        pixels = self.data[offset:offset + resource["data_size"]]

        # Cięższe biblioteki ładujemy dopiero wtedy, gdy użytkownik
        # rzeczywiście wybierze grafikę do podglądu lub eksportu.
        from PIL import Image

        if resource["format"] == "RGB565":
            import numpy as np
            arr = np.frombuffer(pixels, dtype="<u2").reshape(height, width)
            r = ((arr >> 11) & 0x1F) * 255 // 31
            g = ((arr >> 5) & 0x3F) * 255 // 63
            b = (arr & 0x1F) * 255 // 31
            rgb = np.stack([r, g, b], axis=-1).astype(np.uint8)
        else:
            rgb = np.frombuffer(pixels, dtype=np.uint8).reshape(height, width, 3)

        return Image.fromarray(rgb, "RGB")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Airline Tycoon File Explorer — Windows Edition")
        self.resize(1250, 800)
        self.reader = None
        self.visible_resources = []
        self.selected_resource = None
        self.current_image = None
        self.current_path = None

        root = QWidget()
        self.setCentralWidget(root)
        main = QVBoxLayout(root)

        top = QHBoxLayout()
        self.open_btn = QPushButton("Otwórz archiwum GLI")
        self.open_btn.clicked.connect(self.open_archive)
        self.file_label = QLabel("Nie otwarto archiwum")
        self.file_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        top.addWidget(self.open_btn)
        top.addWidget(self.file_label, 1)
        main.addLayout(top)

        splitter = QSplitter(Qt.Horizontal)
        main.addWidget(splitter, 1)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Szukaj zasobu…")
        self.search.textChanged.connect(self.filter_resources)
        left_layout.addWidget(self.search)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Nazwa", "Wymiary", "Format", "Bajty", "Offset"])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self.select_resource)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        left_layout.addWidget(self.table)
        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        self.preview = QLabel("Wybierz grafikę z listy")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(400, 350)
        self.preview.setStyleSheet("QLabel { background: #252525; color: #dddddd; border: 1px solid #555; }")
        right_layout.addWidget(self.preview, 1)

        zoom_row = QHBoxLayout()
        zoom_row.addWidget(QLabel("Powiększenie"))
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(25, 400)
        self.zoom.setValue(100)
        self.zoom.setTickInterval(25)
        self.zoom.valueChanged.connect(self.update_preview)
        zoom_row.addWidget(self.zoom, 1)
        self.zoom_value = QLabel("100%")
        zoom_row.addWidget(self.zoom_value)
        right_layout.addLayout(zoom_row)

        self.tabs = QTabWidget()
        self.info = QTextEdit()
        self.info.setReadOnly(True)
        self.hex_view = QTextEdit()
        self.hex_view.setReadOnly(True)
        self.archive_info = QTextEdit()
        self.archive_info.setReadOnly(True)
        self.tabs.addTab(self.info, "Informacje o zasobie")
        self.tabs.addTab(self.hex_view, "Nagłówek HEX")
        self.tabs.addTab(self.archive_info, "Informacje o archiwum")
        right_layout.addWidget(self.tabs, 1)
        splitter.addWidget(right)
        splitter.setSizes([500, 750])

        bottom = QHBoxLayout()
        self.export_one_btn = QPushButton("Eksportuj wybraną grafikę")
        self.export_one_btn.clicked.connect(self.export_selected)
        self.export_all_btn = QPushButton("Eksportuj wszystkie grafiki")
        self.export_all_btn.clicked.connect(self.export_all)
        bottom.addWidget(self.export_one_btn)
        bottom.addWidget(self.export_all_btn)
        bottom.addStretch(1)
        main.addLayout(bottom)

        self.setStatusBar(QStatusBar())
        self.setStatus("Gotowy")

    def setStatus(self, message):
        self.statusBar().showMessage(message)

    def open_archive(self):
        path, _ = QFileDialog.getOpenFileName(self, "Otwórz archiwum GLI", "", "Archiwa GLI (*.gli);;Wszystkie pliki (*.*)")
        if not path:
            return
        try:
            reader = GLIReader(path)
            self.reader = reader
            self.current_path = path
            self.file_label.setText(os.path.basename(path))
            self.populate_table(reader.resources)
            size = os.path.getsize(path)
            self.archive_info.setPlainText(
                f"Plik: {os.path.basename(path)}\n"
                f"Format: GLIB2\nRozmiar: {size:,} B ({size / 1024:.2f} KB)\n"
                f"Liczba zasobów: {len(reader.resources)}\n"
                f"Początek tabeli: 0x48\nRozmiar wpisu: 17 B"
            )
            self.info.clear()
            self.hex_view.clear()
            self.preview.setText("Wybierz grafikę z listy")
            self.preview.setPixmap(QPixmap())
            self.selected_resource = None
            self.current_image = None
            self.setStatus(f"Otwarto {os.path.basename(path)} — {len(reader.resources)} zasobów")
        except Exception as exc:
            QMessageBox.critical(self, "Błąd odczytu", str(exc))
            self.setStatus("Nie udało się otworzyć archiwum")

    def populate_table(self, resources):
        self.visible_resources = list(resources)
        self.table.setRowCount(len(resources))
        for row, r in enumerate(resources):
            values = [
                r["name"], f'{r["width"]} × {r["height"]}',
                r["format"] or "NIEZNANY", str(r["data_size"]), hex(r["offset"])
            ]
            for col, value in enumerate(values):
                self.table.setItem(row, col, QTableWidgetItem(value))
        self.table.clearSelection()

    def filter_resources(self, text):
        if self.reader is None:
            return
        filtered = [r for r in self.reader.resources if text.strip().lower() in r["name"].lower()]
        self.populate_table(filtered)

    def select_resource(self):
        if self.reader is None:
            return
        row = self.table.currentRow()
        if row < 0 or row >= len(self.visible_resources):
            return
        resource = self.visible_resources[row]
        self.selected_resource = resource
        start = resource["offset"]
        header = self.reader.data[start:start + resource["header_size"]]
        self.hex_view.setPlainText(header.hex(" ").upper())
        end = start + resource["header_size"] + resource["data_size"]
        self.info.setPlainText(
            f"Nazwa: {resource['name']}\n"
            f"Wymiary: {resource['width']} × {resource['height']} px\n"
            f"Format: {resource['format'] or 'NIEZNANY'}\n"
            f"Rozmiar danych: {resource['data_size']:,} B\n"
            f"Offset: {hex(start)}\nNagłówek: {resource['header_size']} B\n"
            f"Koniec danych: {hex(end)}\n\n"
            + ("Grafika RGB565" if resource["format"] == "RGB565" else
               "Grafika RGB888" if resource["format"] == "RGB888" else
               "Format nierozpoznany — wymaga analizy.")
        )
        self.current_image = None
        if resource["format"]:
            try:
                self.current_image = self.reader.extract_image(resource["name"])
                self.update_preview()
            except Exception as exc:
                self.preview.setText(f"Błąd podglądu: {exc}")
        else:
            self.preview.setText("Nieznany format grafiki")
            self.preview.setPixmap(QPixmap())
        self.setStatus(f"Wybrano zasób: {resource['name']}")

    def update_preview(self):
        self.zoom_value.setText(f"{self.zoom.value()}%")
        if self.current_image is None:
            return
        image = self.current_image
        factor = self.zoom.value() / 100.0
        width = max(1, int(image.width * factor))
        height = max(1, int(image.height * factor))
        from PIL import Image
        resized = image.resize((width, height), Image.Resampling.NEAREST)
        rgb = resized.convert("RGB")
        data = rgb.tobytes("raw", "RGB")
        qimage = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format_RGB888).copy()
        pixmap = QPixmap.fromImage(qimage)
        self.preview.setPixmap(pixmap)

    def export_selected(self):
        if self.reader is None or self.selected_resource is None:
            QMessageBox.information(self, "Eksport PNG", "Najpierw otwórz archiwum i wybierz grafikę.")
            return
        r = self.selected_resource
        if not r["format"]:
            QMessageBox.warning(self, "Eksport PNG", "Wybrany zasób nie jest rozpoznaną grafiką.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Zapisz grafikę", r["name"] + ".png", "Obraz PNG (*.png)")
        if not path:
            return
        try:
            self.reader.extract_image(r["name"]).save(path, "PNG")
            self.setStatus(f"Zapisano: {path}")
        except Exception as exc:
            QMessageBox.critical(self, "Błąd eksportu", str(exc))

    def export_all(self):
        if self.reader is None:
            QMessageBox.information(self, "Eksport ZIP", "Najpierw otwórz archiwum GLI.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Zapisz archiwum ZIP", "GLI_EXPORT.zip", "Archiwum ZIP (*.zip)")
        if not path:
            return
        if not path.lower().endswith(".zip"):
            path += ".zip"
        count = 0
        try:
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for r in self.reader.resources:
                    if r["format"] is None:
                        continue
                    image = self.reader.extract_image(r["name"])
                    import io
                    buffer = io.BytesIO()
                    image.save(buffer, format="PNG")
                    archive.writestr(r["name"] + ".png", buffer.getvalue())
                    count += 1
            if count == 0:
                QMessageBox.information(self, "Eksport ZIP", "Nie znaleziono grafik do eksportu.")
            else:
                self.setStatus(f"Wyeksportowano {count} grafik do {path}")
        except Exception as exc:
            QMessageBox.critical(self, "Błąd eksportu", str(exc))


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Airline Tycoon File Explorer")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
