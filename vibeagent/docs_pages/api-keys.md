# API keys

An API key lets a program or an AI agent use the hosted site as you. The [REST API](/docs/rest-api) and the [MCP server](/docs/mcp-server) both authenticate with one.

## Create a key

1. Sign in and click your name in the top bar.
2. Under **API access**, type a name that says where the key will be used, such as "laptop agent", and press **Create API key**.
3. Copy the key straight away.

> **Warning:** The key is shown once. The site stores only a fingerprint of it and cannot show it again. If you lose it, revoke it and create another.

Keys look like `vibe_` followed by a long random string.

## Use a key

Send it in the `Authorization` header of every request:

```bash
curl -H "Authorization: Bearer vibe_your_key_here" {{SITE}}/api/v1/me
```

## What a key can do

A key has the same powers on the site as you do. It can:

- read the maps of your tracked repositories;
- add, refresh and remove tracked repositories.

It cannot reach GitHub: the site itself has no write access there. It cannot see another person's repositories, create or revoke keys, or delete your account.

There are no read-only keys yet. Give a key only to tools you would trust to remove a tracked repository.

## Revoke a key

In the account panel, press **Revoke** next to the key and confirm. It stops working immediately. The list shows when each key was created and last used, which helps spot one that is no longer needed.

## Limits

| Limit | Value |
|---|---|
| Keys per account | 5 |
| Requests per key | 120 a minute |

A request over the limit gets status `429` with a `Retry-After` header.

## Keeping keys safe

- Keep keys out of source code and out of repositories. Use an environment variable or your tool's secret storage.
- Use a separate key for each tool, so one can be revoked without disturbing the others.
- Revoke a key as soon as you suspect it has been seen by anyone else.

## Next steps

- [REST API](/docs/rest-api)
- [MCP server](/docs/mcp-server)
