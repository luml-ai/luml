# Stop the platform from connecting to the storage

The Design prohibits storage connections “in these three features and anywhere else on the branch.” A fourth path, `transfer_artifact`, checks that an agent's work is still open before forwarding each artifact request to storage. The existing integration tests require previously issued download, upload, multipart part, and completion URLs to return HTTP 403 as soon as the work closes.

Giving the agent a signed bucket URL, directly or through a redirect, lets it reuse that URL until expiry. A shorter lifetime reduces that window, but closing work in the platform database cannot invalidate a signature the bucket already accepts. The spec authorizes expiry-based access specifically for memory restores.

Keeping the artifact proxy preserves immediate revocation but still requires the platform to reach the bucket. Disabling these transfers removes an existing agent capability. Moving the check to a trusted service in the organization's network would require a new deployment for orbits that currently support agent work without one.
