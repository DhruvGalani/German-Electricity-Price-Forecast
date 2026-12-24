"""Streamlit app: tomorrow's electricity price, the best time to use power, and the track record."""
import os

import altair as alt
import pandas as pd
import streamlit as st

import db
from model import TZ, cheapest_window, mean_absolute_error

# Colors that are readable in light and dark mode
MODEL, ACTUAL, BASELINE = "#0d9488", "#8b5cf6", "#d97706"

st.set_page_config(page_title="German Electricity Price Forecast", page_icon="⚡", layout="wide")


# The language comes from the buttons at the top, or from the link: ?lang=de
if "lang" not in st.session_state:
    st.session_state["lang"] = "de" if st.query_params.get("lang") == "de" else "en"
lang = st.radio("Language / Sprache", ["en", "de"], key="lang", horizontal=True,
                format_func={"en": "English", "de": "Deutsch"}.get, label_visibility="collapsed")
st.query_params["lang"] = lang


def t(english: str, german: str) -> str:
    return german if lang == "de" else english


def num(value: float, spec: str = ",.0f") -> str:
    """Format a number, with German separators if needed (1,234.5 -> 1.234,5)."""
    text = f"{value:{spec}}"
    if lang == "de":
        text = text.translate(str.maketrans(",.", ".,")).replace("%", " %")
    return text


DAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
          "Oktober", "November", "Dezember"]


def date(day) -> str:
    return t(f"{day:%d %B %Y}", f"{day.day}. {MONTHS[day.month - 1]} {day.year}")


@st.cache_data(ttl=900, show_spinner=False)
def load_forecasts() -> pd.DataFrame:
    url = os.environ.get("DATABASE_URL") or st.secrets["DATABASE_URL"]
    with db.connect(url.strip()) as conn:
        data = db.load(conn, """
            SELECT f.ts, f.kind, f.forecast, f.yesterday, f.last_week, p.price
            FROM forecasts f LEFT JOIN prices p USING (ts)""")
    data.index = data.index.tz_convert(TZ)
    return data


def lines(data: pd.DataFrame, columns: dict, title: str, x_format: str, height=340):
    """Line chart in German local time. `columns` maps column -> (label, color)."""
    long = data[list(columns)].rename(columns={k: v[0] for k, v in columns.items()})
    long.index = long.index.tz_localize(None)
    long = long.rename_axis("time").reset_index().melt("time", var_name="line").dropna()
    long["clock"] = long["time"].dt.strftime(x_format)
    # utc on both sides keeps German clock time for visitors in any time zone
    long["time"] = long["time"].dt.tz_localize("UTC")
    return alt.Chart(long).mark_line(strokeWidth=2.5, interpolate="monotone").encode(
        x=alt.X("time:T", title=None, scale=alt.Scale(type="utc"), axis=alt.Axis(format=x_format)),
        y=alt.Y("value:Q", title=title),
        color=alt.Color("line:N", title=None, legend=alt.Legend(orient="top"),
                        scale=alt.Scale(domain=[v[0] for v in columns.values()],
                                        range=[v[1] for v in columns.values()])),
        tooltip=[alt.Tooltip("clock:N", title=t("Time", "Zeit")), alt.Tooltip("line:N", title=t("Line", "Linie")),
                 alt.Tooltip("value:Q", format=".1f", title=title)],
    ).properties(height=height)


st.title(t("German Electricity Price Forecast", "Strompreisprognose für Deutschland"))
st.write(t("Every morning, a model forecasts tomorrow's hourly power prices for Germany "
           "before the exchange publishes them. This page shows the forecast and how good it was.",
           "Jeden Morgen sagt ein Modell die stündlichen Strompreise für morgen voraus, bevor die Börse "
           "sie veröffentlicht. Diese Seite zeigt die Prognose und wie gut sie war."))

with st.spinner(t("Loading prices", "Preise werden geladen")):
    data = load_forecasts()
if data.empty:
    st.info(t("No forecast yet. The first daily run has not finished.",
              "Noch keine Prognose. Der erste tägliche Lauf ist noch nicht fertig."))
    st.stop()

day = data.index[-1].date()
current = data[data.index.date == day]
published = current["price"].notna().all()
if day < pd.Timestamp.now(tz=TZ).date():
    st.warning(t(f"The daily update is late. The latest forecast is for {date(day)}.",
                 f"Das tägliche Update ist verspätet. Die letzte Prognose gilt für den {date(day)}."))

tab_day, tab_appliance, tab_record = st.tabs([
    t("Hourly prices", "Stundenpreise"), t("Best time to use power", "Beste Zeit für Stromverbrauch"),
    t("Track record", "Genauigkeit")])

with tab_day:
    st.subheader(f"{t(f'{day:%A}', DAYS[day.weekday()])}, {date(day)}")
    shown = current["price"] if published else current["forecast"]
    average = (t("Average official price", "Offizieller Durchschnittspreis") if published
               else t("Average forecast", "Prognose im Durchschnitt"))
    a, b, c = st.columns(3)
    a.metric(average, f"{num(shown.mean())} €/MWh")
    b.metric(f"{t('Cheapest hour', 'Günstigste Stunde')}, {shown.idxmin():%H:%M}", f"{num(shown.min())} €/MWh")
    c.metric(f"{t('Most expensive hour', 'Teuerste Stunde')}, {shown.idxmax():%H:%M}", f"{num(shown.max())} €/MWh")
    columns = {"forecast": (t("Forecast", "Prognose"), MODEL)}
    if published:
        columns["price"] = (t("Official price", "Offizieller Preis"), ACTUAL)
    if current["yesterday"].notna().any():
        columns["yesterday"] = (t("Day before", "Vortag"), BASELINE)
    st.altair_chart(lines(current, columns, "€/MWh", "%H:%M"), width="stretch")
    st.caption(t("10 €/MWh = 1 cent/kWh. Exchange price without grid fees, taxes and supplier costs.",
                 "10 €/MWh = 1 Cent/kWh. Börsenpreis ohne Netzentgelte, Steuern und Kosten des Anbieters."))
    if not published:
        st.caption(t("Official prices usually come out in the early afternoon.",
                     "Die offiziellen Preise erscheinen meist am frühen Nachmittag."))

with tab_appliance:
    st.write(t("With a dynamic tariff, it pays to run the washing machine, dishwasher or car charger "
               "in cheap hours.",
               "Mit einem dynamischen Tarif lohnt es sich, Waschmaschine, Spülmaschine oder Wallbox "
               "in günstigen Stunden zu nutzen."))
    a, b, c = st.columns(3)
    length = a.slider(t("Running time (hours)", "Laufzeit (Stunden)"), 1, 6, 2, key="length")
    energy = b.number_input(t("Energy used (kWh)", "Verbrauch (kWh)"), 0.1, 100.0, 1.0, 0.5, key="energy")
    first, last = c.slider(t("Allowed time of day", "Erlaubte Tageszeit"), 0, 24, (6, 22),
                           format="%d:00", key="allowed")
    source = current["price"] if published else current["forecast"]
    allowed = source[(source.index.hour >= first) & (source.index.hour < last)]
    if len(allowed) < length:
        st.warning(t("The allowed time is shorter than the running time.",
                     "Die erlaubte Zeit ist kürzer als die Laufzeit."))
    else:
        start, best = cheapest_window(allowed, length)
        worst = -cheapest_window(-allowed, length)[1]
        end = start + pd.Timedelta(hours=length)
        a, b, c = st.columns(3)
        a.metric(t(f"Best time on {day:%d %B}", f"Beste Zeit am {day.day}. {MONTHS[day.month - 1]}"),
                 t(f"{start:%H:%M} to {end:%H:%M}", f"{start:%H:%M} bis {end:%H:%M}"))
        b.metric(t("Price in that time", "Preis in dieser Zeit"), f"{num(best / 10, '.1f')} ct/kWh")
        c.metric(t("Saved vs. the worst time", "Ersparnis zur teuersten Zeit"),
                 f"{num((worst - best) / 1000 * energy, '.2f')} €")
        basis = (t("Based on official prices.", "Grundlage: offizielle Preise.") if published
                 else t("Based on the forecast.", "Grundlage: Prognose."))
        st.caption(basis + t(" Exchange price only. Without a dynamic tariff, your price is the same all day.",
                             " Nur Börsenpreis. Ohne dynamischen Tarif ist der Preis den ganzen Tag gleich."))

with tab_record:
    done = data.dropna(subset=["price", "yesterday", "last_week"])
    live, test = done[done["kind"] == "live"], done[done["kind"] == "backtest"]

    def summary(rows):
        error = {c: mean_absolute_error(rows["price"], rows[c]) for c in ("forecast", "yesterday", "last_week")}
        a, b, c = st.columns(3)
        a.metric(t("Model error", "Fehler des Modells"), f"{num(error['forecast'], '.1f')} €/MWh",
                 num(error["forecast"] / error["yesterday"] - 1, "+.0%")
                 + t(" vs. yesterday's price", " zum Vortagespreis"),
                 delta_color="inverse")
        b.metric(t("Error of 'same as yesterday'", "Fehler von „wie gestern“"), f"{num(error['yesterday'], '.1f')} €/MWh")
        c.metric(t("Error of 'same as last week'", "Fehler von „wie letzte Woche“"), f"{num(error['last_week'], '.1f')} €/MWh")

    def daily_error(rows):
        errors = pd.DataFrame({c: (rows["price"] - rows[c]).abs() for c in ("forecast", "yesterday")})
        errors = errors.groupby(errors.index.tz_localize(None).normalize()).mean()
        errors.index = errors.index.tz_localize(TZ)
        return errors

    st.write(t("Error = average distance between forecast and official price. Lower is better.",
               "Fehler = durchschnittlicher Abstand zwischen Prognose und offiziellem Preis. Weniger ist besser."))
    st.subheader(t("Live forecasts", "Live-Prognosen"))
    days = live.index.normalize().nunique()
    if days == 0:
        st.info(t("The first live result appears once a forecast made before 12:00 can be compared "
                  "with the official price.",
                  "Das erste Live-Ergebnis erscheint, sobald eine vor 12:00 Uhr erstellte Prognose mit dem "
                  "offiziellen Preis verglichen werden kann."))
    else:
        st.caption(t(f"Days so far: {days}. Saved before the auction closed at 12:00 and never changed afterwards.",
                     f"Tage bisher: {days}. Vor Auktionsschluss um 12:00 Uhr gespeichert und danach nie geändert."))
        summary(live)
        if days > 1:
            st.altair_chart(lines(daily_error(live), {"forecast": (t("Model", "Modell"), MODEL),
                            "yesterday": (t("Same as yesterday", "Wie gestern"), BASELINE)}, t("Error in €/MWh", "Fehler in €/MWh"), t("%d %b", "%d.%m.")),
                            width="stretch")
    if len(test):
        st.subheader("Backtest")
        st.caption(t(f"{date(test.index[0])} to {date(test.index[-1])}. "
                     "Each month was forecast by a model trained only on earlier data.",
                     f"{date(test.index[0])} bis {date(test.index[-1])}. Jeder Monat wurde von einem Modell "
                     "vorhergesagt, das nur frühere Daten kannte."))
        summary(test)
        st.altair_chart(lines(daily_error(test).rolling(7, min_periods=1).mean(),
                        {"forecast": (t("Model", "Modell"), MODEL), "yesterday": (t("Same as yesterday", "Wie gestern"), BASELINE)},
                        t("7-day average error in €/MWh", "Fehler in €/MWh, 7-Tage-Mittel"), t("%d %b", "%d.%m.")), width="stretch")

st.divider()
st.caption(t("Built by", "Erstellt von") + " Dhruv Galani · " + t("Prices", "Preise")
           + ": [Bundesnetzagentur | SMARD.de](https://www.smard.de) (CC BY 4.0) · " + t("Weather", "Wetter")
           + ": [Open-Meteo.com](https://open-meteo.com) (CC BY 4.0)")
