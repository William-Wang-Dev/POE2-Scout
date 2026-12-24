"""poe2-scout: evidence engine and path-card pipeline."""

import sys

if sys.argv[0] == "-m":
    # CPython caches the package before executing either -m entry point.
    # Limit cleanup to our own bootstrap bytecode in the source directory.
    import os

    if not sys.dont_write_bytecode and sys.pycache_prefix is None and __cached__:
        cache_dir = os.path.dirname(__cached__)
        if not os.path.islink(cache_dir):
            try:
                os.unlink(__cached__)
                os.rmdir(cache_dir)  # Only succeeds if empty.
            except OSError:
                pass
    sys.dont_write_bytecode = True
