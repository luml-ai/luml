import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { basename } from 'node:path'
import { runInNewContext } from 'node:vm'
import { loadPyodide } from 'pyodide'

const pyodide = await loadPyodide()
assert.equal(pyodide.version, '0.29.5')
await pyodide.loadPackage(['micropip', 'pydantic', 'pyyaml', 'scikit-learn', 'pandas'])
const wheel = process.argv[2]
const path = '/' + basename(wheel)
pyodide.FS.writeFile(path, readFileSync(wheel))
await pyodide.pyimport('micropip').install('emfs:' + path)

const html = pyodide.runPython(`
import io
import json
import tarfile
from importlib.metadata import version

from luml import ModelCardBuilder
from luml.artifacts._helpers import add_bytes_to_tar
from luml.utils.packaging import TABULAR_MONITORING_TAG, embed_reference_profile_bytes
from luml.utils.reference_profile import build_reference_profile

assert version("fnnx").startswith("0.2.")
profile = build_reference_profile([[1], [2]], "regression", lambda x: [2, 4])
assert profile["output_summary"]["summary"]["mean"] == 3
source = io.BytesIO()
with tarfile.open(fileobj=source, mode="w") as archive:
    add_bytes_to_tar(archive, "manifest.json", b'{"producer_tags":[]}')
artifact = embed_reference_profile_bytes(
    source.getvalue(), profile, additional_producer_tags=[TABULAR_MONITORING_TAG]
)
with tarfile.open(fileobj=io.BytesIO(artifact)) as archive:
    assert json.load(archive.extractfile("reference_profile.json")) == profile
    manifest = json.load(archive.extractfile("manifest.json"))
    assert manifest["producer_tags"] == [TABULAR_MONITORING_TAG]

card = ModelCardBuilder().write_bar_chart({"x": 1})
card.write_line_chart(["a", "b"], {"y": [2, 4]}).build()
`)
assert.equal(html.match(/<svg/g).length, 2)
assert.ok(html.includes('data-luml-theme="auto"'))

const dataset = { lumlTheme: 'auto' }
const parent = {}
let receive
const window = {
  parent,
  addEventListener(type, listener) {
    if (type === 'message') receive = listener
  },
}
const script = html.match(/<script[^>]*>([\s\S]*?)<\/script>/)[1]
runInNewContext(script, { window, document: { documentElement: { dataset } } })
receive({ source: {}, data: { type: 'luml:theme', theme: 'dark' } })
receive({ source: parent, data: { type: 'unrelated', theme: 'light' } })
receive({ source: parent, data: { type: 'luml:theme', theme: 'invalid' } })
assert.equal(dataset.lumlTheme, 'auto')
for (const theme of ['dark', 'light']) {
  receive({ source: parent, data: { type: 'luml:theme', theme } })
  assert.equal(dataset.lumlTheme, theme)
}
