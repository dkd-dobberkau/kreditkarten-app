"""Tests für fehlgeschlagene KI-Extraktion.

Scheitert die KI-Extraktion (z.B. abgekündigtes Modell, API-Ausfall), darf kein
leerer Beleg gespeichert werden. Sonst überspringt der nächste Ordner-Scan die
Datei wegen ihres Hashes, und der Beleg bleibt dauerhaft ohne Daten.
"""

import io
import json
import os

import pytest

import parsers
from parsers import beleg_parser
from parsers.beleg_parser import BelegExtraktionFehler


def _scheiternde_extraktion(filepath):
    raise BelegExtraktionFehler('Modell nicht gefunden')


@pytest.fixture
def extraktion_scheitert(monkeypatch):
    monkeypatch.setattr(parsers, 'extract_beleg_data', _scheiternde_extraktion)


def _anzahl_belege():
    import app as app_module
    conn = app_module.get_db()
    anzahl = conn.execute('SELECT COUNT(*) FROM belege').fetchone()[0]
    conn.close()
    return anzahl


def test_extract_with_ai_wirft_bei_api_fehler(monkeypatch):
    monkeypatch.setattr(beleg_parser, 'AI_AVAILABLE', True)

    def kaputter_client():
        raise RuntimeError('404 model not found')

    monkeypatch.setattr(beleg_parser, 'get_anthropic_client', kaputter_client)

    with pytest.raises(BelegExtraktionFehler):
        beleg_parser.extract_with_ai(ocr_text='Rechnung 12,00 EUR')


def test_scan_speichert_keinen_leeren_beleg(client, extraktion_scheitert):
    import app as app_module
    pfad = os.path.join(app_module.BELEGE_DIR, 'inbox', 'rechnung.pdf')
    with open(pfad, 'wb') as datei:
        datei.write(b'%PDF-1.4 Testbeleg')

    response = client.post('/api/belege/scan-folder')

    assert response.status_code == 200
    daten = response.get_json()
    assert daten['neue_belege'] == 0
    assert daten['fehler'] == 1
    assert daten['errors'][0]['datei'] == 'rechnung.pdf'
    assert _anzahl_belege() == 0


def test_upload_speichert_keinen_leeren_beleg(client, extraktion_scheitert):
    import app as app_module

    response = client.post(
        '/api/belege/upload',
        data={'file': (io.BytesIO(b'%PDF-1.4 Upload'), 'upload.pdf')},
        content_type='multipart/form-data',
    )

    assert response.status_code == 502
    assert 'error' in response.get_json()
    assert _anzahl_belege() == 0
    assert not os.path.exists(os.path.join(app_module.BELEGE_DIR, 'inbox', 'upload.pdf'))


def test_re_extract_behaelt_alte_daten(client, extraktion_scheitert):
    import app as app_module
    pfad = os.path.join(app_module.BELEGE_DIR, 'inbox', 'alt.pdf')
    with open(pfad, 'wb') as datei:
        datei.write(b'%PDF-1.4 Alt')
    alte_daten = {'haendler': 'Testhändler', 'betrag': 12.0}

    conn = app_module.get_db()
    beleg_id = conn.execute(
        'INSERT INTO belege (datei_name, datei_pfad, file_hash, extrahierte_daten) VALUES (?, ?, ?, ?)',
        ('alt.pdf', pfad, 'hash-alt', json.dumps(alte_daten)),
    ).lastrowid
    conn.commit()
    conn.close()

    response = client.post('/api/belege/re-extract', json={'beleg_ids': [beleg_id]})

    assert response.status_code == 200
    ergebnis = response.get_json()['results'][0]
    assert ergebnis['id'] == beleg_id
    assert 'error' in ergebnis

    conn = app_module.get_db()
    gespeichert = conn.execute(
        'SELECT extrahierte_daten FROM belege WHERE id = ?', (beleg_id,)
    ).fetchone()[0]
    conn.close()
    assert json.loads(gespeichert) == alte_daten
