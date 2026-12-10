# Contributing

Contributions are welcome and very much appreciated!

## Code contributions

We accept code contributions through pull requests.
In short, this is how that works.

1. Fork [the repository](https://github.com/petrasvestartas/compas_occt) and clone the fork.
2. Create the locked development environment with [uv](https://github.com/astral-sh/uv)
   (this also builds the OCCT extension; the first build takes 30-60 min):

   ```bash
   uv sync --group dev
   ```

3. Make sure all checks pass:

   ```bash
   uv run ruff check .
   uv run ruff format --check .
   uv run pyright
   uv run pytest
   ```

4. Branch off **main** and make your changes.
5. Make sure all checks still pass, and add an entry to the `Unreleased` section of `CHANGELOG.md`.
6. Add yourself to the *Contributors* section of `AUTHORS.md`.
7. Commit your changes and push your branch to GitHub.
8. Create a [pull request](https://help.github.com/articles/about-pull-requests/) through the GitHub website.

During development, use [pyinvoke](http://docs.pyinvoke.org/) tasks on the
command line to ease recurring operations:

* `invoke clean`: Clean all generated artifacts.
* `invoke check`: Run various code and documentation style checks.
* `invoke docs`: Generate documentation.
* `invoke test`: Run all tests and checks in one swift command.
* `invoke`: Show available tasks.

## Bug reports

When [reporting a bug](https://github.com/petrasvestartas/compas_occt/issues) please include:

* Operating system name and version.
* Any details about your local setup that might be helpful in troubleshooting.
* Detailed steps to reproduce the bug.

## Feature requests

When [proposing a new feature](https://github.com/petrasvestartas/compas_occt/issues) please include:

* Explain in detail how it would work.
* Keep the scope as narrow as possible, to make it easier to implement.
