# Proposals

On the main branch the platform never connects to an organization's bucket. It only signs URLs, and a client uploads, downloads and deletes through them. A bucket therefore does not have to be reachable from the platform.

On this branch four features break that:

- Removing a skill, or an agent that has skills of its own, makes the platform delete the skill files from the bucket. With a bucket it cannot reach, the files stay behind and nobody is told.
- When a client reports a finished memory backup, the platform copies or merges the uploaded parts into the final object and deletes the parts. With a bucket it cannot reach, no backup can be recorded.
- For a memory restore the platform copies the backup to a separate object, signs a download URL for the copy, and later deletes the copy to end the access. With a bucket it cannot reach, no restore can start.
- When an agent inside a piece of work uploads or downloads an artifact, the bytes pass through the platform on their way to the bucket, so that the access ends the moment the work closes. With a bucket the platform cannot reach, an agent can store and read nothing. All artifact data of an agent also flows through the platform.

The proposal is that the platform only signs URLs in all four:

- skill files are deleted by the client through signed delete URLs;
- a memory backup is uploaded straight to its final place, in one piece or as a multipart upload;
- a memory restore gets a signed download URL for the backup itself;
- an agent's artifact transfers get signed bucket URLs, as a person's do.

# Design

- The platform never connects to the storage, in these four features and anywhere else on the branch. The storage clients keep no method that connects, and the route that passes an agent's artifact data through the platform is removed.
- Removing skill files follows the deletion of an artifact file as it works today, including what happens when the client does not delete the file.
- A backup uploads as an artifact file does today, with a multipart upload for a large one.
- A backup is trusted by its recorded size and checksum, not by the place it was uploaded to. A restore that does not match them fails, as it does today.
- Access through a signed URL ends when the URL expires. Closing the work, pairing the agent again or retiring it does not end it earlier. The URLs for a restore and for an agent's artifact transfers are short-lived.

# Scenarios

- A client records a backup and then overwrites the object through its upload URL, which is still valid. A later restore fails on the checksum instead of restoring changed data.
- An agent is paired again while a restore URL of the old client is still valid. The old client can download the backup until the URL expires.
- An agent gets an upload URL for an artifact, and its work closes before it uploads. The upload still succeeds until the URL expires. A request for a new URL is refused.

# Tasks

- [x] Stop the platform from connecting to the storage
  Removing a skill, a memory backup, a memory restore and an agent's artifact transfers work with a bucket that the platform cannot reach.
