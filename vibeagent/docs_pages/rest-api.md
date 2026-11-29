# REST API

Everything the hosted site shows is available as JSON under `/api/v1`.

## Basics

- **Base address:** `{{SITE}}/api/v1`
- **Authentication:** an [API key](/docs/api-keys) in the header `Authorization: Bearer <key>`.
- **Format:** JSON responses. Send JSON bodies with `POST`.
- **Errors:** a JSON object with an `error` message and a matching status code.
- **Rate limit:** 120 requests a minute per key.

The examples below assume:

```bash
export KEY=vibe_your_key_here
export SITE={{SITE}}
```

## Endpoints

| Method and path | What it does |
|---|---|
| `GET /api/v1/me` | Your account and how many repositories you track |
| `GET /api/v1/repos` | List tracked repositories |
| `POST /api/v1/repos` | Start tracking a repository |
| `GET /api/v1/repos/{id}` | One repository's status and summary |
| `DELETE /api/v1/repos/{id}` | Stop tracking it |
| `POST /api/v1/repos/{id}/refresh` | Fetch the branch again and rebuild the map |
| `GET /api/v1/repos/{id}/modules` | Every module |
| `GET /api/v1/repos/{id}/modules/{name}` | One module in full |
| `GET /api/v1/repos/{id}/functions?q=` | Search the function index |
| `GET /api/v1/repos/{id}/duplicates` | Duplicate functions |

## List repositories

```bash
curl -H "Authorization: Bearer $KEY" $SITE/api/v1/repos
```

```json
{"repos": [{"id": 1, "name": "owner/name", "url": "https://github.com/owner/name",
            "branch": "", "head": "main @ 1a2b3c4", "status": "ready", "error": ""}]}
```

`status` is `queued`, `working`, `ready` or `failed`. `branch` is empty when the default branch is tracked.

## Add a repository

```bash
curl -H "Authorization: Bearer $KEY" \
     -d '{"url": "https://github.com/owner/name", "branch": "main"}' \
     $SITE/api/v1/repos
```

Returns status `201` and the new entry. The map is built in the background, so poll `GET /api/v1/repos/{id}` until `status` is `ready`. `branch` is optional.

## Repository status

```bash
curl -H "Authorization: Bearer $KEY" $SITE/api/v1/repos/1
```

Once ready, the response also carries `modules`, `source_modules`, `functions`, `duplicates`, and `drift`.

## Modules

```bash
curl -H "Authorization: Bearer $KEY" $SITE/api/v1/repos/1/modules
curl -H "Authorization: Bearer $KEY" $SITE/api/v1/repos/1/modules/shop.pricing
```

The list gives each module's name, path, kind, responsibility, dependencies and users. A single module adds its interface with signatures, all its functions, what tests it, its change history and its notes.

## Search functions

```bash
curl -H "Authorization: Bearer $KEY" "$SITE/api/v1/repos/1/functions?q=discount+percentage"
```

```json
{"hits": [{"module": "shop.pricing", "signature": "apply_discount(amount, percent)",
           "path": "shop/pricing.py", "line": 11,
           "doc": "Reduce an amount by a percentage between 0 and 100.",
           "matched": ["discount", "percentage"]}]}
```

## Refresh and remove

```bash
curl -H "Authorization: Bearer $KEY" -X POST $SITE/api/v1/repos/1/refresh
curl -H "Authorization: Bearer $KEY" -X DELETE $SITE/api/v1/repos/1
```

Refresh returns `202` and runs in the background. Removing a repository deletes the site's copy; nothing on GitHub changes.

## Status codes

| Code | Meaning |
|---|---|
| `200`, `201`, `202` | Done, created, or accepted and running in the background |
| `400` | The request was refused; the message says why |
| `401` | Missing or invalid API key |
| `404` | No such repository, module or endpoint. Another account's repository also answers 404. |
| `409` | Not possible right now, for example reading a map that is still being built |
| `429` | Rate limit reached |

## Next steps

- [MCP server](/docs/mcp-server): the same data as tools for an AI agent.
- [API keys](/docs/api-keys)
