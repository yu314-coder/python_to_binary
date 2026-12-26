# py2bin

Turn Python, C or C++ into a native executable for macOS, Windows or Linux,
with no `gcc`, `clang`, assembler, linker or SDK.

This package is a thin wrapper around the Python package
[python-to-binary](https://pypi.org/project/python-to-binary/). It finds
Python 3.10 or newer, passes your arguments on, and returns the exit code.

## Install

The compiler itself comes from PyPI:

```sh
pip install python-to-binary
```

The wrapper is not on the npm registry yet. Install it from a clone:

```sh
git clone https://github.com/yu314-coder/python_to_binary.git
npm install ./python_to_binary/npm
```

If the Python package is missing, the wrapper prints the exact command that
installs it.

## Use

```sh
npx py2bin cc main.c util.c -I include -o app      # C
npx py2bin cc main.cpp -o app                      # C++
npx py2bin compile-capi app.py -o app              # Python
npx py2bin make                                    # three questions instead
```

Add `--target` to build for another system: `linux-x86_64`, `linux-arm64`,
`darwin-x86_64`, `darwin-arm64`, `darwin-universal2`, `windows-x86_64` or
`windows-arm64`.

Everything else is in the
[main README](https://github.com/yu314-coder/python_to_binary#readme).

MIT licensed.
