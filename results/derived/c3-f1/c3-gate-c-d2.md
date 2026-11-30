# Gate (c): D2 genuine documents

Unique documents: 171 (manifest rows 198). Claims come from Poppler's page-1 text (tokens of >= 12 non-space characters).
Two protocols: **primary** = the first token; **in scope** = the first token that is not annotation-appearance text (annotation appearances are outside `Text(S, p)` by spec §5).

## `strict`

- primary claim: accept 91/171 (53.22%); publisher-weighted 77.48%; claim available 171/171
- primary reject histogram: {'digest_alg_unsupported': 67, 'annotation_appearance': 10, 'claim_mismatch': 3}
- in-scope claim: accept **91/136 (66.91%)**; publisher-weighted 85.95%
- in-scope reject histogram: {'digest_alg_unsupported': 42, 'claim_mismatch': 3}

## `legacy-sha1`

- primary claim: accept 131/171 (76.61%); publisher-weighted 88.74%; claim available 171/171
- primary reject histogram: {'annotation_appearance': 35, 'claim_mismatch': 5}
- in-scope claim: accept **131/136 (96.32%)**; publisher-weighted 98.44%
- in-scope reject histogram: {'claim_mismatch': 5}

## Reject classes by signature profile (legacy-sha1)

| profile | n | accepts | top rejects |
|---|---:|---:|---|
| ETSI.CAdES.detached | 40 | 40 |  |
| adbe.pkcs7.detached | 64 | 51 | annotation_appearance:10, claim_mismatch:3 |
| adbe.pkcs7.sha1 | 67 | 40 | annotation_appearance:25, claim_mismatch:2 |
