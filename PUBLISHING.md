# Publishing this kit

How to turn this directory into its own public GitHub repository without leaking anything from the
workstation it came from. Run every step from the kit root.

> [!IMPORTANT]
> Publishing is an outward action. The owner approves the push, and the push happens only after
> the three verifiers pass and a reviewer from a different model family has read the diff.

```mermaid
flowchart LR
  Copy["1. Copy kit out<br/>fresh, no history"] --> Scan["2. Verify<br/>sanitized, routed, intact"]
  Scan --> Smoke["3. Clean-room quickstart"]
  Smoke --> Review["4. Cross-family review"]
  Review --> Auth["5. Check GitHub auth"]
  Auth --> Push["6. Create repo + push<br/>owner approval"]
  class Scan,Smoke,Review,Auth gate
  class Copy infra
  class Push human
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef infra fill:#475569,stroke:#334155,color:#ffffff
  classDef human fill:#7c3aed,stroke:#5b21b6,color:#ffffff
```

## 1. Start from a fresh history

Copy the kit into a new directory and run `git init` there, so no commit from a private parent
repository travels with it.

```sh
rsync -a --exclude .git --exclude __pycache__ ./ ../ai-workspace-blueprint-public/
cd ../ai-workspace-blueprint-public && git init -b main
```

## 2. Run the three verifiers

```sh
PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_sanitized.py --deny "<your name>,<your company>,<client names>"
PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_routing_docs.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_blueprint_integrity.py
```

Keep the deny list outside the repository (`SANITIZE_DENY_FILE=~/.sanitize-deny`), because the
names it holds are exactly what you are keeping private. After your first commit, add `--git` to
the sanitizer so commit emails and timezones are checked too. Commit with a no-reply address:

```sh
git -c user.email=<id>+<login>@users.noreply.github.com commit -m "Initial public release"
```

## 3. Prove a clean-room install

```sh
rm -rf /tmp/bp-clean-smoke
python3 scripts/bootstrap_workspace.py --quickstart --target /tmp/bp-clean-smoke
ls -la /tmp/bp-clean-smoke
```

Expect `AGENTS.md`, `CLAUDE.md`, `rules/`, `scripts/`, `hooks/`, `adapters/` and `_docs/`, with no
`{{...}}` placeholders left in any rendered file.

## 4. Cross-family review

Hand the diff and the verifier output to a reviewer from a different model family than the one
that made the change. Fix every blocker it finds, then rerun steps 2 and 3.

## 5. Check GitHub auth (read-only)

```sh
gh auth status
ssh -T git@github.com
```

| Result | Path to use |
|:---|:---|
| `gh auth status` shows a logged-in account with `repo` scope | HTTPS through `gh` (recommended) |
| `ssh -T` greets you by login | SSH remotes (`git@github.com:<owner>/<repo>.git`) |
| `ssh -T` says `Permission denied (publickey)` | no SSH key is registered; use HTTPS through `gh` |
| `gh` fails with an `x509` certificate error | point it at the system bundle: `SSL_CERT_FILE=/etc/ssl/cert.pem gh auth status` |

## 6. Create the repository and push (owner approval)

```sh
gh repo create <owner>/ai-workspace-blueprint --public --source . --remote origin --push
```

Create it `--private` first if you want one more look at the rendered README, Mermaid diagrams and
links on GitHub before flipping visibility.
