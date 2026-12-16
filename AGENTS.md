# AGENTS.md — shotplan

## Python 环境（重要）
本项目已建 `.venv`（Python 3.12，由 uv 创建，已装 `.[api,dev]`）。**一律用项目虚拟环境**，不要用全局 `python` / `pytest`：

- `.\.venv\Scripts\python.exe -m pytest -q`（1116 项测试）
- `.\.venv\Scripts\python.exe -m pytest --cov=src/shotplan --cov-fail-under=85`（CI 覆盖率门槛）
- `.\.venv\Scripts\python.exe -m ruff check src tests evals scripts`
- `.\.venv\Scripts\python.exe -m mypy`
- `make check`（Makefile 的 `PYTHON` 会自动探测 `.venv`；也可 `make check PYTHON=.venv\Scripts\python.exe`）

bash/MSYS 里路径写 `.venv/Scripts/python.exe`；或者用 `uv run --no-sync <cmd>`（uv 会自动选中本目录的 `.venv`）。
依赖：`uv pip install -e ".[api,dev]"`。包源已在 `C:\Users\34877\AppData\Roaming\uv\uv.toml` 配了清华镜像。
