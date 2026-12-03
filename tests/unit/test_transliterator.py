from clipforge.transliterator import transliterate_devanagari_to_hinglish


def test_preserves_ascii_english_and_punctuation():
    text = "Hello world 123, AI tool is fast!"
    assert transliterate_devanagari_to_hinglish(text) == text


def test_transliterates_hindi_devanagari_to_readable_hinglish():
    result = transliterate_devanagari_to_hinglish("नमस्ते दोस्तों")
    lower = result.lower()
    assert "namaste" in lower
    assert "dost" in lower
    # Should not contain Devanagari characters or ugly ITRANS markers like ~ or ^
    assert not any("\u0900" <= ch <= "\u097f" for ch in result)
    assert "~" not in result
    assert "^" not in result


def test_handles_mixed_hinglish_sentence():
    result = transliterate_devanagari_to_hinglish("यह Python script बहुत fast है")
    assert "Python" in result
    assert "script" in result
    assert "fast" in result
    assert not any("\u0900" <= ch <= "\u097f" for ch in result)


def test_empty_and_whitespace_input():
    assert transliterate_devanagari_to_hinglish("") == ""
    assert transliterate_devanagari_to_hinglish("   ") == ""


def test_handles_chandrabindu_nukta_and_trailing_schwa_for_natural_hinglish():
    s1 = transliterate_devanagari_to_hinglish("मैं घर जा रहा हूँ")
    assert ".n" not in s1
    assert "hun" in s1.lower()
    assert "ghar" in s1.lower().split()

    s2 = transliterate_devanagari_to_hinglish("लड़का सड़क पर दौड़ रहा है")
    assert "." not in s2
    assert "sadak" in s2.lower()

    s3 = transliterate_devanagari_to_hinglish("आज हम बात करेंगे")
    assert s3.lower() == "aaj ham baat karenge"
