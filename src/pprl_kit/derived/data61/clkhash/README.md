# clkhash

`__init__.py` is adapted from [clkhash](https://github.com/data61/clkhash), by CSIRO's Data61. clkhash is available under the Apache License 2.0.

Adapted portions include `key_derivation.py` (HKDF), `comparators.py` (bigrams), `field_formats.py` (`BitsPerFeatureStrategy`) and `bloomfilter.py` (the BLAKE2 encoding and XOR folding):

- Only HKDF-SHA256, bigrams, bits shared per field, the BLAKE2 encoding and XOR folding are kept. The linkage schema, the other encodings, comparisons and key derivations, data validation and CSV input are left out.
- A record's values, and each field's key and number of bits, are passed directly instead of in a schema.
- Bit positions are read as little-endian 16-bit numbers on every computer, instead of in the computer's own byte order.
- The bits each field's value sets are cached, instead of the bits for each list of bigrams. Names, comments and type hints are changed.
- Encoding refuses a filter longer than 65,536 bits, since 16-bit bit positions never reach its later bits, and checks that the filter's length is a power of 2 for every record, not only for records with a value.
