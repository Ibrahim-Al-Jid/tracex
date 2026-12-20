"""The language vocabulary the ingestion side asks for, re-exported from where it is read.

``catalog/languages.json`` is one file with two readers: the inventory and the scan plan ask it what language a file
is and whether that language is analysed as source, and the model scope asks it which languages a request may contain.
It is read in :mod:`tracex.deterministic.vocabulary` because the registry has to read it too - a check record declares
the languages it reads, and a token the vocabulary does not name is refused there (detection catalogue, step 0.7) - and the
deterministic side may not import a feature package. This module keeps the names the ingestion side already imports.

The rules the file is held to are unchanged and live with the reader: a missing or malformed file stops the service
instead of falling back to a list in Python, every language names at least one dotted extension, two languages may not
claim one suffix, and a language that records no ``analysed`` flag while others do is refused. A sentinel such as
``any`` names a routing rule rather than a language, so it claims no extension and is never analysed.
"""

from __future__ import annotations

from tracex.deterministic.vocabulary import (
    ANALYSED_LANGUAGES as ANALYSED_LANGUAGES,
)
from tracex.deterministic.vocabulary import (
    LANGUAGES_FILE as LANGUAGES_FILE,
)
from tracex.deterministic.vocabulary import (
    Languages as Languages,
)
from tracex.deterministic.vocabulary import (
    LanguagesUnavailable as LanguagesUnavailable,
)
from tracex.deterministic.vocabulary import (
    languages as languages,
)
