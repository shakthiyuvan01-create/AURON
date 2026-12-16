"""Hook for files that should be baked into AURON.exe at build time.

CI runs this before PyInstaller. Anything written under Application/models/
is shipped inside the app (see app_files() in auron.spec).

It does nothing today on purpose: the Kokoro voice (~330 MB) is downloaded
into the Hugging Face cache by core/kokoro_setup.py, either by the installer
(AURON.exe --setup-voice) or on first launch, which keeps the installer small.
"""


def main() -> int:
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
