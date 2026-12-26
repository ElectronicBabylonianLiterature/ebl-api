from ebl.common.query.query_collation import CollatedFieldQuery

MONGO_LETTER = r"\p{L}"
PYTHON_LETTER = r"[^\W\d_]"


def _is_quoted(text: str) -> bool:
    return len(text) > 2 and text.startswith('"') and text.endswith('"')


def word_pattern(word: str) -> str:
    """Prefix of a lemma or form; the whole of it for a word in quotation marks."""
    query = CollatedFieldQuery(word, "word")
    return rf"^{query.value}$" if _is_quoted(word.strip()) else rf"^{query.value}"


def root_pattern(root: str) -> str:
    return rf"^{CollatedFieldQuery(root, 'root').value}$"


def meaning_words(meaning: str, letter: str) -> str:
    """The searched words, with * for any number of letters."""
    text = meaning.strip()
    quote = '"' if _is_quoted(text) else ""
    return rf"{letter}*".join(
        CollatedFieldQuery(f"{quote}{part}{quote}", "meaning").value if part else ""
        for part in text.strip('"').split("*")
    )


def meaning_pattern(meaning: str, letter: str) -> str:
    return rf"(?<!{letter}){meaning_words(meaning, letter)}(?!{letter})"


def regex_options(text: str) -> str:
    return "" if _is_quoted(text.strip()) else "i"
