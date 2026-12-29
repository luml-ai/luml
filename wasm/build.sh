set -euo pipefail

cd "$(dirname "$0")"

for package in ../sdk/python/sdk packages/luml-express; do
    uv build --wheel --out-dir ../frontend/public --no-create-gitignore "$package"
done

mkdir -p ../model_servers/default/wheels
cp ../frontend/public/luml_express-*.whl ../model_servers/default/wheels/
