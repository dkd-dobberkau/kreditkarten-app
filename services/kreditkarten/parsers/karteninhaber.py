"""
Karteninhaber aus Amex-Business-Abrechnungen ermitteln.

Die Amex-PDF gliedert Buchungen in Abschnitte je Karte (Haupt- und
Zusatzkarten). Ein Abschnitt beginnt mit
    "Saldo des laufenden Monats für <ANREDE NAME>"
gefolgt von "Karten-Nr. xxxx-xxxxxx-NNNNN" und endet mit derselben Zeile,
an der zusätzlich der Saldo steht. Die KI-Extraktion der Buchungen kennt diese
Gliederung nicht; deshalb wird der Karteninhaber deterministisch aus dem
Text-Layout (pdftotext -layout) gelesen und über Datum + Betrag zugeordnet.
"""

import re
import subprocess
from datetime import date

ABSCHNITT_RE = re.compile(
    r'^\s*Saldo des laufenden Monats für\s+(?P<name>.+?)(?:\s{2,}(?P<saldo>-?[\d.]+,\d{2}))?\s*$'
)
KARTEN_NR_RE = re.compile(r'^\s*Karten-Nr\.\s+\S*?(?P<nr>\d{4,5})\s*$')
# "TT.MM   TT.MM   Beschreibung ...   1.234,56" – Betrag EUR steht am Zeilenende
BUCHUNG_RE = re.compile(
    r'^\s*(?P<datum>\d{2}\.\d{2})\s+\d{2}\.\d{2}\s+.+?\s(?P<betrag>-?[\d.]+,\d{2})(?:\s*CR)?\s*$'
)
ANREDEN = {'HERRN', 'HERR', 'FRAU', 'DR.', 'DR'}


def normalisiere_name(roh):
    """'HERRN MAX MUSTERMANN' -> 'Max Mustermann'."""
    teile = [t for t in roh.strip().split() if t.upper() not in ANREDEN]
    return ' '.join(t.capitalize() for t in teile)


def _parse_betrag(text):
    return abs(float(text.replace('.', '').replace(',', '.')))


def extrahiere_karteninhaber(text):
    """
    Liest alle Buchungszeilen innerhalb von Karten-Abschnitten.

    Returns:
        Liste von dicts: {'datum': 'TT.MM', 'betrag': float, 'inhaber': str,
        'karten_nr': str|None} in Dokumentreihenfolge.
    """
    eintraege = []
    inhaber = None
    karten_nr = None

    for zeile in text.splitlines():
        abschnitt = ABSCHNITT_RE.match(zeile)
        if abschnitt:
            if abschnitt.group('saldo'):
                inhaber, karten_nr = None, None  # Abschnittsende
            else:
                inhaber, karten_nr = normalisiere_name(abschnitt.group('name')), None
            continue

        if not inhaber:
            continue

        karte = KARTEN_NR_RE.match(zeile)
        if karte:
            karten_nr = karte.group('nr')
            continue

        buchung = BUCHUNG_RE.match(zeile)
        if buchung:
            eintraege.append({
                'datum': buchung.group('datum'),
                'betrag': _parse_betrag(buchung.group('betrag')),
                'inhaber': inhaber,
                'karten_nr': karten_nr,
            })

    return eintraege


MAX_TAGE_ABWEICHUNG = 3


def _tage_abstand(tag_monat_a, tag_monat_b, jahr):
    """Abstand in Tagen zwischen zwei 'TT.MM'-Daten (Jahreswechsel berücksichtigt)."""
    try:
        a = date(jahr, int(tag_monat_a[3:5]), int(tag_monat_a[0:2]))
        b = date(jahr, int(tag_monat_b[3:5]), int(tag_monat_b[0:2]))
    except ValueError:
        return None
    abstand = abs((a - b).days)
    return min(abstand, 365 - abstand)


def ordne_karteninhaber_zu(transaktionen, eintraege):
    """
    Ordnet Transaktionen (dicts mit id, datum 'YYYY-MM-DD', betrag) über
    Tag/Monat + Absolutbetrag den extrahierten Einträgen zu. Jeder Eintrag
    wird höchstens einmal vergeben.

    Zuerst werden exakte Treffer vergeben; danach gleicher Betrag mit
    höchstens MAX_TAGE_ABWEICHUNG Tagen Abstand (die KI-Extraktion verschiebt
    Daten gelegentlich um einen Tag).

    Returns:
        dict {transaktion_id: inhaber}
    """
    offen = list(eintraege)
    zuordnung = {}
    kandidaten = []

    for t in transaktionen:
        datum = t.get('datum') or ''
        if len(datum) < 10:
            continue
        kandidaten.append((t['id'], f"{datum[8:10]}.{datum[5:7]}", int(datum[0:4]),
                           abs(t.get('betrag') or 0)))

    def vergib(passt):
        for t_id, tag_monat, jahr, betrag in kandidaten:
            if t_id in zuordnung:
                continue
            for i, e in enumerate(offen):
                if abs(e['betrag'] - betrag) < 0.01 and passt(e['datum'], tag_monat, jahr):
                    zuordnung[t_id] = e['inhaber']
                    del offen[i]
                    break

    vergib(lambda e_datum, tag_monat, jahr: e_datum == tag_monat)

    def innerhalb_toleranz(e_datum, tag_monat, jahr):
        abstand = _tage_abstand(e_datum, tag_monat, jahr)
        return abstand is not None and abstand <= MAX_TAGE_ABWEICHUNG

    vergib(innerhalb_toleranz)

    return zuordnung


def pdf_text(pdf_path):
    """Text-Layout einer PDF via pdftotext (poppler)."""
    ergebnis = subprocess.run(
        ['pdftotext', '-layout', pdf_path, '-'],
        capture_output=True, text=True, timeout=60, check=True
    )
    return ergebnis.stdout
