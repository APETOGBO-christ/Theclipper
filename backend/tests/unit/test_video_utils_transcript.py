from types import SimpleNamespace

from src.video_utils import format_transcript_for_analysis


def _word(text: str, start: int, end: int):
    return SimpleNamespace(text=text, start=start, end=end)


def test_format_transcript_for_analysis_splits_oversized_utterance_into_smaller_spans():
    words = [
        _word("Pourquoi", 0, 800),
        _word("personne", 800, 1400),
        _word("ne", 1400, 1600),
        _word("parle", 1600, 2200),
        _word("de", 2200, 2400),
        _word("cette", 2400, 3000),
        _word("erreur", 3000, 3600),
        _word("critique", 3600, 4300),
        _word("?", 4300, 4500),
        _word("Parce", 4500, 5200),
        _word("que", 5200, 5500),
        _word("le", 5500, 5700),
        _word("vrai", 5700, 6200),
        _word("problème", 6200, 7000),
        _word("arrive", 7000, 7600),
        _word("plus", 7600, 8000),
        _word("tard", 8000, 8600),
        _word(".", 8600, 8800),
        _word("Et", 8800, 9200),
        _word("c'est", 9200, 9800),
        _word("là", 9800, 10200),
        _word("que", 10200, 10500),
        _word("tout", 10500, 10900),
        _word("bascule", 10900, 11600),
        _word(".", 11600, 11800),
    ]
    transcript = SimpleNamespace(
        utterances=[
            SimpleNamespace(
                start=0,
                end=11800,
                text=" ".join(word.text for word in words),
                words=words,
                speaker=None,
            )
        ],
        words=words,
    )

    formatted = format_transcript_for_analysis(transcript)

    assert len(formatted) >= 2
    assert formatted[0].startswith("[00:00 - 00:04]")
    assert "Pourquoi personne ne parle de cette erreur critique" in formatted[0]
