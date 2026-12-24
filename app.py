# -*- coding: utf-8 -*-
"""Airline Tycoon File Explorer 0.7 - Windows Edition.

Version 0.7 adds safe same-size PNG replacement saving to a new GLI file.
The original archive is never overwritten by the application.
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
            raise ValueError("Unknown archive format!")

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
            raise ValueError("Resource not found!")
        if resource["format"] is None:
            raise ValueError("Unknown image format!")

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
        self.setWindowTitle("Airline Tycoon File Explorer — Windows Edition 0.7")
        self.resize(1380, 850)
        self.reader = None
        self.visible_resources = []
        self.selected_resource = None
        self.current_image = None
        self.current_path = None
        self.archive_size = None
        # Podmiany istnieja tylko w pamieci programu. Oryginalny GLI pozostaje nietkniety.
        self.replacements = {}
        self.language = "ENG"  # Always start in English.

        root = QWidget()
        self.setCentralWidget(root)
        main = QVBoxLayout(root)

        top = QHBoxLayout()
        self.open_btn = QPushButton("Open GLI archive")
        self.open_btn.clicked.connect(self.open_archive)
        self.file_label = QLabel("No archive opened")
        self.file_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        top.addWidget(self.open_btn)
        top.addWidget(self.file_label, 1)
        self.language_btn = QPushButton("PL")
        self.language_btn.setToolTip("Switch to Polish")
        self.language_btn.clicked.connect(self.toggle_language)
        top.addWidget(self.language_btn)
        main.addLayout(top)

        splitter = QSplitter(Qt.Horizontal)
        main.addWidget(splitter, 1)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search resources…")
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
        original_box = QGroupBox("Original from archive")
        self.original_box = original_box
        original_layout = QVBoxLayout(original_box)
        self.preview = QLabel("Select an image from the list")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(250, 250)
        self.preview.setStyleSheet("QLabel { background: #252525; color: #dddddd; border: 1px solid #555; }")
        original_layout.addWidget(self.preview)

        replacement_box = QGroupBox("Replacement preview")
        self.replacement_box = replacement_box
        replacement_layout = QVBoxLayout(replacement_box)
        self.replacement_preview = QLabel("No image imported")
        self.replacement_preview.setAlignment(Qt.AlignCenter)
        self.replacement_preview.setMinimumSize(250, 250)
        self.replacement_preview.setStyleSheet("QLabel { background: #252525; color: #dddddd; border: 1px solid #555; }")
        replacement_layout.addWidget(self.replacement_preview)

        previews.addWidget(original_box)
        previews.addWidget(replacement_box)
        previews.setSizes([1, 1])
        right_layout.addWidget(previews, 3)

        zoom_row = QHBoxLayout()
        self.zoom_label = QLabel("Zoom")
        zoom_row.addWidget(self.zoom_label)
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
        self.tabs.addTab(self.info, "Resource information")
        self.tabs.addTab(self.hex_view, "HEX header")
        self.tabs.addTab(self.archive_info, "Archive information")
        right_layout.addWidget(self.tabs, 2)
        splitter.addWidget(right)
        splitter.setSizes([470, 910])

        bottom = QHBoxLayout()
        self.import_btn = QPushButton("Import PNG — preview replacement")
        self.import_btn.clicked.connect(self.import_replacement)
        self.restore_btn = QPushButton("Restore original")
        self.restore_btn.clicked.connect(self.restore_original)
        self.restore_btn.setEnabled(False)
        self.export_one_btn = QPushButton("Export selected image")
        self.export_one_btn.clicked.connect(self.export_selected)
        self.export_all_btn = QPushButton("Export all images")
        self.export_all_btn.clicked.connect(self.export_all)
        self.save_archive_btn = QPushButton("Save modified GLI as…")
        self.save_archive_btn.clicked.connect(self.save_modified_archive)
        self.save_archive_btn.setEnabled(False)
        bottom.addWidget(self.import_btn)
        bottom.addWidget(self.restore_btn)
        bottom.addWidget(self.export_one_btn)
        bottom.addWidget(self.export_all_btn)
        bottom.addWidget(self.save_archive_btn)
        bottom.addStretch(1)
        main.addLayout(bottom)

        self.setStatusBar(QStatusBar())
        self.apply_language()
        self.setStatus("Ready — import PNG replacements, then save them as a new GLI file")

    def text(self, polish, english):
        return english if self.language == "ENG" else polish

    def toggle_language(self):
        self.language = "PL" if self.language == "ENG" else "ENG"
        self.apply_language()
        self.setStatus(self.text("Gotowy — zaimportuj PNG, a następnie zapisz je jako nowy plik GLI", "Ready — import PNG replacements, then save them as a new GLI file"))
        if self.reader is not None and self.selected_resource is not None:
            self.select_resource()

    def apply_language(self):
        en = self.language == "ENG"
        self.setWindowTitle("Airline Tycoon File Explorer — Windows Edition 0.7")
        self.open_btn.setText("Open GLI archive" if en else "Otwórz archiwum GLI")
        self.file_label.setText("No archive opened" if en and self.reader is None else ("Nie otwarto archiwum" if self.reader is None else os.path.basename(self.current_path or "")))
        self.language_btn.setText("PL" if en else "ENG")
        self.language_btn.setToolTip("Switch to Polish" if en else "Switch to English")
        self.search.setPlaceholderText("Search resources…" if en else "Szukaj zasobu…")
        self.table.setHorizontalHeaderLabels(["Name", "Dimensions", "Format", "Bytes", "Offset"] if en else ["Nazwa", "Wymiary", "Format", "Bajty", "Offset"])
        self.original_box.setTitle("Original from archive" if en else "Oryginał z archiwum")
        self.replacement_box.setTitle("Replacement preview" if en else "Podgląd podmiany")
        if self.current_image is None:
            self.preview.setText("Select an image from the list" if en else "Wybierz grafikę z listy")
        if not self.replacements or (self.selected_resource and self.selected_resource["name"] not in self.replacements):
            self.replacement_preview.setText("No image imported" if en else "Nie zaimportowano grafiki")
        self.zoom_label.setText("Zoom" if en else "Powiększenie")
        self.tabs.setTabText(0, "Resource information" if en else "Informacje o zasobie")
        self.tabs.setTabText(1, "HEX header" if en else "Nagłówek HEX")
        self.tabs.setTabText(2, "Archive information" if en else "Informacje o archiwum")
        if self.reader is not None and self.current_path and self.archive_size is not None:
            count = len(self.reader.resources)
            if en:
                archive_text = (f"File: {os.path.basename(self.current_path)}\nFormat: GLIB2\nSize: {self.archive_size:,} B ({self.archive_size / 1024:.2f} KB)\n"
                                f"Resources: {count}\nResource table start: 0x48\nEntry size: 17 B\n\n"
                                "Same-size PNG replacements can be saved as a new GLI file. The source archive is never overwritten.")
            else:
                archive_text = (f"Plik: {os.path.basename(self.current_path)}\nFormat: GLIB2\nRozmiar: {self.archive_size:,} B ({self.archive_size / 1024:.2f} KB)\n"
                                f"Liczba zasobów: {count}\nPoczątek tabeli: 0x48\nRozmiar wpisu: 17 B\n\n"
                                "Podmiany PNG o oryginalnych wymiarach można zapisać jako nowy plik GLI. Plik źródłowy nie jest nadpisywany.")
            self.archive_info.setPlainText(archive_text)
        self.import_btn.setText("Import PNG — preview replacement" if en else "Importuj PNG — podgląd podmiany")
        self.restore_btn.setText("Restore original" if en else "Przywróć oryginał")
        self.export_one_btn.setText("Export selected image" if en else "Eksportuj wybraną grafikę")
        self.export_all_btn.setText("Export all images" if en else "Eksportuj wszystkie grafiki")
        self.save_archive_btn.setText("Save modified GLI as…" if en else "Zapisz zmodyfikowane GLI jako…")

    def setStatus(self, message):
        # Status strings are passed in both languages by the UI actions.
        self.statusBar().showMessage(message)

    def clear_replacement_preview(self, message=None):
        if message is None:
            message = self.text("Nie zaimportowano grafiki", "No image imported")
        self.replacement_preview.setPixmap(QPixmap())
        self.replacement_preview.setText(message)
        self.restore_btn.setEnabled(False)

    def open_archive(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open GLI archive" if self.language == "ENG" else "Otwórz archiwum GLI", "", "GLI archives (*.gli);;All files (*.*)" if self.language == "ENG" else "Archiwa GLI (*.gli);;Wszystkie pliki (*.*)"
        )
        if not path:
            return
        try:
            reader = GLIReader(path)
            self.reader = reader
            self.current_path = path
            self.replacements.clear()
            self.save_archive_btn.setEnabled(False)
            self.file_label.setText(os.path.basename(path))
            self.populate_table(reader.resources)
            size = os.path.getsize(path)
            self.archive_size = size
            if self.language == "ENG":
                archive_text = (f"File: {os.path.basename(path)}\nFormat: GLIB2\nSize: {size:,} B ({size / 1024:.2f} KB)\n"
                                f"Resources: {len(reader.resources)}\nResource table start: 0x48\nEntry size: 17 B\n\n"
                                "Same-size PNG replacements can be saved as a new GLI file. The source archive is never overwritten.")
            else:
                archive_text = (f"Plik: {os.path.basename(path)}\nFormat: GLIB2\nRozmiar: {size:,} B ({size / 1024:.2f} KB)\n"
                                f"Liczba zasobów: {len(reader.resources)}\nPoczątek tabeli: 0x48\nRozmiar wpisu: 17 B\n\n"
                                "Podmiany PNG o oryginalnych wymiarach można zapisać jako nowy plik GLI. Plik źródłowy nie jest nadpisywany.")
            self.archive_info.setPlainText(archive_text)
            self.apply_language()
            self.info.clear()
            self.hex_view.clear()
            self.preview.setText("Select an image from the list" if self.language == "ENG" else "Wybierz grafikę z listy")
            self.preview.setPixmap(QPixmap())
            self.clear_replacement_preview()
            self.selected_resource = None
            self.current_image = None
            self.setStatus(f"Opened {os.path.basename(path)} — {len(reader.resources)} resources" if self.language == "ENG" else f"Otwarto {os.path.basename(path)} — {len(reader.resources)} zasobów")
        except Exception as exc:
            QMessageBox.critical(self, "Read error" if self.language == "ENG" else "Błąd odczytu", str(exc))
            self.setStatus("Could not open archive" if self.language == "ENG" else "Nie udało się otworzyć archiwum")

    def populate_table(self, resources):
        self.visible_resources = list(resources)
        self.table.setRowCount(len(resources))
        for row, r in enumerate(resources):
            values = [
                r["name"], f'{r["width"]} × {r["height"]}',
                r["format"] or ("UNKNOWN" if self.language == "ENG" else "NIEZNANY"), str(r["data_size"]), hex(r["offset"])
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
        if self.language == "ENG":
            details = (f"Name: {resource['name']}\nDimensions: {resource['width']} × {resource['height']} px\n"
                       f"Format: {resource['format'] or 'UNKNOWN'}\nData size: {resource['data_size']:,} B\n"
                       f"Offset: {hex(start)}\nHeader: {resource['header_size']} B\nEnd of data: {hex(end)}\n\n"
                       + ("RGB565 image" if resource["format"] == "RGB565" else "RGB888 image" if resource["format"] == "RGB888" else "Unrecognized format — further analysis required.")
                       + (f"\n\nPNG replacement: {replacement['width']} × {replacement['height']} px — ready for the next stage" if replacement else "\n\nPNG replacement: none"))
        else:
            details = (f"Nazwa: {resource['name']}\nWymiary: {resource['width']} × {resource['height']} px\n"
                       f"Format: {resource['format'] or 'NIEZNANY'}\nRozmiar danych: {resource['data_size']:,} B\n"
                       f"Offset: {hex(start)}\nNagłówek: {resource['header_size']} B\nKoniec danych: {hex(end)}\n\n"
                       + ("Grafika RGB565" if resource["format"] == "RGB565" else "Grafika RGB888" if resource["format"] == "RGB888" else "Format nierozpoznany — wymaga analizy.")
                       + (f"\n\nPodmiana PNG: {replacement['width']} × {replacement['height']} px — gotowa do dalszego etapu" if replacement else "\n\nPodmiana PNG: brak"))
        self.info.setPlainText(details)
        self.current_image = None
        if resource["format"]:
            try:
                self.current_image = self.reader.extract_image(resource["name"])
                self.update_preview()
            except Exception as exc:
                self.preview.setText((f"Preview error: {exc}" if self.language == "ENG" else f"Błąd podglądu: {exc}"))
                self.preview.setPixmap(QPixmap())
        else:
            self.preview.setText("Unknown image format" if self.language == "ENG" else "Nieznany format grafiki")
            self.preview.setPixmap(QPixmap())
        if replacement:
            self.update_replacement_preview()
            self.restore_btn.setEnabled(True)
        else:
            self.clear_replacement_preview()
        self.setStatus(f"Selected resource: {resource['name']}" if self.language == "ENG" else f"Wybrano zasób: {resource['name']}")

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
            QMessageBox.information(self, "Import PNG", "Open an archive and select an image first." if self.language == "ENG" else "Najpierw otwórz archiwum i wybierz grafikę z listy.")
            return
        resource = self.selected_resource
        if resource["format"] not in ("RGB565", "RGB888"):
            QMessageBox.warning(self, "Import PNG", "The selected resource is not a recognized RGB565/RGB888 image." if self.language == "ENG" else "Wybrany zasób nie jest rozpoznaną grafiką RGB565/RGB888.")
            return

        path, _ = QFileDialog.getOpenFileName(self, "Select PNG image" if self.language == "ENG" else "Wybierz grafikę PNG", "", "PNG images (*.png)" if self.language == "ENG" else "Obrazy PNG (*.png)")
        if not path:
            return

        try:
            from PIL import Image
            with Image.open(path) as source:
                if source.format != "PNG":
                    raise ValueError("The selected file is not a valid PNG image." if self.language == "ENG" else "Wybrany plik nie jest prawidłowym plikiem PNG.")
                replacement_image = source.convert("RGB")

            expected = (resource["width"], resource["height"])
            received = replacement_image.size
            if received != expected:
                QMessageBox.warning(
                    self,
                    "Dimension mismatch" if self.language == "ENG" else "Niezgodne wymiary",
                    f"The image dimensions do not match.\n\n" if self.language == "ENG" else "Grafika ma nieprawidłowe wymiary.\n\n"
                    f"Required: {expected[0]} × {expected[1]} px\n" if self.language == "ENG" else f"Wymagane: {expected[0]} × {expected[1]} px\n"
                    f"Received: {received[0]} × {received[1]} px\n\n" if self.language == "ENG" else f"Otrzymane: {received[0]} × {received[1]} px\n\n"
                    "Images are not scaled automatically at this stage." if self.language == "ENG" else "Na tym etapie nie skalujemy grafiki automatycznie."
                )
                return

            self.replacements[resource["name"]] = {
                "image": replacement_image,
                "width": received[0],
                "height": received[1],
                "source_path": path,
            }
            self.save_archive_btn.setEnabled(True)
            self.update_replacement_preview()
            if self.language == "ENG":
                import_details = (f"\n\nPNG imported: {os.path.basename(path)}\n"
                                  f"Dimensions: {received[0]} × {received[1]} px\n"
                                  "Status: replacement preview — the original GLI file has not been modified.")
            else:
                import_details = (f"\n\nZaimportowano PNG: {os.path.basename(path)}\n"
                                  f"Wymiary: {received[0]} × {received[1]} px\n"
                                  "Status: podgląd podmiany — oryginalny plik GLI nie został zmieniony.")
            self.info.append(import_details)
            self.setStatus(f"Imported replacement preview for resource {resource['name']}" if self.language == "ENG" else f"Zaimportowano podgląd podmiany dla zasobu {resource['name']}")
        except Exception as exc:
            QMessageBox.critical(self, "PNG import error" if self.language == "ENG" else "Błąd importu PNG", str(exc))

    @staticmethod
    def _encode_replacement_pixels(image, pixel_format):
        """Convert an RGB PIL image to the archive's raw pixel format."""
        import numpy as np

        rgb = np.asarray(image.convert("RGB"), dtype=np.uint8)
        if pixel_format == "RGB888":
            return rgb.tobytes(order="C")
        if pixel_format == "RGB565":
            r = (rgb[:, :, 0].astype(np.uint16) >> 3) & 0x1F
            g = (rgb[:, :, 1].astype(np.uint16) >> 2) & 0x3F
            b = (rgb[:, :, 2].astype(np.uint16) >> 3) & 0x1F
            packed = (r << 11) | (g << 5) | b
            return packed.astype("<u2", copy=False).tobytes(order="C")
        raise ValueError("Unsupported pixel format / Nieobsługiwany format pikseli")

    def save_modified_archive(self):
        """Save same-dimension replacements while preserving all archive offsets."""
        if self.reader is None or not self.replacements:
            QMessageBox.information(
                self, "Save GLI" if self.language == "ENG" else "Zapis GLI",
                "Import at least one PNG replacement first." if self.language == "ENG" else "Najpierw zaimportuj przynajmniej jedną grafikę PNG."
            )
            return

        base = os.path.splitext(self.current_path or "archive.gli")[0] + "_modified.gli"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save modified GLI archive" if self.language == "ENG" else "Zapisz zmodyfikowane archiwum GLI",
            base,
            "GLI archives (*.gli)" if self.language == "ENG" else "Archiwa GLI (*.gli)"
        )
        if not path:
            return
        if not path.lower().endswith(".gli"):
            path += ".gli"
        if os.path.abspath(path).casefold() == os.path.abspath(self.current_path).casefold():
            QMessageBox.warning(
                self, "Protected original" if self.language == "ENG" else "Ochrona oryginału",
                "Choose a different file name. The source archive will not be overwritten." if self.language == "ENG" else "Wybierz inną nazwę pliku. Archiwum źródłowe nie zostanie nadpisane."
            )
            return

        try:
            output = bytearray(self.reader.data)
            for name, replacement in self.replacements.items():
                resource = next((r for r in self.reader.resources if r["name"] == name), None)
                if resource is None:
                    raise ValueError(f"Resource not found: {name}")
                if resource["format"] not in ("RGB565", "RGB888"):
                    raise ValueError(f"Unsupported resource format: {name}")
                image = replacement["image"]
                if image.size != (resource["width"], resource["height"]):
                    raise ValueError(f"Dimensions changed for {name}. Re-import an image with the original dimensions.")
                pixel_bytes = self._encode_replacement_pixels(image, resource["format"])
                if len(pixel_bytes) != resource["data_size"]:
                    raise ValueError(f"Encoded data size mismatch for {name}.")
                start = resource["offset"] + resource["header_size"]
                end = start + resource["data_size"]
                if end > len(output):
                    raise ValueError(f"Resource data exceeds archive bounds: {name}")
                output[start:end] = pixel_bytes

            # Verify the generated archive can be parsed and all resource locations remain intact.
            temp_path = path + ".tmp"
            with open(temp_path, "wb") as f:
                f.write(output)
                f.flush()
                os.fsync(f.fileno())
            try:
                check = GLIReader(temp_path)
                if len(check.resources) != len(self.reader.resources):
                    raise ValueError("Verification failed: resource count changed.")
                for old, new in zip(self.reader.resources, check.resources):
                    if old["name"] != new["name"] or old["offset"] != new["offset"] or old["data_size"] != new["data_size"]:
                        raise ValueError("Verification failed: archive resource layout changed.")
                os.replace(temp_path, path)
            except Exception:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
                raise

            self.setStatus(
                f"Saved modified archive: {path}" if self.language == "ENG" else f"Zapisano zmodyfikowane archiwum: {path}"
            )
            QMessageBox.information(
                self, "GLI saved" if self.language == "ENG" else "Zapisano GLI",
                (f"Modified archive saved successfully.\n\nFile: {path}\nReplaced resources: {len(self.replacements)}\n\nThe original archive was not changed." if self.language == "ENG" else
                 f"Zmodyfikowane archiwum zapisano pomyślnie.\n\nPlik: {path}\nPodmienione zasoby: {len(self.replacements)}\n\nOryginalne archiwum nie zostało zmienione.")
            )
        except Exception as exc:
            QMessageBox.critical(
                self, "Save error" if self.language == "ENG" else "Błąd zapisu", str(exc)
            )

    def restore_original(self):
        if self.selected_resource is None:
            return
        name = self.selected_resource["name"]
        if name in self.replacements:
            del self.replacements[name]
        self.save_archive_btn.setEnabled(bool(self.replacements))
        self.clear_replacement_preview(self.text("Przywrócono oryginał", "Original restored"))
        self.select_resource()
        self.setStatus(f"Restored original preview for resource {name}" if self.language == "ENG" else f"Przywrócono oryginalny podgląd zasobu {name}")

    def export_selected(self):
        if self.reader is None or self.selected_resource is None:
            QMessageBox.information(self, "PNG export", "Open an archive and select an image first." if self.language == "ENG" else "Najpierw otwórz archiwum i wybierz grafikę.")
            return
        r = self.selected_resource
        if not r["format"]:
            QMessageBox.warning(self, "PNG export", "The selected resource is not a recognized image." if self.language == "ENG" else "Wybrany zasób nie jest rozpoznaną grafiką.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save image" if self.language == "ENG" else "Zapisz grafikę", r["name"] + ".png", "PNG image (*.png)" if self.language == "ENG" else "Obraz PNG (*.png)")
        if not path:
            return
        try:
            self.reader.extract_image(r["name"]).save(path, "PNG")
            self.setStatus(f"Saved original image: {path}" if self.language == "ENG" else f"Zapisano oryginalną grafikę: {path}")
        except Exception as exc:
            QMessageBox.critical(self, "Export error" if self.language == "ENG" else "Błąd eksportu", str(exc))

    def export_all(self):
        if self.reader is None:
            QMessageBox.information(self, "ZIP export", "Open a GLI archive first." if self.language == "ENG" else "Najpierw otwórz archiwum GLI.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save ZIP archive" if self.language == "ENG" else "Zapisz archiwum ZIP", "GLI_EXPORT.zip", "ZIP archive (*.zip)" if self.language == "ENG" else "Archiwum ZIP (*.zip)")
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
                QMessageBox.information(self, "ZIP export", "No images found to export." if self.language == "ENG" else "Nie znaleziono grafik do eksportu.")
            else:
                self.setStatus(f"Exported {count} original images to {path}" if self.language == "ENG" else f"Wyeksportowano {count} oryginalnych grafik do {path}")
        except Exception as exc:
            QMessageBox.critical(self, "Export error" if self.language == "ENG" else "Błąd eksportu", str(exc))


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Airline Tycoon File Explorer")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
