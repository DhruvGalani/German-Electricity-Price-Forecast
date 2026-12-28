# Strompreisprognose für Deutschland

[English](README.md) | **Deutsch**

Sagt jeden Morgen vor der Auktion die stündlichen Day-Ahead-Strompreise für den nächsten Tag voraus und verfolgt, wie gut jede Prognose war.

**Live-App:** https://german-electricity-price-forecast.streamlit.app/?lang=de

## Funktionen

- Prognose für jede Stunde des nächsten Tages in €/MWh
- Findet die günstigste Zeit für Waschmaschine, Spülmaschine oder Wallbox
- Vergleicht jede Prognose mit dem offiziellen Preis und zwei einfachen Vergleichswerten: dieselbe Stunde gestern und dieselbe Stunde in der Vorwoche

Der aktuelle Live-Fehler und der Backtest stehen in der App unter **Genauigkeit**.

## Funktionsweise

```
SMARD.de (Preise) ─────────┐
                           ├─> pipeline.py ──> PostgreSQL (Neon) ──> app.py (Streamlit)
Open-Meteo (Wetter)  ──────┘   zweimal täglich, GitHub Actions
```

| Datei | Zweck |
|---|---|
| `sources.py` | Lädt Preise und Wetterprognosen |
| `model.py` | Features, LightGBM-Modell, Backtest |
| `pipeline.py` | Täglicher Job |
| `db.py` | PostgreSQL-Tabellen und Abfragen |
| `app.py` | Streamlit-App |
| `tests/` | Tests, bei jedem Push gegen eine echte PostgreSQL-Datenbank |

## Ein ehrlicher Test

Die Auktion für Tag D endet an Tag D-1 um 12:00 Uhr. Das Modell nutzt nur, was vorher bekannt ist:

- **Preise** bis Tag D-1. Diese wurden bereits an Tag D-2 festgelegt.
- **Wetter**, wie es 48 Stunden im Voraus *vorhergesagt* wurde, nicht wie es tatsächlich war.
- **Live-Prognosen** müssen vor 12:00 Uhr gespeichert werden und werden nie überschrieben. Spätere werden als `late` markiert und nicht gezählt.
- **Backtest:** Jeder Monat wird von einem Modell vorhergesagt, das nur mit früheren Monaten trainiert wurde.

Ein Test ändert alle Preise des Prognosetags und prüft, dass die Features gleich bleiben.

## Designentscheidungen

- Das Modell minimiert den absoluten Fehler, weil sonst wenige Extrempreise das Training dominieren würden.
- Es wird bei jedem Lauf neu trainiert. Das dauert Sekunden, daher muss keine Modelldatei gespeichert werden.
- Wind und Sonne sind wichtig, weil viel erneuerbarer Strom teure Kraftwerke aus dem Markt drängt.

## Grenzen

- Gaspreise, Kraftwerksausfälle und der Handel mit Nachbarländern sind nicht enthalten.
- Seltene Preisspitzen werden unterschätzt.
- Der Börsenpreis ist nur ein Teil der Stromrechnung. Netzentgelte, Steuern und Anbieterkosten kommen hinzu.

## Ausführen

Benötigt Python 3.13 und eine PostgreSQL-Datenbank.

```bash
pip install -r requirements-dev.txt
export DATABASE_URL="postgresql://..."
python pipeline.py
streamlit run app.py
```

## Daten

- Preise: Bundesnetzagentur | SMARD.de, CC BY 4.0
- Wetter: Open-Meteo.com, CC BY 4.0, kostenlos für nicht-kommerzielle Nutzung

**Autor:** Dhruv Galani, TU Chemnitz
