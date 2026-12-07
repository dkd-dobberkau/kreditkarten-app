"""Tests für mehrseitige Belege.

Amazon legt bei Bestellungen mit mehreren Verkäufern je eine Rechnung pro
Verkäufer in dasselbe PDF. Die Kreditkarte wird mit der Summe belastet. Die
Extraktion muss deshalb alle Seiten an die KI geben, nicht nur die erste.
"""

from types import SimpleNamespace

import pytest
from PIL import Image

from parsers import beleg_parser


@pytest.fixture
def zweiseitiges_pdf(monkeypatch, tmp_path):
    pfad = tmp_path / 'invoice.pdf'
    pfad.write_bytes(b'%PDF-1.4 Zwei Rechnungen')
    seiten = [Image.new('RGB', (10, 10), 'white'), Image.new('RGB', (10, 10), 'black')]

    monkeypatch.setattr(beleg_parser, 'PDF_SUPPORT', True)
    monkeypatch.setattr(beleg_parser, 'OCR_AVAILABLE', False)
    monkeypatch.setattr(beleg_parser, 'AI_AVAILABLE', True)
    monkeypatch.setattr(beleg_parser, 'pdf_to_images', lambda _pfad: seiten)
    monkeypatch.setattr(beleg_parser, 'validate_file_path', lambda pfad, _ext: pfad)
    return str(pfad)


def test_alle_pdf_seiten_gehen_an_die_ki(monkeypatch, zweiseitiges_pdf):
    aufrufe = []

    def ki_attrappe(**kwargs):
        aufrufe.append(kwargs)
        return {'haendler': 'Amazon', 'betrag': 19.49}

    monkeypatch.setattr(beleg_parser, 'extract_with_ai', ki_attrappe)

    ergebnis = beleg_parser.extract_beleg_data(zweiseitiges_pdf)

    assert len(aufrufe[0]['image_base64']) == 2
    assert ergebnis['betrag'] == 19.49


def test_ki_anfrage_enthaelt_ein_bild_pro_seite(monkeypatch):
    gesendet = {}

    def create(**kwargs):
        gesendet.update(kwargs)
        return SimpleNamespace(content=[SimpleNamespace(text='{"betrag": 19.49}')])

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    monkeypatch.setattr(beleg_parser, 'AI_AVAILABLE', True)
    monkeypatch.setattr(beleg_parser, 'get_anthropic_client', lambda: client)

    beleg_parser.extract_with_ai(image_base64=['seite1', 'seite2'], media_type='image/png')

    inhalt = gesendet['messages'][0]['content']
    bilder = [block['source']['data'] for block in inhalt if block['type'] == 'image']
    assert bilder == ['seite1', 'seite2']
