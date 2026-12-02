---
sidebar_label: 'Uploading to LUML'
sidebar_position: 3
title: Uploading to LUML
---

# Uploading to LUML

Flow runs locally, but completed experiments can be promoted to the LUML [Registry](../../documentation/Modules/Registry/registry.md) for long-term storage, sharing across an organization, and downstream use in deployments. Promotion is performed through the **Upload to LUML** action available on the experiment's information card in the [Experiment View](./experiment_view.md).

The action is gated by a LUML API key, which links the local Flow instance to a user's account on the LUML platform. A key entered in Flow, through the key button in the header, is stored in the system keyring, or in `~/.luml.json`, readable only by its owner, when no keyring is available. Flow also reads the key from the `LUML_API_KEY` environment variable. It does not read a `.env` file: to keep the key there, load the file in the shell before `lumlflow ui`, for example `set -a; source .env; set +a`.

When no API key is saved, or LUML rejects the saved one, **Upload to LUML** opens the API key dialog with the reason. Once a valid key is saved, the upload continues. The remainder of the experiment view continues to function without a key.

Once a valid key is available, selecting **Upload to LUML** opens a configuration form that determines where the experiment will be stored on the platform. The form requires three selections: the [Organization](../../documentation/Core-Concepts/organizations.md) that the experiment belongs to, the [Orbit](../../documentation/Core-Concepts/orbit.md) within that organization where the experiment is being promoted, and the [Collection](../../documentation/Modules/Registry/registry.md#collections) that will hold the run.

![](/img/lumlflow_uploading_form.webp)

Confirming the form transfers the experiment together with its parameters, metrics, logged models, traces, evaluation results, and attachments into the selected Collection. Once uploaded, the experiment becomes a `.luml` artifact in the Registry and is subject to the same versioning, access control, and downstream usage rules as any other Registry asset.