---
sidebar_label: 'Organization'
sidebar_position: 1
title: Organization
---

# Organization

An Organization is the primary logical boundary within the LUML platform. It serves as the root context for platform operations and provides a top-level namespace within which resources can be created, governed and utilized. All usage quotas, such as the number of users or [Orbits](./orbit.md), are enforced per Organization, and invited users operate under the limits of the Organization they are currently working in.

Once an Organization is created, you can invite users and assign permissions, create Orbits to run projects, and attach Buckets that serve as shared storage backends for those Orbits. Users access data through the Orbits they work with, while storage remains centrally configured at the Organization level.

An invitation is valid for 30 days from the moment it is sent. After that it can no longer be accepted and stops counting towards the user quota; the Organization owner or an admin can send a new one to the same address. The platform keeps an invitation only while it is pending: the record is deleted as soon as the invitation is accepted, declined or withdrawn. An expired invitation is no longer listed, and its record is deleted the next time any user signs up, signs in or has their session renewed, or when the Organization sends another invitation.

In short, the Organization is where you set up who can work with you, what projects they can access, and which shared storage resources support those projects.
