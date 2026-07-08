$ErrorActionPreference = "Stop"

python -m ruff check .
python -m mypy src
python -m pytest

Push-Location frontend
try {
    npm ci
    npm run lint
    npm run test
    npm run build
}
finally {
    Pop-Location
}
