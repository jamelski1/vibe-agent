# Self-hosting

Run the hosted site yourself with `vibe serve`. It is one process, configured entirely by environment variables.

## What you need

- Python 3.10 or newer, and git, on the server. Or Docker: the repository includes a `Dockerfile`.
- HTTPS in front of it. The server speaks plain HTTP and expects the host or a proxy to provide HTTPS, as hosting platforms do.
- At least one sign-in provider: a GitHub OAuth App, a Google OAuth client, or both.
- A Postgres database, if the host has no persistent disk.

## Set up sign-in

**GitHub.** In GitHub, go to Settings, Developer settings, OAuth Apps, and create an app. Set its authorization callback URL to your site's address followed by `/auth/github/callback`.

**Google.** In the Google Cloud console, configure the OAuth consent screen, then create an OAuth client ID of type "Web application". Add your site's address followed by `/auth/callback` as an authorised redirect URI.

## Configuration

| Variable | Required | Meaning |
|---|---|---|
| `VIBE_HOSTED_URL` | Yes | The site's public address, such as `https://vibe.example.com` |
| `VIBE_HOSTED_SECRET` | Yes | A random string of at least 32 characters. Signs session cookies |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | One provider | From the GitHub OAuth App |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | One provider | From the Google OAuth client |
| `DATABASE_URL` | No | A Postgres connection string. See below |
| `VIBE_HOSTED_ALLOWED_EMAILS` | No | Comma-separated emails. If set, only these may sign in |
| `VIBE_HOSTED_ALLOWED_GITHUB_LOGINS` | No | Comma-separated GitHub usernames. If set, only these may sign in with GitHub |
| `VIBE_HOSTED_REFRESH_MINUTES` | No | How often tracked branches are checked for new commits. Default 30; 0 turns it off |
| `VIBE_HOSTED_DATA` | No | Folder for clones, and for the database file when `DATABASE_URL` is not set. Default `./hosted-data` |
| `PORT` | No | Port to listen on. Default 8080 |

A provider's two variables must be set together. A button appears on the sign-in page only for providers that are configured.

> **Warning:** Keep the client secrets, `VIBE_HOSTED_SECRET` and `DATABASE_URL` out of the repository. Set them in your host's settings.

## Who may sign in

With neither allow-list set, anyone with a GitHub or Google account can sign in. To restrict it:

- `VIBE_HOSTED_ALLOWED_EMAILS` applies to Google sign-in, and to GitHub sign-in when no username list is set.
- `VIBE_HOSTED_ALLOWED_GITHUB_LOGINS`, when set, alone decides who may sign in with GitHub.

## Storage

By default the site keeps accounts, repositories and API keys in a SQLite file in the data folder. On a host that wipes its disk on restart, that means everything is lost each time.

Set `DATABASE_URL` to a Postgres database to keep it. Accounts, tracked repositories, API keys and each repository's finished map are then stored there. Clones are still throwaway: after a restart a tracked repository is listed as ready at once and its map is served from the database, and the repository is cloned again only when it is next refreshed.

At start-up the server prints which it is using:

```text
storage backend: postgres
```

The connection string itself is never printed. A malformed one stops the server with a message naming `DATABASE_URL`.

## Run it

Directly:

```bash
pip install ".[hosted]"
vibe serve
```

The `hosted` extra installs the Postgres driver. It is only needed with `DATABASE_URL`.

With Docker:

```bash
docker build -t vibe-agent .
docker run -p 8080:8080 --env-file .env vibe-agent
```

## Deploy to Render

The repository includes `render.yaml`. In Render, choose New, then Blueprint, and pick the repository. Render asks for the variables above; it generates `VIBE_HOSTED_SECRET` for you. Set `VIBE_HOSTED_URL` to the address Render assigns, and use that same address in the OAuth callback URLs.

The blueprint uses Render's free plan, which has no persistent disk and sleeps when idle. Add a Postgres database and set `DATABASE_URL` to keep data across restarts.

## Health check

`GET /healthz` returns `ok` with status 200 and needs no sign-in.

## Next steps

- [Accounts and sign-in](/docs/accounts)
- [Limits and known gaps](/docs/limits)
