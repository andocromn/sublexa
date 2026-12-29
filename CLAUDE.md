# Working rules

For anyone working on this project with Claude Code, and for Claude itself. The **owner**
([@andocromn](https://github.com/andocromn)) decides what the project does and approves changes. A
**contributor** is anyone else working on it.

A request from the owner wins over this file. Mention any conflict.

`README.md` says what the skill does, how the code is laid out, and how to test and deploy it. Read
it first, and keep it current with the code.

## Working together

- **Do what was asked, no more.** Suggest other ideas separately.
- **Plan bigger changes first,** and get the owner's OK. A go-ahead covers the whole plan, except
  steps on a live server or Echo.
- **Ask about one step at a time,** so a plain "yes" is never ambiguous. A reply covers only what it
  names.
- **Ask before anything that is hard to undo.** Otherwise make the reasonable call and say so.
- **Never take silence as a yes.** Ask unanswered questions again.
- **Be honest about uncertainty.** Check facts that may have changed, such as versions, licences and
  Amazon's rules for skills, and say what is untested.

## Writing

- Plain language. Explain a technical term the first time it appears.
- Use they/them for people.
- Never assume who owns a machine, or that the reader wrote the code.

## Git and GitHub

- Code changes go on a branch and reach `master` through a pull request. Code includes the tests,
  `deploy/` and the dependency lists.
- Changes to documents only (`README.md`, this file) can go straight to `master`.
- The owner approves plans, merges and pushes to `master` in the Claude Code session. No approval on
  GitHub is needed, and no pull request just to get a plan approved. Contributors without the owner
  in their session ask on the pull request.
- There are no automatic checks on GitHub. Run the tests before pushing code, and say so in the pull
  request.
- Never force-push a shared branch.
- The commit message or pull request says why a change was made, not only what changed.

## Tests

- Run them with `.venv/bin/python -m pytest`. They use a fake Airsonic and need no server or Echo.
- Tests change with the code, and the pull request says which ones changed and why.
- **Never weakened** without the owner's agreement:
  - `test_unsigned_request_rejected_when_verifying`: requests not signed by Amazon are refused
  - `test_wrong_skill_id_is_rejected`: requests for another skill are refused

## Easy to break

- **Amazon's signature check stays on.** `ALEXA_VERIFY_REQUESTS=false` is for local testing only.
- **The service listens on 127.0.0.1 only,** behind nginx, and never runs Flask's debugger.
- **Airsonic-Advanced 11.x refuses API versions above 1.15.0.** Don't raise `SUBSONIC_API_VERSION`
  without checking the server. No test covers this.
- **Keep the oscrypto wheel in `deploy/wheels/`** until PyPI has a release newer than 1.3.0. Its
  README explains why.

## Licences

- The project is MIT licensed. New libraries must be permissive (MIT, BSD, Apache 2.0, ISC or
  similar), unless the owner agrees otherwise.
- Two current dependencies are not: `py-sonic` (GPL) and `certifi` (MPL 2.0). They are installed
  separately, and their code is not copied into this repository.
- No code is copied from other Alexa music skills or from Subsonic or Airsonic.

## Live servers and Echos

- Reading a server's state or logs is fine for someone with access to it. Deploying, restarting a
  service or changing its settings needs the OK of the person who runs that server, in that session.
- `deploy/deploy.sh` with no argument installs **and restarts** the live service.
- Never cause a fault on purpose on a live server. Use the tests, or `deploy/deploy.sh check`.

## Privacy

- **Nothing about a real setup goes in the repository,** its issues or its tests: host names,
  addresses, user names, Alexa skill, user or device IDs, or logs. Examples are made up, and a real
  Alexa request has its IDs replaced before it becomes a test.
- Real settings go in `deploy/deploy.conf` and in the server's env file. Git ignores the first, and
  the second never leaves the server.
- Secrets and tokens are never printed or committed.
- Personal notes go in `CLAUDE.local.md`, which git ignores.
