# Python uv tutorial

1. Install uv: `curl -LsSf https://astral.sh/uv/install.sh | sh`.
2. Set up a project: `uv init --bare` where --bare indicates to not include main.py and a README.
   1. In this example, we would probably do something like: `uv init --package --name wonder`. This tells uv there exists a package with the name `wonder`. In response, uv creates `pyproject.toml` which includes all the project settings, `.python-version` which includes the version of Python in use, and then `/src/wonder/__init__.py` which is the start of the package.
   2. It also adds a `wonder` command to `pyproject.toml`. The project name and folder name (i..e., wonder) are the same and both exist under `src/` so uv can find it.
3. Add your dependencies e.g.: `uv add playwright pyyaml` this creates a virtual environment and lock file automatically.
4. Since I am installing the playwright Chromimum browser, I also need to run, `uv run playwright install chromium`.
5. To set up the project on a new machine, run `uv sync`.
6. To run scripts, it would look something like this: `uv run wonder --config example.yaml`
   1. `uv run` means to run the rest of the line inside the project's virtual environment.
   2. `wonder` is the command name we created earlier. In `pyproject.toml`, you would see a line like: `wonder = "wonder:main"` which means command = import name:function(). So when someone runs `wonder`, import the `wonder` package and run the `main()` function.
   3. `--config` is a user-defined command line argument which gets fed to the script.
   4. `example.yaml` is the argument which corresponds with `--config`.
