# Library and Corpus search on the representative snapshot

The backend Dev Container ran master `325ed59f` and implementation `767f4510` with
four Waitress threads, `PYTHONHASHSEED=0`, and the same disposable local MongoDB
7.0.48 working copy. It contained 329,099 fragments and 378 chapters. One guest
client alternated listener order and read each complete HTTP response.

| Library sign and lemma | Offset / limit | Master, seconds | Implementation, seconds | Exact matching lines |
| --- | --- | ---: | ---: | ---: |
| SIK₂ and awātu I | 0 / 11 | 4.00–8.41 | 0.53–0.58 | 247 |
| MUNSUB and ina I | 0 / 11 | 4.44–5.38 | 0.73–1.05 | 8 |
| AN and ina I | 500 / 101 | 11.87–12.09 | 7.68–8.06 | 103,523 |

These are ranges over two observations per condition on a shared development
host. The working database was warm. All three comparisons produced identical
response bytes. The 31 previously unexercised follow-up manifest cases also
produced identical successful responses on both listeners, one pair per case.
No storage cold start or production tail latency was measured.

Unhinted execution plans chose `fragment_unique_lemma_en_numeric_shifted` for
all three combinations. The first examined 556 keys and documents, the other
two examined 9,182 apiece. Master examined 329,099 documents with no index
keys for each combination. The 101-row page transferred 4,857,983 bytes of
re-encoded hydration BSON versus 32,145,978. End-to-end time includes matching,
preview normalization and serialization.

The repeated Corpus phrase `ina I+ina I` returned HTTP 500 on master and HTTP
200 with zero chapters and line/variant pairs here, twice per revision. An
independent scan of every chapter found no matching original-position pairs.
This result preserves the existing section boundaries. The sign parser
regression synchronizes the compilation of `MUNSUB` and `ma` without timing
assumptions.

## Reproduction

Run `task start` in the Dev Container for each revision with both Mongo settings
explicitly pointing to the disposable copy. The comparison used
`ebl_fu_original_20261209` on container loopback. Issue each Library request
against `/fragments/query` with `count=exact` and the table's transliteration,
lemmas, offset and limit. For example:

```sh
curl -sS -G http://127.0.0.1:8001/fragments/query \
  --data-urlencode transliteration=SIK₂ --data-urlencode 'lemmas=awātu I' \
  -d 'count=exact&offset=0&limit=11'
curl -sS -G http://127.0.0.1:8001/corpus/query \
  --data-urlencode 'lemmas=ina I+ina I' -d 'lemmaOperator=phrase&offset=0&limit=11'
```

The retained follow-up `manifest.json` supplies the exact broader workloads.
Inspect the aggregate built by `PatternMatcher` separately with MongoDB
`explain`, `executionStats`, the repository collation, and no hint. The
[affected test command](pr1-tests.sh) passed 390 tests. Ruff and Pyre passed.

A bounded public Library response negotiated gzip with `Vary: Accept-Encoding`
and had the same decoded digest as the identity response. The production
dynamic ingress configuration is operator-managed. Application compression
and persistent preview caching were omitted.
