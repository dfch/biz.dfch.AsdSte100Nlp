---
classification: null
created: '2026-12-31T20:00:12.438+01:00'
id: f30d4c3a-8ac8-4458-a0f3-b1992ff0dd82
status: draft
type: txt
updated: '2026-12-31T20:00:12.438+01:00'
version: 1.0.0
---

# Nlp synonym lookup: design and concept

Informational note — **not a decision**. It describes the design of
`Nlp.synonym()` in `biz-dfch-asdste100nlp` as built (version 0.1.1), and the
reasons behind it. Extracted 2026-12-31 from `doc/todo-plan-synonym.md`, an
uncommitted two-phase plan whose synonym part is now implemented, and updated
with what changed during implementation.

## Purpose

A writer has a word that is not in the ASD-STE100 vocabulary, or is a
rejected word, and wants an approved alternative. `Nlp.synonym()` does a
thesaurus lookup: it returns the vocabulary entries that are WordNet
synonyms of the word.

## Interface

- `Nlp(vocab: Vocab)` binds the helper to a `biz-dfch-asdste100vocab`
  `Vocab` instance. The vocabulary is the comparison universe.
- `Nlp.synonym(value: str) -> list[Word]` returns the matching vocabulary
  entries. It returns `[]` when the word has no WordNet synsets
  (out-of-vocabulary) or when none of its synonyms are in the vocabulary.
- Consumers:
  - the `nlp synonym` CLI command of this package (Rich table output);
  - the `word_synonym` tool of `biz-dfch-asdste100mcp`, which wraps the same
    `Vocab` instance as its other `word_*` tools.

## Algorithm

1. Get every WordNet synset for `value`, for all parts of speech
   (`synsets(value)`; WordNet lemmatizes the input, so `running` finds the
   synsets of `run`).
2. Collect the lemma names of these synsets: replace `_` with a space and
   convert to lowercase.
3. Remove `value` itself (case-insensitive).
4. Cross-reference the lemma names against the vocabulary entries by name,
   case-insensitive. Approved and rejected entries are both included: the
   same scope as `Vocab.find`/`match`/`similar`.
5. Remove duplicates and sort alphabetically by name (case-insensitive).

There are no scores. Synonyms in the same synset have no similarity
gradient, so an alphabetical order is used: it is stable and deterministic,
and WordNet's internal iteration order is not guaranteed between `nltk`
versions. `Vocab.examine()` uses the same convention.

## Why WordNet (`nltk`)

- WordNet synsets are curated synonymy. Word vectors give distributional
  similarity: words that occur in similar contexts, which includes antonyms
  and loosely related words. That is a weaker match for a thesaurus.
- Size: `nltk` is a small universal (`py3-none-any`) wheel with pure-Python
  dependencies (no `numpy`/`scipy` for WordNet), plus about 35 MB of
  WordNet 3.0 data. spaCy or gensim with vectors is about 200–460 MB.
- Out-of-vocabulary words: `synsets()` returns `[]`. This is the safest
  failure mode (spaCy silently returns a zero vector; gensim raises
  `KeyError`). STE100 has many technical nouns that general corpora do not
  contain, so this case is frequent.
- Alternative considered: `wn` with the Open English WordNet (smaller
  library, lexicon updated every year). `nltk` was chosen for its maturity.

## Why a separate library

The plan put this method into `Vocab` (`biz-dfch-asdste100vocab`), next to
`similar()` and `examine()`, so that it is usable without MCP. The
implementation put it into this separate library instead:

- `Vocab` stays light: no `nltk` dependency and no 35 MB of WordNet data for
  consumers that only need the vocabulary (for example
  `biz.dfch.AsdSte100Lookup`).
- The logic stays usable without MCP: install `biz-dfch-asdste100nlp` and
  call `Nlp(Vocab()).synonym(...)`.
- The MCP server stays a thin consumer, like it is for `Vocab` and `Rules`.

## WordNet data provisioning

- The WordNet 3.0 corpus is vendored as package data
  (`src/biz/dfch/asdste100nlp/data/nltk_data/corpora/wordnet/`). Lookups
  work offline; `nltk.download()` is never called. `NOTICE` covers the
  Princeton WordNet license.
- `nltk` >= 3.10 installs an import hook (`nltk.inisec`) that refuses
  imports resolved from the current working directory. It blocks a
  project-local `.venv`, so `nlp.py` sets `NLTK_DISABLE_IMPORT_SECURITY=1`
  (unless the host application set it) before it imports `nltk`.
- `nltk` >= 3.10.4 (`nltk.pathsec`, POSIX) reads data only when each
  directory and file is owned by the current user (or root), has no group or
  world write bit, and each file has one link. Installed package data often
  fails this: `uv` installs files as hardlinks from its cache, and a `0002`
  umask makes them group-writable. `wordnet_data_dir()` (module
  `wordnet_data`) therefore:
  1. uses the installed data when `nltk` accepts it;
  2. else uses a private copy (directories `0700`, files `0600`) in
     `$XDG_CACHE_HOME/biz-dfch-asdste100nlp/wordnet-<digest>/` (default
     `~/.cache/...`). The digest is a SHA-256 over the data content. The
     copy is staged in a temporary directory and then renamed, so
     concurrent processes never see a partial copy; later processes reuse
     it. A persistent cache is necessary because MCP stdio servers are
     usually stopped with `SIGTERM`, which skips `atexit`: a per-process
     temporary copy would leak 35 MB for each session;
  3. else, when the cache is not private or not writable, uses a temporary
     copy that is removed at process exit.
- A copy is used instead of bypassing `nltk`'s checks (for example with a
  custom path pointer), because a bypass works against `nltk`'s security
  model and can break with the next `nltk` release.
- `nlp.py` uses a dedicated `WordNetCorpusReader` for the vendored corpus,
  not the shared `nltk.corpus.wordnet` loader, so other code in the process
  cannot change which WordNet is used. The reader is created once, on the
  first `synonym()` call: loading the WordNet index takes about 2 s, and an
  eager load would slow down the start of the MCP server. The reader has no
  Open Multilingual Wordnet reader (only English synsets are read), and the
  warning that `nltk` gives about this is suppressed.

## Known limitations

- No word-sense disambiguation: the synsets of all senses and all parts of
  speech are merged. A result can be a synonym of a sense that the writer
  did not mean.
- Only exact name matches against the vocabulary: a lemma that is an
  inflected form of a vocabulary entry is not found.
- WordNet 3.0 is frozen; it does not get new words.
- No comparison universe as an input constraint: WordNet results can only be
  filtered against the vocabulary after the lookup. Only a vector backend
  can restrict the comparison to STE100 words. That idea is preserved in
  `biz.dfch.AsdSte100Mcp` as TXT `734ba349-8430-47d8-bfdc-9be519fd7f57`
  ("Vector-based word similarity: candidate extension for the ASD-STE100
  tooling"); it is not implemented and not scheduled.

## Updates

<!-- Newest entry first -- prepend new entries directly below this comment. -->

### 2026-12-31 19:00:12.438Z - Created

Created from the synonym part of `doc/todo-plan-synonym.md`, with the
implementation changes up to `biz-dfch-asdste100nlp` 0.1.1 (separate
library, `nltk` 3.10.4 data provisioning, dedicated lazy reader).
