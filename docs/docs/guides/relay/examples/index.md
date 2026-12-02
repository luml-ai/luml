---
title: Examples
---

One file per use case. Start with `expose_flow.py`: a relayed flow is what
LUML uses the relay for. It runs on the machine that nobody can reach, next
to the training job, and so does `expose_service.py`; `open_session.py` runs
on your own machine; `manage_relays.py` is for an admin of the organization.

The organization, orbit and host names in the files are placeholders. Replace
them with your own and set `LUML_API_KEY` before running a file. The orbit
needs a relay assigned in its settings:

```bash
pip install "luml_sdk[flow]" lumlflow
python expose_flow.py
```

The other files need the relay alone: `pip install "luml-relay[luml]"`.

| File | What it covers |
| --- | --- |
| [`expose_flow.py`](./expose_flow.md) | Showing Flow next to a training job on the orbit's Flow page with `RelayedFlow`: as a block, across notebook cells, and for a Flow that is already running |
| [`manage_relays.py`](./manage_relays.md) | Registering a relay, assigning it to an orbit, checking that it is online, rotating its token and taking it out of service |
| [`expose_service.py`](./expose_service.md) | Exposing a web service other than Flow from Python for as long as a job runs, such as the reports the job writes |
| [`open_session.py`](./open_session.md) | Listing your live sessions, opening one in the browser with a launch link and ending it |
