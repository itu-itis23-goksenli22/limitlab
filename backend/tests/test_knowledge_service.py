"""Bilgi tabanı testleri — sözleşmedeki cevapların bulunması ve doldurulması."""

import pytest

from app.config import get_settings
from app.services import knowledge_service
from app.services.user_profile import get_profile


@pytest.fixture
def settings():
    return get_settings()


def test_every_entry_answers_the_question_it_claims():
    """Her kaydın kendi sorusu, kendi cevabını bulmalı.

    Kayıt eklerken en kolay hata kökleri eksik yazmak: cevap dosyada durur ama
    hiçbir cümle ona ulaşmaz.
    """
    for entry in knowledge_service.ENTRIES:
        bulunan = knowledge_service.lookup(entry.soru)
        assert bulunan is not None, f"'{entry.id}' kendi sorusuyla bulunamıyor"


def test_placeholders_are_all_known(settings):
    """Sözleşmeye tanımsız yer tutucu girerse test söylesin, kullanıcı değil."""
    profile = get_profile("genis")
    for entry in knowledge_service.ENTRIES:
        metin = knowledge_service.render(entry, profile, settings)
        assert "{" not in metin, f"'{entry.id}' doldurulmamış yer tutucu içeriyor"


def test_answers_follow_the_profile(settings):
    """Rakamlar metne elle yazılmaz; persona değişince cevap da değişir."""
    entry = knowledge_service.lookup("nefes payı nedir")
    assert entry is not None

    genis = knowledge_service.render(entry, get_profile("genis"), settings)
    dar = knowledge_service.render(entry, get_profile("dar"), settings)

    assert "75.000 TL" in genis
    assert "75.000 TL" not in dar


def test_the_more_specific_root_wins():
    """"hazır limit nedir" ile "hazır limitle ön onaylının farkı" ayrı cevaplar."""
    assert knowledge_service.lookup("hazır limit nedir").id == "hazir_limit_nedir"
    assert (
        knowledge_service.lookup("hazır limitle ön onaylı limit farkı nedir").id
        == "hazir_limit_vs_on_onayli"
    )


def test_grouped_roots_match_when_the_user_interrupts_with_numbers():
    """Kullanıcı araya kendi rakamlarını sıkıştırdığında bitişik kalıp tutmuyor.

    "O kalan 50000i nasıl kullanabiliyorum 300000deki" — grup kök ("kalan" +
    "nasil kullan") tam olarak bunun için var.
    """
    entry = knowledge_service.lookup("O kalan 50000i nasıl kullanabiliyorum 300000deki")

    assert entry is not None
    assert entry.id == "toplam_vs_kullanilabilir_limit"


@pytest.mark.parametrize(
    "text",
    ["bugün hava nasıl", "beşiktaş kaç kaç kazandı", "", "   "],
)
def test_unrelated_text_has_no_answer(text: str):
    """Eşleşmeme normaldir: bilgi tabanı kapsamı genişletir, daraltmaz."""
    assert knowledge_service.lookup(text) is None


def test_percent_formatting_reads_like_turkish():
    """0.5 -> "50", 0.255 -> "25,5" — metinde "%50" yazılacak."""
    assert knowledge_service._percent(0.5) == "50"
    assert knowledge_service._percent(0.255) == "25,5"
