# Isolation options for agents (all free)

| Option | Isolation | Good for | Notes |
|---|---|---|---|
| Plain process with restricted user | Weak | Trusted scripts only | Shares kernel, filesystem and network |
| Container (Docker/Podman) hardened | Medium | Generated code, tool execution | Use the template: no network, read-only, non-root, caps dropped, limits |
| Container + gVisor (`runsc`) | Medium-strong | Untrusted code at scale | Userspace kernel intercepts syscalls; some syscalls unsupported |
| MicroVM (Firecracker, Kata, cloud sandboxes) | Strong | Multi-tenant code execution | Separate kernel per sandbox |
| WebAssembly (Pyodide, wasmtime) | Strong for supported code | Small computations, browser-side | Limited libraries; no native extensions |
| Separate VM / disposable dev box | Strong | Coding agents with broad tools | Snapshot and throw away |

## Coding agents on a developer machine
- Run the agent itself in a dev container or VM with only the project mounted; no host home directory.
- No long-lived credentials in the sandbox: use short-lived, narrowly scoped tokens, injected per task.
- Network: allowlist package registries and the APIs the task needs; block everything else (and cloud
  metadata IPs such as 169.254.169.254).
- Agent tool permissions: deny-by-default command lists; approval for `git push`, deploys, deletes.
- Throw the sandbox away after the task; copy out only the reviewed diff.

## Secrets
Agents leak what they can read. Keep secrets out of the sandbox filesystem and environment; where a tool needs
a credential, have a broker outside the sandbox perform the call (the agent asks, the broker checks policy and
uses its own credential), so the secret never enters the model's context.

## Egress is the exfiltration channel
Code execution without network can still leak through: DNS lookups, writes to mounted folders that are later
synced, outputs shown to the model and then rendered (Markdown images). Disable DNS (`network_mode: none`),
mount only scratch space, and review outputs.
