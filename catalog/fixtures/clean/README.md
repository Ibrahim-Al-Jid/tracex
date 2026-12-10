# The shared clean trees

One tree per format, written correctly from the start. Clean is not per concept: a capability of this format is proved
against the tree here rather than against a copy of it, and the evidence is a real scan of the whole tree in one run
that produces nothing.

- `dockerfile/`: a pinned base image, a non-root user, no remote fetch, no secret in the build.
- `terraform/`: a bucket encrypted with AES256 and closed to the public, and a security group that takes HTTPS from the
  corporate range only.
- `kubernetes/`: no privileged container, no host namespace, no host path, a non-root user and no mounted service account
  token.

A capability names the tree for its format in `check.json` as `fixtures.clean`, with a path from the repository root. The
registry accepts that path for `clean` alone: every other fixture stays inside the check's own folder, because every other
fixture is that check's own claim about its own rule.

These files are the input to a scan, not a scan. Whether a tree is clean is decided by the benchmark run that scans it
with the pinned tools, and the number that matters there is zero findings. A finding on a tree here is either a check
that is wrong or a tree that is wrong, and both block promotion until one of them is fixed.
