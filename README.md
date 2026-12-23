# Airline Tycoon File Explorer — Windows Edition

To jest pierwszy natywny prototyp aplikacji Windows.

## Co zawiera
- Otwieranie archiwów `.gli` w formacie GLIB2
- Lista i filtrowanie zasobów
- Podgląd grafik RGB565 i RGB888
- Powiększanie obrazu
- Informacje o zasobie i nagłówek HEX
- Eksport wybranej grafiki do PNG
- Eksport wszystkich rozpoznanych grafik do ZIP

## Budowanie EXE bez instalowania czegokolwiek na swoim komputerze

Budowanie odbywa się na maszynie Windows w GitHub Actions.

1. Utwórz repozytorium na GitHubie.
2. Wgraj do niego cały katalog tego projektu, zachowując strukturę `.github/workflows`.
3. Otwórz zakładkę **Actions**.
4. Wybierz **Build Windows EXE**.
5. Kliknij **Run workflow**.
6. Po zakończeniu zadania pobierz artefakt `AirlineTycoonFileExplorer-Windows`.
7. Rozpakuj ZIP. Uruchom `AirlineTycoonFileExplorer.exe` z folderu.

Pierwsze uruchomienie i budowanie wymagają internetu po stronie GitHub. Gotowa aplikacja jest uruchamiana lokalnie i nie wymaga internetu ani przeglądarki.

## Ważne
To prototyp oparty na dostarczonym kodzie 0.4.2. Nie zawiera jeszcze późniejszych funkcji, których kodu nie mamy (np. importu PNG i porównywania importu z oryginałem). Oryginalne archiwa GLI są tylko odczytywane — program ich nie modyfikuje.
