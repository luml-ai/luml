---
title: expose_service.py
sidebar_position: 1
description: "Exposing a web service on a loopback port from Python for as long as a job runs, such as the reports the job writes"
---

Expose a local web service through LUML for as long as a job runs.

The job below writes HTML reports into a folder and serves them on a loopback
port, on a machine nobody can reach from outside. The agent keeps one
outgoing connection to the orbit's relay, and the relay serves the reports
under a hostname of its own. Nothing listens on a public address.

`expose_through_luml` starts a session in the orbit, prints its id and
address, and serves it until the event is set or LUML ends the session. It
reads the API key from `LUML_API_KEY`. Setting the event ends the session
at LUML, so no address outlives the job.

The address is not open to everyone. Only the user who started the session
may open it, with a launch link from LUML: `open_session.py` shows how.

The command line does the same for a service that is already running:
`luml-relay expose 8000 --organization "My organization" --orbit "Research"`.

```python
import asyncio
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from luml_relay.agent import AgentRefusedError, LoopbackService
from luml_relay.luml import LumlSessionError, expose_through_luml

# Organization and orbit, by name or id. The orbit needs a relay
ORGANIZATION = "My organization"
ORBIT = "Research"

# Shown to operators of the relay; the LUML app shows it nowhere
LABEL = "nightly-reports"

PORT = 8000
REPORTS = Path("reports")


def serve_reports() -> ThreadingHTTPServer:
    # The agent reaches only the loopback address, so the service binds to it
    REPORTS.mkdir(exist_ok=True)
    handler = partial(SimpleHTTPRequestHandler, directory=str(REPORTS))
    server = ThreadingHTTPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


async def run_job() -> None:
    # Stands in for the real work, which writes a report after every step
    for step in range(60):
        (REPORTS / "index.html").write_text(f"<h1>Step {step} of 60</h1>")
        await asyncio.sleep(10)


async def main() -> None:
    reports = serve_reports()
    service = LoopbackService(PORT)
    stop = asyncio.Event()
    exposing = asyncio.create_task(expose_through_luml(ORGANIZATION, ORBIT, LABEL, service, stop))
    try:
        await run_job()
    finally:
        # Ends the session at LUML. The job itself never depends on the relay:
        # when exposing failed, only this message tells
        stop.set()
        try:
            await exposing
        except (LumlSessionError, AgentRefusedError) as error:
            print(f"The reports were not exposed: {error}")
        await service.aclose()
        reports.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
```
