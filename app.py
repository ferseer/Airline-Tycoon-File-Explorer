# -*- coding: utf-8 -*-
"""Airline Tycoon File Explorer 0.6 - Windows Edition.

Etap 1: import PNG do podgladu, porownanie z oryginalem i przywracanie.
Oryginalne archiwum GLI nie jest modyfikowane. Zapis zmodyfikowanego GLI
zostanie dodany dopiero po przetestowaniu podgladu i konwersji pikseli.
"""

import os
import struct
import sys
import zipfile
import io

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QImage
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFileDialog, QMessageBox,
    QVBoxLayout, QHBoxLayout, QSplitter, QTableWidget, QTableWidgetItem,
    QLabel, QPushButton, QSlider, QTabWidget, QTextEdit, QHeaderView,
    QLineEdit, QStatusBar, QGroupBox
)


class GLIReader:
    """Czytnik archiwow GLIB2."""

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
            if data_size == 0 or offset + header_size + data_size > len(data):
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
                "format": pixel_format,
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

        # Biblioteki graficzne sa ladowane dopiero przy podgladzie/eksporcie.
        from PIL import Image

        if resource["format"] == "RGB565":
            import numpy as np
            arr = np.frombuffer(pixels, dtype="<u2").reshape(height, width)
            r = ((arr >> 11) & 0x1F) * 255 // 31
            g = ((arr >> 5) & 0x3F) * 255 // 63
            b = (arr & 0x1F) * 255 // 31
            rgb = np.stack([r, g, b], axis=-1).astype(np.uint8)
        else:
            import numpy as np
            rgb = np.frombuffer(pixels, dtype=np.uint8).reshape(height, width, 3)

        return Image.fromarray(rgb, "RGB")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Airline Tycoon File Explorer — Windows Edition 0.6")
        self.resize(1380, 850)
        self.reader = None
        self.visible_resources = []
        self.selected_resource = None
        self.current_image = None
        self.current_path = None
        # Podmiany istnieja tylko w pamieci programu. Oryginalny GLI pozostaje nietkniety.
        self.replacements = {}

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
        for col in range(1, 5):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        left_layout.addWidget(self.table)
        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)

        # Dwa niezalezne panele: oryginal i importowana grafika.
        previews = QSplitter(Qt.Horizontal)
        original_box = QGroupBox("Oryginał z archiwum")
        original_layout = QVBoxLayout(original_box)
        self.preview = QLabel("Wybierz grafikę z listy")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(250, 250)
        self.preview.setStyleSheet("QLabel { background: #252525; color: #dddddd; border: 1px solid #555; }")
        original_layout.addWidget(self.preview)

        replacement_box = QGroupBox("Podgląd podmiany")
        replacement_layout = QVBoxLayout(replacement_box)
        self.replacement_preview = QLabel("Nie zaimportowano grafiki")
        self.replacement_preview.setAlignment(Qt.AlignCenter)
        self.replacement_preview.setMinimumSize(250, 250)
        self.replacement_preview.setStyleSheet("QLabel { background: #252525; color: #dddddd; border: 1px solid #555; }")
        replacement_layout.addWidget(self.replacement_preview)

        previews.addWidget(original_box)
        previews.addWidget(replacement_box)
        previews.setSizes([1, 1])
        right_layout.addWidget(previews, 3)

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
        right_layout.addWidget(self.tabs, 2)
        splitter.addWidget(right)
        splitter.setSizes([470, 910])

        bottom = QHBoxLayout()
        self.import_btn = QPushButton("Importuj PNG — podgląd podmiany")
        self.import_btn.clicked.connect(self.import_replacement)
        self.restore_btn = QPushButton("Przywróć oryginał")
        self.restore_btn.clicked.connect(self.restore_original)
        self.restore_btn.setEnabled(False)
        self.export_one_btn = QPushButton("Eksportuj wybraną grafikę")
        self.export_one_btn.clicked.connect(self.export_selected)
        self.export_all_btn = QPushButton("Eksportuj wszystkie grafiki")
        self.export_all_btn.clicked.connect(self.export_all)
        bottom.addWidget(self.import_btn)
        bottom.addWidget(self.restore_btn)
        bottom.addWidget(self.export_one_btn)
        bottom.addWidget(self.export_all_btn)
        bottom.addStretch(1)
        main.addLayout(bottom)

        self.setStatusBar(QStatusBar())
        self.setStatus("Gotowy — podmiany są na razie tylko w podglądzie")

    def setStatus(self, message):
        self.statusBar().showMessage(message)

    def clear_replacement_preview(self, message="Nie zaimportowano grafiki"):
        self.replacement_preview.setPixmap(QPixmap())
        self.replacement_preview.setText(message)
        self.restore_btn.setEnabled(False)

    def open_archive(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Otwórz archiwum GLI", "", "Archiwa GLI (*.gli);;Wszystkie pliki (*.*)"
        )
        if not path:
            return
        try:
            reader = GLIReader(path)
            self.reader = reader
            self.current_path = path
            self.replacements.clear()
            self.file_label.setText(os.path.basename(path))
            self.populate_table(reader.resources)
            size = os.path.getsize(path)
            self.archive_info.setPlainText(
                f"Plik: {os.path.basename(path)}\n"
                f"Format: GLIB2\nRozmiar: {size:,} B ({size / 1024:.2f} KB)\n"
                f"Liczba zasobów: {len(reader.resources)}\n"
                f"Początek tabeli: 0x48\nRozmiar wpisu: 17 B\n\n"
                "Podmiany PNG w wersji 0.6 są tymczasowe i nie zmieniają pliku źródłowego."
            )
            self.info.clear()
            self.hex_view.clear()
            self.preview.setText("Wybierz grafikę z listy")
            self.preview.setPixmap(QPixmap())
            self.clear_replacement_preview()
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
        replacement = self.replacements.get(resource["name"])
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
            + (f"\n\nPodmiana PNG: {replacement['width']} × {replacement['height']} px — gotowa do dalszego etapu"
               if replacement else "\n\nPodmiana PNG: brak")
        )
        self.current_image = None
        if resource["format"]:
            try:
                self.current_image = self.reader.extract_image(resource["name"])
                self.update_preview()
            except Exception as exc:
                self.preview.setText(f"Błąd podglądu: {exc}")
                self.preview.setPixmap(QPixmap())
        else:
            self.preview.setText("Nieznany format grafiki")
            self.preview.setPixmap(QPixmap())
        if replacement:
            self.update_replacement_preview()
            self.restore_btn.setEnabled(True)
        else:
            self.clear_replacement_preview()
        self.setStatus(f"Wybrano zasób: {resource['name']}")

    def _set_image_on_label(self, label, image):
        if image is None:
            label.setPixmap(QPixmap())
            return
        factor = self.zoom.value() / 100.0
        width = max(1, int(image.width * factor))
        height = max(1, int(image.height * factor))
        from PIL import Image
        resized = image.resize((width, height), Image.Resampling.NEAREST)
        rgb = resized.convert("RGB")
        data = rgb.tobytes("raw", "RGB")
        qimage = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format_RGB888).copy()
        label.setPixmap(QPixmap.fromImage(qimage))

    def update_preview(self):
        self.zoom_value.setText(f"{self.zoom.value()}%")
        if self.current_image is not None:
            self._set_image_on_label(self.preview, self.current_image)
        if self.selected_resource is not None:
            replacement = self.replacements.get(self.selected_resource["name"])
            if replacement:
                self._set_image_on_label(self.replacement_preview, replacement["image"])

    def update_replacement_preview(self):
        if self.selected_resource is None:
            return
        replacement = self.replacements.get(self.selected_resource["name"])
        if replacement:
            self.replacement_preview.setText("")
            self._set_image_on_label(self.replacement_preview, replacement["image"])
        else:
            self.clear_replacement_preview()

    def import_replacement(self):
        if self.reader is None or self.selected_resource is None:
            QMessageBox.information(self, "Import PNG", "Najpierw otwórz archiwum i wybierz grafikę z listy.")
            return
        resource = self.selected_resource
        if resource["format"] not in ("RGB565", "RGB888"):
            QMessageBox.warning(self, "Import PNG", "Wybrany zasób nie jest rozpoznaną grafiką RGB565/RGB888.")
            return

        path, _ = QFileDialog.getOpenFileName(self, "Wybierz grafikę PNG", "", "Obrazy PNG (*.png)")
        if not path:
            return

        try:
            from PIL import Image
            with Image.open(path) as source:
                if source.format != "PNG":
                    raise ValueError("Wybrany plik nie jest prawidłowym plikiem PNG.")
                replacement_image = source.convert("RGB")

            expected = (resource["width"], resource["height"])
            received = replacement_image.size
            if received != expected:
                QMessageBox.warning(
                    self,
                    "Niezgodne wymiary",
                    f"Grafika ma nieprawidłowe wymiary.\n\n"
                    f"Wymagane: {expected[0]} × {expected[1]} px\n"
                    f"Otrzymane: {received[0]} × {received[1]} px\n\n"
                    "Na tym etapie nie skalujemy grafiki automatycznie."
                )
                return

            self.replacements[resource["name"]] = {
                "image": replacement_image,
                "width": received[0],
                "height": received[1],
                "source_path": path,
            }
            self.update_replacement_preview()
            self.info.append(
                f"\n\nZaimportowano PNG: {os.path.basename(path)}\n"
                f"Wymiary: {received[0]} × {received[1]} px\n"
                "Status: podgląd podmiany — oryginalny plik GLI nie został zmieniony."
            )
            self.setStatus(f"Zaimportowano podgląd podmiany dla zasobu {resource['name']}")
        except Exception as exc:
            QMessageBox.critical(self, "Błąd importu PNG", str(exc))

    def restore_original(self):
        if self.selected_resource is None:
            return
        name = self.selected_resource["name"]
        if name in self.replacements:
            del self.replacements[name]
        self.clear_replacement_preview("Przywrócono oryginał")
        self.select_resource()
        self.setStatus(f"Przywrócono oryginalny podgląd zasobu {name}")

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
            self.setStatus(f"Zapisano oryginalną grafikę: {path}")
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
                    buffer = io.BytesIO()
                    image.save(buffer, format="PNG")
                    archive.writestr(r["name"] + ".png", buffer.getvalue())
                    count += 1
            if count == 0:
                QMessageBox.information(self, "Eksport ZIP", "Nie znaleziono grafik do eksportu.")
            else:
                self.setStatus(f"Wyeksportowano {count} oryginalnych grafik do {path}")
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
