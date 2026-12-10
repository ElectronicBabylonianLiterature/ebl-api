from ebl.dictionary.domain.pronunciation import (
    PRONUNCIATION_ENGINE,
    pronunciation_key,
)


def test_pronunciation_key():
    assert pronunciation_key(PRONUNCIATION_ENGINE, "pa.ˈʃaː.ru") == (
        pronunciation_key(PRONUNCIATION_ENGINE, "pa.ˈʃaː.ru")
    )
    assert len(pronunciation_key(PRONUNCIATION_ENGINE, "pa.ˈʃaː.ru")) == 64


def test_pronunciation_key_depends_on_engine_and_ipa():
    keys = {
        pronunciation_key("engine", "pa.ˈʃaː.ru"),
        pronunciation_key("other engine", "pa.ˈʃaː.ru"),
        pronunciation_key("engine", "ˈʃar.ru"),
    }

    assert len(keys) == 3
