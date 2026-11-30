"""
Import: gleichzeitiger Doppel-Upload derselben Periode.

Startet ein zweiter Import, bevor der erste committet hat, greift die
file_hash-Prüfung nicht. Das INSERT scheitert dann an UNIQUE(konto_id, periode)
und darf nicht als unbehandelter 500er enden.
"""

import io


CSV_INHALT = (
    "Datum,Beschreibung,Betrag\n"
    "05.11.2025,Testhändler A,\"-12,50\"\n"
    "06.11.2025,Testhändler B,\"-7,90\"\n"
)


def test_import_gleiche_periode_liefert_409(client, sample_konto):
    import app as app_module

    # Simuliert den parallel bereits committeten ersten Import (anderer Hash)
    conn = app_module.get_db()
    conn.execute(
        "INSERT INTO abrechnungen (konto_id, periode, file_hash, status) VALUES (?, ?, ?, 'offen')",
        (sample_konto, 'November 2025', 'anderer-hash'),
    )
    conn.commit()
    vorhandene_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
    conn.close()

    response = client.post('/api/abrechnungen/import', data={
        'file': (io.BytesIO(CSV_INHALT.encode('utf-8')), 'test.csv'),
        'konto_id': str(sample_konto),
        'periode': 'November 2025',
    }, content_type='multipart/form-data')

    assert response.status_code == 409
    daten = response.get_json()
    assert daten['id'] == vorhandene_id
    assert 'bereits importiert' in daten['error']

    # Keine verwaisten Transaktionen
    conn = app_module.get_db()
    anzahl = conn.execute('SELECT COUNT(*) FROM transaktionen').fetchone()[0]
    conn.close()
    assert anzahl == 0
