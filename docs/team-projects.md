# Team projects

A **team project** is a research project that several people share. Each person signs in with their own GitHub account on the **Projects** page (`/projects`). Each project has its own repository location, task queue and dashboard. The **default workspace** (`/workspace`) is a separate, single-operator view of the shared literature review.

## Set up GitHub sign-in (once per server)

The person running the server registers a GitHub OAuth App and adds its details to the server's private `.env`. The full walkthrough, including troubleshooting, is in [GitHub sign-in setup](github-sign-in-setup.md). In short:

1. Register an OAuth App with homepage `http://127.0.0.1:8000` and callback **`http://127.0.0.1:8000/api/hub/auth/callback`**.
2. Add to `.env`:

   ```dotenv
   RESEARCHRELAY_PUBLIC_URL=http://127.0.0.1:8000
   RESEARCHRELAY_GITHUB_CLIENT_ID=YOUR_OAUTH_APP_CLIENT_ID
   RESEARCHRELAY_GITHUB_CLIENT_SECRET=YOUR_SERVER_ONLY_OAUTH_APP_SECRET
   RESEARCHRELAY_HUB_PATH=.runtime/project-hub
   ```

3. Restart `researchrelay serve`. With sign-in configured, `/` opens the Projects page.

**Connect GitHub** signs you in; the browser gets an HttpOnly session cookie, never a token to paste. Errors (missing configuration, expired authorization, no repository access, organization or branch rules) are shown, and no machine-wide GitHub CLI login is substituted. For a deployed server, use its HTTPS address and a matching callback. Scopes, key storage, session expiry and deployment limits are in [GitHub authentication and permissions](github-auth.md).

## Try it without GitHub

```bash
researchrelay serve --project-demo
```

Open http://127.0.0.1:8000/projects and choose **Continue as Alice**. Create a private project, then **Continue as Bob** and join it through its existing folder. GitHub accounts and API responses are simulated, but Git and the sessions are real and local. Nothing is created on GitHub and no model or editor extension is called. Data is kept in `.runtime/project-demo/`.

## Create a project

Choose **New Project**, enter a name, description, research objectives and collaborators' GitHub usernames, then choose where the project lives:

- **New repository**: a separate repository in the selected account or organization (private by default).
- **New branch**: a new branch in a repository you can access, from a base branch you choose.
- **Existing branch**: a new project folder on an existing branch.

ResearchRelay commits `README.md`, `AGENTS.md`, `PROJECT.md`, `TASKS.md`, `MEETINGS.md`, `KNOWLEDGE.md`, `DECISIONS.md` and an index into the project folder. It keeps existing content and branch rules. Objectives stay proposals: no tasks, agreements, findings or approvals are invented.

**Collaborators are a note in the project record only.** Give each person access to the repository in GitHub yourself; ResearchRelay doesn't send invitations or change permissions. Access is always checked against the signed-in account's current GitHub permissions.

### If setup is interrupted

A partially finished setup shows its status and a recovery action. **Check setup status → Resume setup** replays the original saved request, even after a restart. A request marked as needing reconciliation must be inspected before retrying, and the page won't offer to resume it. Recovery never deletes resources or changes the saved scope.

The person who started the setup can also resume it through the API, with their GitHub token read from `gh` rather than typed on the command line:

```bash
python -c 'import subprocess,httpx; r=httpx.post("http://127.0.0.1:8000/api/hub/operations/REQUEST_ID/resume",headers={"Authorization":"Bearer "+subprocess.check_output(["gh","auth","token","--hostname","github.com"],text=True).strip()},timeout=120,trust_env=False); r.raise_for_status(); print(r.json()["operation"]["status"])'
```

## Join a project

On each computer, the Projects page searches the default branches of the GitHub repositories you can access for shared `PROJECT.md` records and lists them. **Refresh list** searches again, including further pages of repositories. This only reads GitHub.

For a project on a non-default branch, choose **New Project → Existing branch**, uncheck **Initialize a new project record**, and enter the project's existing folder (the one containing `PROJECT.md`).

Project cards offer **Open**, **Edit details** (updates the shared `PROJECT.md`), **Refresh** and **Repository activity**. Each project's dashboard is at `/projects/PROJECT_ID` and its API at `/projects/PROJECT_ID/api`. Workers and CLI commands use that project URL.

## What is shared between computers

Separate installations share **committed files** (project metadata and research records) through GitHub; they don't need a common server for that.

**Live task state** (claims, attempts, approvals, reviews) belongs to one server's database. People who need the same live task queue must connect to the same server. Discovering a project doesn't merge or sync task databases. Note that `127.0.0.1:8000` always means your own computer unless you've set up a tunnel.

## The default workspace and its repository

`/workspace` reads [projects/agentic-collaboration](../projects/agentic-collaboration) on branch `SRTD_DT_test` of `midatm1234/ResearchRelay`, using the server computer's own Git access. These `.env` values make that explicit; for a separate personal or group project, use a new project ID, database and record path:

```dotenv
RESEARCHRELAY_PROJECT=agentic-collaboration
RESEARCHRELAY_DB=.runtime/literature/state.db
RESEARCHRELAY_REPO=.runtime/literature/project-record
RESEARCHRELAY_MODE=live
RESEARCHRELAY_GITHUB_URL=git@github.com:midatm1234/ResearchRelay.git
RESEARCHRELAY_GITHUB_BRANCH=SRTD_DT_test
RESEARCHRELAY_KNOWLEDGE_PATH=projects/agentic-collaboration
RESEARCHRELAY_SYNC_INTERVAL=15
```

To switch the default workspace to another repository, change the URL, branch and folder under **Configure repository**, or from the CLI:

```bash
researchrelay project configure --server http://127.0.0.1:8000 --url git@github.com:midatm1234/ResearchRelay.git --branch SRTD_DT_test --knowledge-path projects/agentic-collaboration
researchrelay project sync --server http://127.0.0.1:8000
```

This changes the source for everyone using that workspace; it isn't a per-person setting. A repository saved this way takes precedence over `.env` on restart. Setting `RESEARCHRELAY_GITHUB_URL` explicitly empty disables the `.env` fallback for a new, unbound project but doesn't erase a saved choice. Team projects' repository locations are fixed once created.

## Synchronization and conflicts

Opening a project, refreshing it and starting a task all fetch committed context. The dashboard checks workflow state every four seconds; Git fetches happen at most every `RESEARCHRELAY_SYNC_INTERVAL` seconds (15 by default), and **Retrieve updates** fetches immediately. The status shows the latest commit, the last check, and what to do about authentication, connection, branch-rule or conflict errors.

Each publication records the repository, branch, folder, commit and file hashes the participant actually read. The server keeps unrelated changes from teammates, rejects an edit to a file that changed since it was read, and uses a normal push, so a race can't silently overwrite someone's commit.

When the browser editor hits a conflict, your draft stays put: retrieve the latest version, compare, confirm you've reconciled the two, then publish against the version you reviewed. If the project's repository, branch or folder changes, the editor clears the old knowledge and keeps your draft but disables it. Copy the text, review the new source, and start a new contribution; drafts are never moved automatically. When commenting on someone else's finding, prefer a new review or extension file.

More on publishing findings and the literature workflow: [shared-project operations](shared-projects.md).
