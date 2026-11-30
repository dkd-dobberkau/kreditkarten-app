"""
Tests für die Zuordnung von Buchungen zu Karteninhabern (Amex-Zusatzkarten).

Die Amex-Business-Abrechnung gliedert Buchungen in Abschnitte je Karte:
"Saldo des laufenden Monats für <NAME>" + "Karten-Nr. ..." eröffnet einen
Abschnitt, dieselbe Zeile mit Betrag schließt ihn. Alle Namen hier sind
erfunden (Repo ist öffentlich).
"""

import json
import os

import pytest

from parsers.karteninhaber import (
    extrahiere_karteninhaber,
    normalisiere_name,
    ordne_karteninhaber_zu,
)

BEISPIEL_TEXT = """
Angefertigt für                                     Ihre Karten-Nr.        Datum
HERRN MAX MUSTERMANN                                xxxx-xxxxxx-11111      23.11.26

27.10      27.10      ZAHLUNG/ÜBERWEISUNG ERHALTEN BESTEN DANK            1.234,56
Karten-Nr. xxxx-xxxxxx-11111                                              GUTSCHRIFT

Saldo des laufenden Monats für HERRN MAX MUSTERMANN
Karten-Nr. xxxx-xxxxxx-11111

24.10      24.10      SOFTWARE ABO        BERLIN                             69,75
26.10      26.10      CLOUD DIENST        SAN FRANCISCO     212.00          193,36
                                                            US Dollars
                      Referenzwechselkurs 1.1183 + Entgelt in EUR 3,79

Angefertigt für                                     Ihre Karten-Nr.        Datum
HERRN MAX MUSTERMANN                                xxxx-xxxxxx-11111      23.11.26

18.11      18.11      WERKSTATT          FRANKFURT                         1.162,99
Saldo des laufenden Monats für HERRN MAX MUSTERMANN                          1.425,10

Saldo des laufenden Monats für FRAU ERIKA BEISPIEL
Karten-Nr. xxxx-xxxxxx-22222

03.11      03.11      HOTEL KETTE        MÜNCHEN                            66,80
03.11      03.11      BAHN TICKET        BERLIN                            123,98
Saldo des laufenden Monats für FRAU ERIKA BEISPIEL                           190,78
"""


def test_normalisiere_name_entfernt_anrede():
    assert normalisiere_name('HERRN MAX MUSTERMANN') == 'Max Mustermann'
    assert normalisiere_name('FRAU ERIKA BEISPIEL') == 'Erika Beispiel'
    assert normalisiere_name('  HERR JOHN DOE ') == 'John Doe'


def test_extrahiere_ordnet_buchungen_den_abschnitten_zu():
    eintraege = extrahiere_karteninhaber(BEISPIEL_TEXT)

    assert [(e['datum'], e['betrag'], e['inhaber']) for e in eintraege] == [
        ('24.10', 69.75, 'Max Mustermann'),
        ('26.10', 193.36, 'Max Mustermann'),
        ('18.11', 1162.99, 'Max Mustermann'),
        ('03.11', 66.80, 'Erika Beispiel'),
        ('03.11', 123.98, 'Erika Beispiel'),
    ]
    assert eintraege[3]['karten_nr'] == '22222'


def test_extrahiere_ignoriert_zeilen_ausserhalb_eines_abschnitts():
    eintraege = extrahiere_karteninhaber(BEISPIEL_TEXT)
    # Die Zahlung vor dem ersten Abschnitt gehört zu keinem Karteninhaber
    assert all(e['datum'] != '27.10' for e in eintraege)


def test_extrahiere_ohne_abschnitte_liefert_leere_liste():
    assert extrahiere_karteninhaber('Kein Amex-Text\n01.01 01.01 FOO 1,00') == []


def test_ordne_zu_ueber_datum_und_betrag():
    eintraege = extrahiere_karteninhaber(BEISPIEL_TEXT)
    transaktionen = [
        {'id': 1, 'datum': '2026-10-24', 'betrag': 69.75},
        {'id': 2, 'datum': '2026-11-03', 'betrag': 123.98},
        {'id': 3, 'datum': '2026-11-03', 'betrag': 66.80},
        {'id': 4, 'datum': '2026-11-05', 'betrag': 9.99},  # nicht im Text
        {'id': 5, 'datum': '2026-11-18', 'betrag': 1162.99},
    ]

    zuordnung = ordne_karteninhaber_zu(transaktionen, eintraege)

    assert zuordnung == {
        1: 'Max Mustermann',
        2: 'Erika Beispiel',
        3: 'Erika Beispiel',
        5: 'Max Mustermann',
    }


def test_ordne_zu_vergibt_jeden_eintrag_nur_einmal():
    eintraege = [
        {'datum': '06.11', 'betrag': 1666.0, 'inhaber': 'Max Mustermann', 'karten_nr': '11111'},
        {'datum': '06.11', 'betrag': 1666.0, 'inhaber': 'Erika Beispiel', 'karten_nr': '22222'},
    ]
    transaktionen = [
        {'id': 10, 'datum': '2026-11-06', 'betrag': 1666.0},
        {'id': 11, 'datum': '2026-11-06', 'betrag': 1666.0},
    ]

    zuordnung = ordne_karteninhaber_zu(transaktionen, eintraege)

    assert sorted(zuordnung.values()) == ['Erika Beispiel', 'Max Mustermann']


def test_ordne_zu_behandelt_gutschriften_ueber_absolutbetrag():
    eintraege = [{'datum': '10.11', 'betrag': 25.0, 'inhaber': 'Max Mustermann', 'karten_nr': '11111'}]
    transaktionen = [{'id': 7, 'datum': '2026-11-10', 'betrag': -25.0}]

    assert ordne_karteninhaber_zu(transaktionen, eintraege) == {7: 'Max Mustermann'}


def test_ordne_zu_toleriert_datumsabweichung_bei_gleichem_betrag():
    # KI-Extraktion hat das Datum um einen Tag verschoben erfasst
    eintraege = [
        {'datum': '02.10', 'betrag': 2.87, 'inhaber': 'Max Mustermann', 'karten_nr': '11111'},
        {'datum': '20.10', 'betrag': 9.99, 'inhaber': 'Erika Beispiel', 'karten_nr': '22222'},
    ]
    transaktionen = [
        {'id': 1, 'datum': '2026-10-01', 'betrag': 2.87},
        {'id': 2, 'datum': '2026-10-01', 'betrag': 9.99},  # 19 Tage daneben: keine Zuordnung
    ]

    assert ordne_karteninhaber_zu(transaktionen, eintraege) == {1: 'Max Mustermann'}


def test_ordne_zu_bevorzugt_exakten_treffer_vor_toleranz():
    eintraege = [
        {'datum': '02.10', 'betrag': 15.0, 'inhaber': 'Erika Beispiel', 'karten_nr': '22222'},
        {'datum': '01.10', 'betrag': 15.0, 'inhaber': 'Max Mustermann', 'karten_nr': '11111'},
    ]
    transaktionen = [
        {'id': 1, 'datum': '2026-10-01', 'betrag': 15.0},
        {'id': 2, 'datum': '2026-10-02', 'betrag': 15.0},
    ]

    assert ordne_karteninhaber_zu(transaktionen, eintraege) == {
        1: 'Max Mustermann',
        2: 'Erika Beispiel',
    }


# --- API ---------------------------------------------------------------------

@pytest.fixture
def abrechnung_mit_zusatzkarte(app, sample_abrechnung):
    """Zwei Buchungen (Haupt- und Zusatzkarte) mit je einem Beleg, PDF hinterlegt."""
    import app as app_module

    conn = app_module.get_db()
    pdf_pfad = os.path.join(app_module.IMPORTS_DIR, 'archiv', 'abrechnung.pdf')
    with open(pdf_pfad, 'wb') as datei:
        datei.write(b'%PDF-1.4 Testabrechnung')
    conn.execute('UPDATE abrechnungen SET datei_pfad = ? WHERE id = ?',
                 (pdf_pfad, sample_abrechnung))

    ids = {}
    for position, (datum, betrag, name) in enumerate([
        ('2026-11-03', 66.80, 'hotel'),
        ('2026-10-24', 69.75, 'software'),
    ], start=1):
        conn.execute('''
            INSERT INTO transaktionen (abrechnung_id, position, datum, beschreibung,
                                       betrag, betrag_eur, waehrung, status)
            VALUES (?, ?, ?, ?, ?, ?, 'EUR', 'zugeordnet')
        ''', (sample_abrechnung, position, datum, name.upper(), betrag, betrag))
        t_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.execute('''
            INSERT INTO belege (transaktion_id, datei_name, datei_pfad, file_hash, extrahierte_daten)
            VALUES (?, ?, ?, ?, ?)
        ''', (t_id, f'{name}.pdf', f'/tmp/{name}.pdf', f'hash-{name}',
              json.dumps({'betrag': betrag, 'waehrung': 'EUR'})))
        ids[name] = t_id

    conn.commit()
    conn.close()
    return {'abrechnung_id': sample_abrechnung, **ids}


@pytest.fixture
def fake_pdf_text(monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, 'pdf_text', lambda pfad: BEISPIEL_TEXT)


def test_nachtragen_setzt_karteninhaber(client, abrechnung_mit_zusatzkarte, fake_pdf_text):
    resp = client.post('/api/abrechnungen/karteninhaber-nachtragen')
    assert resp.status_code == 200
    assert resp.get_json()['zugeordnet'] == 2

    transaktionen = client.get(
        f"/api/transaktionen?abrechnung_id={abrechnung_mit_zusatzkarte['abrechnung_id']}"
    ).get_json()
    inhaber = {t['id']: t['karteninhaber'] for t in transaktionen}
    assert inhaber[abrechnung_mit_zusatzkarte['hotel']] == 'Erika Beispiel'
    assert inhaber[abrechnung_mit_zusatzkarte['software']] == 'Max Mustermann'


def test_karteninhaber_liste(client, abrechnung_mit_zusatzkarte, fake_pdf_text):
    client.post('/api/abrechnungen/karteninhaber-nachtragen')

    resp = client.get('/api/karteninhaber')

    assert resp.get_json() == ['Erika Beispiel', 'Max Mustermann']


def test_belege_filter_nach_karteninhaber(client, abrechnung_mit_zusatzkarte, fake_pdf_text):
    client.post('/api/abrechnungen/karteninhaber-nachtragen')

    daten = client.get('/api/belege?karteninhaber=Erika%20Beispiel').get_json()

    assert daten['total'] == 1
    assert daten['belege'][0]['transaktion_id'] == abrechnung_mit_zusatzkarte['hotel']
    assert daten['belege'][0]['karteninhaber'] == 'Erika Beispiel'
