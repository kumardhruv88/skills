# Security Policy

Skills are **executable intent**: an agent follows them and may run their scripts. A malicious or flawed
skill is a real security issue, and we treat it as one.

## Reporting a vulnerability
Please **do not open a public issue**. Use GitHub's **private vulnerability reporting**
(Security tab → *Report a vulnerability*). Include:
- the affected skill, script or tool and the commit
- impact (e.g. prompt injection in a skill, unsafe script, installer path traversal)
- reproduction steps

We aim to acknowledge reports within 7 days and to fix or mitigate critical issues within 30 days.

## In scope
- Prompt-injection payloads or hidden instructions in any `SKILL.md`, reference or fixture
- Scripts that exfiltrate data, fetch remote code, or act beyond their documented purpose
- Installer issues (path traversal, checksum bypass, unsafe symlinks)
- Vulnerable fixtures that are **accidentally** exploitable outside their sandboxed demo purpose

## Out of scope
- The **intentionally vulnerable** demo apps in `fixtures/vuln-*`, when used as documented (local only)
- Vulnerabilities in third-party tools that skills reference; please report those upstream

## Our safeguards
- Every PR runs `skillctl lint` + `skillctl scan`
- No network calls in scripts unless declared
- Registry checksums verified by the installer
- Security-relevant skills require review by the security maintainer
