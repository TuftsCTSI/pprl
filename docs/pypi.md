# pprl-kit

pprl-kit can be used to manage privacy-preserving record linkage (PPRL) and record merging. The process allows clinical tables from multiple sites to be merged without direct comparison of patient identifiers.

pprl-kit is a command-line tool, run as `pprl`. It has no Python interface to import.

## Installing

Each person in a project follows a guide that the coordinator generates. The guide names the exact release to install, and every person must install that release. With [uv](https://docs.astral.sh/uv/getting-started/installation/):

```bash
uv tool install --compile-bytecode pprl-kit==VERSION
```

uv gives pprl-kit an environment of its own, with Python 3.14 and the exact versions of the packages it needs. Install it this way rather than with `pip install` into an existing environment.

pprl-kit is supported on the following systems:

- Windows on x64
- macOS 11 or later on Apple silicon
- Linux on x64 or ARM64, with glibc 2.27 or later

## More information

- [Source code and overview](https://github.com/TuftsCTSI/pprl-kit)
- [Walkthrough](https://github.com/TuftsCTSI/pprl-kit/blob/main/docs/walkthrough.md): every step of a project, tried out on one computer
- [Issues](https://github.com/TuftsCTSI/pprl-kit/issues): for general questions and suggestions. Questions about a project go to its coordinator.

pprl-kit includes portions of [clkhash](https://github.com/data61/clkhash) and [anonlink](https://github.com/data61/anonlink), by CSIRO's Data61, and of [OHDSI/CommonDataModel](https://github.com/OHDSI/CommonDataModel), by OHDSI, each under the Apache License 2.0. If you use this software in your research, please cite [Anonlink](https://github.com/data61/anonlink).
