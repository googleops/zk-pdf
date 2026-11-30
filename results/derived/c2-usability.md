# C2 usability (E7e): documents zkPDF can process

Reject classes come from zkPDF's own native extractor/verifier before profiling; `guest_or_host_failure` is a pre-classified document whose guest run did not produce a valid claim. D2 counts are unique sha256 documents (171); the collection manifest has 198 rows.

## D1: 300/300 run-confirmed supported (100.0%); 300/300 native-supported

| final class | documents | share |
|---|---:|---:|
| supported | 300 | 100.0% |

## D2: 132/171 run-confirmed supported (77.2%); 149/171 native-supported

| final class | documents | share |
|---|---:|---:|
| supported | 132 | 77.2% |
| host_timeout | 15 | 8.8% |
| extract_error | 11 | 6.4% |
| extract_parse | 9 | 5.3% |
| guest_or_host_failure | 2 | 1.2% |
| signature_error | 2 | 1.2% |

| reject class | docs | example detail |
|---|---:|---|
| extract_error | 11 | `DecompressionError` |
| extract_parse | 9 | `ParseError("Root object not found")` |
| signature_error | 2 | `MessageDigestMismatch { expected: [186, 201, 99, 215, 159, 198, 41, 214, 43, 162, 5, 181, 7, 176, 74, 176, 228, 11, 186, 168, 18, 247, 127, 73, 52, 11` |

| host_timeout doc | bytes | publisher |
|---|---:|---|
| d2-br-ibipora-376937eff02c | 2141197 | Prefeitura Municipal de Ibiporã |
| d2-br-ibipora-2ab6d03f8068 | 1721067 | Prefeitura Municipal de Ibiporã |
| d2-br-ibipora-6fccf200f44c | 7593089 | Prefeitura Municipal de Ibiporã |
| d2-br-ibipora-2c767f64323d | 5432419 | Prefeitura Municipal de Ibiporã |
| d2-br-ibipora-fd1f70028a87 | 1870351 | Prefeitura Municipal de Ibiporã |
| d2-br-nova-friburgo-8b58e6ae4d93 | 4234795 | Prefeitura Municipal de Nova Friburgo |
| d2-br-nova-friburgo-d3164af74d48 | 4246438 | Prefeitura Municipal de Nova Friburgo |
| d2-br-nova-friburgo-4346c6c7f432 | 4260723 | Prefeitura Municipal de Nova Friburgo |
| d2-br-presidente-prudente-874a6173f3f4 | 2168209 | Prefeitura Municipal de Presidente Prudente |
| d2-br-presidente-prudente-580af5310d22 | 2720372 | Prefeitura Municipal de Presidente Prudente |
| d2-br-presidente-prudente-4b31860b7498 | 4009309 | Prefeitura Municipal de Presidente Prudente |
| d2-br-presidente-prudente-2ec630d79e20 | 2176681 | Prefeitura Municipal de Presidente Prudente |
| d2-br-presidente-prudente-dbcb11fb8720 | 2705820 | Prefeitura Municipal de Presidente Prudente |
| d2-br-presidente-prudente-feeebfa75be0 | 4490420 | Prefeitura Municipal de Presidente Prudente |
| d2-br-presidente-prudente-c723c3061f87 | 4827192 | Prefeitura Municipal de Presidente Prudente |

## D2 by publisher

| publisher | docs | supported | usability |
|---|---:|---:|---:|
| Agencia Estatal Boletín Oficial del Estado | 40 | 40 | 100.0% |
| BBPOM di Pekanbaru | 1 | 1 | 100.0% |
| Badan Keamanan Laut Republik Indonesia | 5 | 3 | 60.0% |
| Boletín Oficial de la República Argentina | 5 | 0 | 0.0% |
| Diario Oficial El Peruano | 4 | 0 | 0.0% |
| Imprensa Oficial do Estado do Espírito Santo | 40 | 29 | 72.5% |
| Prefeitura Municipal de Ibiporã | 22 | 15 | 68.2% |
| Prefeitura Municipal de Nova Friburgo | 7 | 4 | 57.1% |
| Prefeitura Municipal de Presidente Prudente | 17 | 10 | 58.8% |
| Prefeitura Municipal de São Luís | 30 | 30 | 100.0% |
